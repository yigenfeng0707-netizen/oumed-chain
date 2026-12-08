"""HPCV 可演化规则测试：dataset.gate_thresholds / dataset.anonymity_k 全生命周期。

验收：金标回放放行门（劣化即拒）、上线热生效（run_gates/导出端点无需重启按新参数）、
参数校验、与既有规则共存（金标文件整体 fail-closed 不被新增键破坏）。
"""

import os
import sys

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models import Base, GovernanceRule  # noqa: E402
from app.services import rule_evolution  # noqa: E402
from app.services.hpcv import dataset_qa  # noqa: E402

GATES = "dataset.gate_thresholds"
K = "dataset.anonymity_k"
RuleError = rule_evolution.RuleError


async def _fresh_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False), engine


@pytest_asyncio.fixture
async def db():
    factory, engine = await _fresh_db()
    async with factory() as session:
        yield session
    await engine.dispose()


def test_hpcv_rules_registered():
    assert GATES in rule_evolution.RULE_CATALOG
    assert K in rule_evolution.RULE_CATALOG
    assert rule_evolution.RULE_CATALOG[GATES].module == "dataset_qa"
    assert rule_evolution.RULE_CATALOG[K].default == {"min_k": 10}
    golden = rule_evolution.load_golden()
    assert len(golden["rules"][GATES]["cases"]) == 14
    assert len(golden["rules"][K]["cases"]) == 4
    # 既有键不丢（金标整体校验）
    for key in ("exchange.eval_threshold", "conflict.contradiction_attributes",
                "triage.confidence_threshold"):
        assert golden["rules"][key]["cases"]


@pytest.mark.asyncio
async def test_golden_replay_green_at_defaults(db):
    """默认参数回放：金标全对（accuracy 1.0、零误放行）→ 不劣化。"""
    for key, params in ((GATES, rule_evolution.RULE_CATALOG[GATES].default),
                        (K, rule_evolution.RULE_CATALOG[K].default)):
        report = await rule_evolution.replay(db, key, params)
        assert report["degraded"] is False, report
        assert report["golden"]["proposed"]["accuracy"] == 1.0
        assert report["golden"]["proposed"]["false_accept"] == 0


@pytest.mark.asyncio
async def test_degrading_threshold_proposal_rejected(db):
    """放宽灰区闭环到 0.80：金标「reject」用例（0.85）被误放行 → 回放劣化 → 提案即拒。"""
    raw = dict(rule_evolution.RULE_CATALOG[GATES].default, grey_closure=0.80)
    row = await rule_evolution.propose(
        db, rule_key=GATES, raw_params=raw,
        note="试点放宽灰区闭环门槛", proposed_by="user_001")
    assert row.status == "rejected"
    assert row.replay_report_json["degraded"] is True
    assert row.replay_report_json["golden"]["proposed"]["false_accept"] >= 1


@pytest.mark.asyncio
async def test_threshold_proposal_activate_and_hot_effect(db):
    """收紧灰区闭环 0.90→0.91（不翻转金标用例）→ 上线 → run_gates 热生效。"""
    raw = dict(rule_evolution.RULE_CATALOG[GATES].default, grey_closure=0.91)
    row = await rule_evolution.propose(
        db, rule_key=GATES, raw_params=raw,
        note="医院质控中心要求收紧灰区闭环", proposed_by="user_001")
    assert row.status == "proposed"
    await rule_evolution.activate(db, row.id, actor="regulator_001")

    # 热生效：active_thresholds 读到新值，run_gates 按新阈值判卷
    thresholds = await dataset_qa.active_thresholds(db)
    assert thresholds["grey_closure"] == 0.91
    assert dataset_qa.gate_passes("grey_closure", 0.905, thresholds) is False
    assert dataset_qa.gate_passes("grey_closure", 0.915, thresholds) is True

    # 无规则表的库回落代码默认值（0.90）
    factory, engine = await _fresh_db()
    async with factory() as s:
        assert (await dataset_qa.active_thresholds(s))["grey_closure"] == 0.90
    await engine.dispose()


@pytest.mark.asyncio
async def test_anonymity_k_pinned_by_golden_and_validation(db):
    """k≥10 被金标钉住：任何偏离（如 20）都翻转边界用例（9/10）→ 回放劣化 → 提案即拒。

    这正是金标门的语义——k 的调整属医院 M1 标准冻结会职权，须先修订金标集再提案。
    """
    row = await rule_evolution.propose(
        db, rule_key=K, raw_params={"min_k": 20},
        note="医院要求更严格匿名", proposed_by="user_001")
    assert row.status == "rejected"
    assert row.replay_report_json["degraded"] is True

    # 无 active 版本 → params() 回落默认 10（active_params 只含有 active 版本的键）
    rules = await rule_evolution.active_params(db)
    assert rule_evolution.params(rules, K)["min_k"] == 10

    # 参数校验边界
    with pytest.raises(RuleError):
        await rule_evolution._validate(K, {"min_k": 1})
    with pytest.raises(RuleError):
        await rule_evolution._validate(K, {"min_k": 1001})
    with pytest.raises(RuleError):
        await rule_evolution._validate(GATES, {"grey_closure": "abc"})


@pytest.mark.asyncio
async def test_gate_thresholds_downstream_and_history(db):
    """上线后存量闭包指向 HPCV 数据集对象；历史回放报告门禁运行数。"""
    raw = dict(rule_evolution.RULE_CATALOG[GATES].default, grey_closure=0.91)
    row = await rule_evolution.propose(
        db, rule_key=GATES, raw_params=raw, note="收紧", proposed_by="user_001")
    await rule_evolution.activate(db, row.id, actor="regulator_001")
    events = (await db.execute(select(GovernanceRule))).scalars().all()
    assert any(r.status == "active" for r in events)
    # 下游闭包（通过传播解析器 dry-run）
    affected = await rule_evolution._downstream(
        db, GATES, rule_evolution.RULE_CATALOG[GATES].default, apply=False)
    assert any(a["object"] == "hpcv_cohort" for a in affected)
    # 历史回放（预览，不阻断）
    history = await rule_evolution._history(
        db, GATES, rule_evolution.RULE_CATALOG[GATES].default,
        rule_evolution.RULE_CATALOG[GATES].default)
    assert "replayed_gate_runs" in history
