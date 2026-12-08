"""P2 治理规则演化测试（app/services/rule_evolution.py + routers/rules.py + 存量模块读规则表）：

验收标准（对标 docs/Agent分层决策升级计划.md P2）：
- 规则变更必须附回放报告（自动生成：金标指标放行门 + 存量数据翻转预览）；
- 回放劣化时拒绝上线（每条规则正负用例；上线复验；金标不可用 fail-closed）；
- 规则历史可追溯（谁/何时/为什么改：版本行存证链 + 上线/淘汰/被拒传播事件链）；
- 现有质量门行为不变（规则表无 active 版本时与引入前逐字一致；缺表亦回落默认值）；
- 热生效：上线/淘汰后质保门、冲突检测、分流阈值无需重启即按新参数运行。
"""

import dataclasses
import json
import os
import sys
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.auth import issue_user_token  # noqa: E402
from app.config import settings  # noqa: E402
from app.data_classification import get_field_level  # noqa: E402
from app.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    AccessDenialLog,
    Base,
    ExchangeApplication,
    GovernanceConflict,
    GovernanceRule,
    GovernedRecord,
    TriageItem,
)
from app.services import conflict, exchange_qa, rule_evolution, triage  # noqa: E402
from app.services.ontology import propagation  # noqa: E402
from app.services.ontology.schema import CDM_OBJECTS  # noqa: E402

RuleError = rule_evolution.RuleError
EVAL = "exchange.eval_threshold"
LEVEL4 = "exchange.level4_domains"
CONTRA = "conflict.contradiction_attributes"
TRIAGE = "triage.confidence_threshold"


def _good_manifest(**overrides):
    manifest = {
        "capability": "心衰再入院风险分层，输出分层建议",
        "data_domains": ["encounter", "medication"],
        "privacy_tech": "联邦学习 + 差分隐私",
        "consent_basis": "患者单独同意（授权页）",
        "eval_evidence": {"metric": "auc", "value": 0.75, "threshold": 0.70},
        "security_scan": {"scanned": True, "high_severity": 0, "scanner": "内部扫描器"},
    }
    manifest.update(overrides)
    return manifest


def _draft(key, confidence):
    return {"source": "health_alert", "subject_ref": "user_007", "hospital_id": 1,
            "conclusion_key": key, "conclusion": f"结论 {key}",
            "confidence": confidence, "basis": "absence", "reason": "测试依据"}


def _rec(rid, uid, note_hash, patient):
    return GovernedRecord(id=rid, user_id=str(uid), source_note_hash=note_hash,
                          structured=json.dumps({"patient": patient, "diagnoses": ["高血压"]},
                                                ensure_ascii=False),
                          engine="rule", status="ready")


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


@pytest_asyncio.fixture
async def client(monkeypatch):
    factory, engine = await _fresh_db()

    async def override_get_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.database.async_session", factory)
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    yield TestClient(app), factory
    app.dependency_overrides.clear()
    await engine.dispose()


async def _rules(db):
    return (await db.execute(select(GovernanceRule))).scalars().all()


# ---------------------------------------------------------------------------
# 存量行为不变
# ---------------------------------------------------------------------------

def test_defaults_reproduce_pre_rule_quality_gate():
    """规则表无 active 版本：质保门与引入规则表前逐字一致（分线 0.70 / 下限 0.60 / 4 级域清单）。"""
    manifests = [
        _good_manifest(eval_evidence={"metric": "auc", "value": 0.70}),   # 等于分线 → 通过
        _good_manifest(eval_evidence={"metric": "auc", "value": 0.69}),   # 差一点 → 驳回
        _good_manifest(eval_evidence={"metric": "auc", "value": 0.62, "threshold": 0.1}),
        _good_manifest(data_domains=["eeg_session"]),
        _good_manifest(data_domains=["hospital", "policy"]),
        _good_manifest(data_domains=["not_an_object"]),
        _good_manifest(description="患者张阿姨 13800001234 的心衰分层"),
        _good_manifest(),
    ]
    explicit_defaults = {k: dict(v.default) for k, v in rule_evolution.RULE_CATALOG.items()}
    for m in manifests:
        expected = exchange_qa.run_qa(m)
        assert exchange_qa.run_qa(m, rules=None) == expected
        assert exchange_qa.run_qa(m, rules={}) == expected
        assert exchange_qa.run_qa(m, rules=explicit_defaults) == expected
    eval_rule = {r["rule"]: r for r in exchange_qa.run_qa(_good_manifest(
        eval_evidence={"metric": "auc", "value": 0.62, "threshold": 0.1}))}["eval_score"]
    assert "阈值 0.60" in eval_rule["detail"] and eval_rule["passed"] is True


def test_default_level4_domains_match_classification_ledger():
    """默认 4 级域清单 = 分类台账判定为 4 级的 CDM 对象（金标由台账推导，两处口径不得漂移）。"""
    derived = {k for k in CDM_OBJECTS if rule_evolution.ledger_level(k) == 4}
    assert derived == set(rule_evolution.default_params(LEVEL4)["objects"])
    assert rule_evolution.ledger_level("condition") == 4   # 派生对象沿属性来源追溯
    assert rule_evolution.ledger_level("hospital") == 2
    assert rule_evolution.ledger_level("observation") is None  # 外部源无台账级别


@pytest.mark.asyncio
async def test_rule_table_schema_problem_falls_back_to_defaults():
    """规则表不可读（如存量库缺表）时回落代码默认值，质保门不中断。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [t for t in Base.metadata.tables.values() if t.name != "governance_rules"]
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all, tables=tables)
    try:
        async with async_sessionmaker(engine, class_=AsyncSession,
                                      expire_on_commit=False)() as session:
            assert await rule_evolution.active_params(session) == {}
            row = await exchange_qa.submit_application(
                session, app_name="缺表环境应用", provider="A_三甲医院", manifest=_good_manifest())
            assert row.status == "certified"
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# 金标回放：劣化即拒
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_shipped_defaults_score_clean_on_golden(db):
    """代码默认值在金标集上满分——否则「默认值回落」本身就不可信。"""
    for key, spec in rule_evolution.RULE_CATALOG.items():
        report = await rule_evolution.replay(db, key, dict(spec.default))
        assert report["degraded"] is False, key
        assert report["golden"]["proposed"]["accuracy"] == 1.0, key
        assert report["golden"]["proposed"]["false_accept"] == 0, key


DEGRADING = [
    (EVAL, {"threshold": 0.42, "min_threshold": 0.40}),  # 放过明显不达标的应用
    (EVAL, {"threshold": 0.95, "min_threshold": 0.60}),  # 拦住明显达标的应用
    (LEVEL4, {"objects": ["condition", "medication"]}),   # 漏掉 4 级域
    (LEVEL4, {"objects": [*rule_evolution.default_params(LEVEL4)["objects"], "hospital"]}),  # 过度收紧
    (CONTRA, {"attributes": ["sex", "age"]}),            # 把随时间变化的年龄判成矛盾
    (CONTRA, {"attributes": []}),                        # 漏检性别矛盾
    (TRIAGE, {"threshold": 0.30}),                       # 低置信结论被自动放行
    (TRIAGE, {"threshold": 0.95}),                       # 在场证据类结论也被拦下
]


@pytest.mark.parametrize("rule_key,params", DEGRADING)
@pytest.mark.asyncio
async def test_replay_flags_degrading_change(db, rule_key, params):
    """回放劣化：degraded=True 且金标准确率低于基线（基线=代码默认值，满分）。"""
    report = await rule_evolution.replay(db, rule_key, params)
    assert report["degraded"] is True, (rule_key, params)
    assert report["golden"]["baseline"]["accuracy"] == 1.0
    assert report["golden"]["proposed"]["accuracy"] < 1.0
    accuracy_check = report["checks"][0]
    assert accuracy_check["name"] == "golden_accuracy" and accuracy_check["ok"] is False
    assert accuracy_check["baseline"] == 1.0
    assert accuracy_check["proposed"] == report["golden"]["proposed"]["accuracy"]
    # 参数原样写入报告：报告可独立复核「改了什么」
    assert report["proposed_params"] == params or rule_key == CONTRA


NON_DEGRADING = [
    (EVAL, {"threshold": 0.80, "min_threshold": 0.65}),
    (LEVEL4, {"objects": list(reversed(rule_evolution.default_params(LEVEL4)["objects"]))}),
    (CONTRA, {"attributes": ["sex", "blood_type"]}),
    (TRIAGE, {"threshold": 0.75}),
]


@pytest.mark.parametrize("rule_key,params", NON_DEGRADING)
@pytest.mark.asyncio
async def test_replay_passes_non_degrading_change(db, rule_key, params):
    report = await rule_evolution.replay(db, rule_key, params)
    assert report["degraded"] is False, report
    assert report["golden"]["proposed"] == report["golden"]["baseline"]
    assert report["baseline_params"] == rule_evolution.default_params(rule_key)


@pytest.mark.asyncio
async def test_replay_names_the_offending_golden_cases(db):
    # 阈值 0.42：0.42 与 0.46 的明显不达标应用被放过（0.35 / 0.31 仍被拦下）
    report = await rule_evolution.replay(db, EVAL, {"threshold": 0.42, "min_threshold": 0.40})
    assert report["golden"]["proposed"]["false_accept_cases"] == [
        "auc_clearly_bad", "f1_clearly_bad"]
    assert report["golden"]["proposed"]["missed_cases"] == []
    report = await rule_evolution.replay(db, LEVEL4, {"objects": ["condition", "medication"]})
    assert "domain_encounter" in report["golden"]["proposed"]["false_accept_cases"]
    report = await rule_evolution.replay(db, CONTRA, {"attributes": ["sex", "age"]})
    assert report["golden"]["proposed"]["false_accept_cases"] == ["age_advances_between_records"]


@pytest.mark.asyncio
async def test_golden_unavailable_fails_closed(db, monkeypatch):
    """金标文件缺失/损坏 = 无法证明不劣化 = 回放判劣化，提案即拒（fail-closed）。"""
    monkeypatch.setattr(rule_evolution, "_GOLDEN_PATH", Path("nope") / "missing.json")
    report = await rule_evolution.replay(db, EVAL, {"threshold": 0.80, "min_threshold": 0.60})
    assert report["degraded"] is True
    assert report["golden"]["error"] == "golden_set_unavailable"
    row = await rule_evolution.propose(
        db, rule_key=EVAL, raw_params={"threshold": 0.80, "min_threshold": 0.60},
        note="院方评审要求", proposed_by="user_007")
    assert row.status == "rejected"
    assert (await rule_evolution.catalog(db))["golden_version"] is None


def test_golden_structure_is_validated(tmp_path, monkeypatch):
    broken = tmp_path / "broken.json"
    broken.write_text(json.dumps({"version": 1, "rules": {"exchange.eval_threshold": {
        "cases": [{"id": "x"}]}}}), encoding="utf-8")
    monkeypatch.setattr(rule_evolution, "_GOLDEN_PATH", broken)
    with pytest.raises(ValueError):
        rule_evolution.load_golden()


# ---------------------------------------------------------------------------
# 回放报告：存量数据翻转预览（不作放行门）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_history_replay_previews_impact(db):
    """存量数据按新规则重跑：给出翻转预览，供提案人评估影响。"""
    await exchange_qa.submit_application(
        db, app_name="边界应用", provider="A_三甲医院",
        manifest=_good_manifest(eval_evidence={"metric": "auc", "value": 0.75}))
    report = await rule_evolution.replay(db, EVAL, {"threshold": 0.80, "min_threshold": 0.60})
    assert report["history"]["replayed"] == 1
    assert report["history"]["apps_would_reject_now"] == ["边界应用"]
    assert report["degraded"] is False  # 历史决定不是真值，翻转不作放行门

    # 冲突规则：新属性在存量治理产物上新检出的矛盾
    db.add(_rec("r1", 7, "h" * 64, {"sex": "男", "blood_type": "A"}))
    db.add(_rec("r2", 7, "i" * 64, {"sex": "男", "blood_type": "B"}))
    await db.commit()
    report = await rule_evolution.replay(db, CONTRA, {"attributes": ["sex", "blood_type"]})
    assert report["history"]["new_conflicts"] == 1
    assert report["history"]["new_conflict_keys"] == ["user:7:blood_type"]

    # 分流规则：阈值上调后会被重新入队的已自动通过结论
    await triage.record(db, [_draft("k", 0.70)])
    report = await rule_evolution.replay(db, TRIAGE, {"threshold": 0.80})
    assert report["history"]["would_requeue"] == 1


# ---------------------------------------------------------------------------
# 生命周期：提案 → 上线 / 淘汰（审计留痕）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_propose_attaches_replay_report_and_chains_versions(db):
    """规则变更自动附回放报告；版本行存证链记录谁/何时/为什么改。"""
    row = await rule_evolution.propose(
        db, rule_key=EVAL, raw_params={"threshold": 0.80, "min_threshold": 0.65},
        note="院内评审要求 AUC 分线上调到 0.80", proposed_by="user_007")
    assert row.status == "proposed" and row.version == 1
    report = row.replay_report_json
    assert {"rule_key", "replayed_at", "baseline_params", "proposed_params",
            "golden", "history", "checks", "degraded"} <= set(report)
    assert report["degraded"] is False
    assert report["golden"]["version"] == 2
    assert (row.rule_key, row.module, row.stage, row.action) == (
        "exchange.eval_threshold", "exchange_qa", "apply", "reject")
    assert row.note == "院内评审要求 AUC 分线上调到 0.80"
    assert row.proposed_by == "user_007" and row.created_at is not None
    assert row.prev_hash == "0" * 64 and len(row.event_hash) == 64

    row2 = await rule_evolution.propose(
        db, rule_key=TRIAGE, raw_params={"threshold": 0.75},
        note="复核经验：0.70 左右的结论被改写较多", proposed_by="user_008")
    assert row2.version == 1 and row2.prev_hash == row.event_hash
    assert rule_evolution.verify_chain([row, row2]) is True

    history = await rule_evolution.history(db)
    assert [(h["rule_key"], h["proposed_by"]) for h in history] == [
        (EVAL, "user_007"), (TRIAGE, "user_008")]
    assert len(await rule_evolution.history(db, TRIAGE)) == 1


@pytest.mark.asyncio
async def test_propose_rejects_bad_input_without_writing(db):
    async def _propose(**kw):
        return await rule_evolution.propose(
            db, rule_key=kw.pop("rule_key", EVAL), raw_params=kw.pop("raw_params",
                                                                     {"threshold": 0.80, "min_threshold": 0.6}),
            note=kw.pop("note", "理由"), proposed_by="user_007", **kw)

    with pytest.raises(RuleError) as e:
        await _propose(rule_key="nope")
    assert e.value.code == "unknown_rule"
    with pytest.raises(RuleError) as e:
        await _propose(note="   ")
    assert e.value.code == "note_required"
    with pytest.raises(RuleError) as e:
        await _propose(raw_params={"threshold": 0.3, "min_threshold": 0.6})
    assert e.value.code == "invalid_params"
    with pytest.raises(RuleError) as e:
        await _propose(raw_params={"objects": ["not_an_object"]}, rule_key=LEVEL4)
    assert e.value.code == "invalid_params"
    with pytest.raises(RuleError) as e:
        await _propose(raw_params={"attributes": ["Sex"]}, rule_key=CONTRA)
    assert e.value.code == "invalid_params"
    with pytest.raises(RuleError) as e:
        await _propose(source="gut")
    assert e.value.code == "invalid_source"
    assert await _rules(db) == []


@pytest.mark.asyncio
async def test_degraded_proposal_is_kept_as_rejected_history(db):
    """回放劣化的提案入库留痕（想改但被拒），且不可上线、不影响生效参数。"""
    row = await rule_evolution.propose(
        db, rule_key=EVAL, raw_params={"threshold": 0.42, "min_threshold": 0.40},
        note="想放宽到 0.42 多上一些应用", proposed_by="user_007")
    assert row.status == "rejected"
    assert "auc_clearly_bad" in row.replay_report_json["golden"]["proposed"]["false_accept_cases"]
    with pytest.raises(RuleError) as e:
        await rule_evolution.activate(db, row.id, actor="regulator")
    assert e.value.code == "rule_not_proposed"
    assert await rule_evolution.active_params(db) == {}
    history = await rule_evolution.history(db, EVAL)
    assert len(history) == 1 and history[0]["note"] == "想放宽到 0.42 多上一些应用"


@pytest.mark.asyncio
async def test_activate_takes_effect_without_restart(db):
    """上线即热生效：新结论按新阈值分流，存量已自动通过的低置信结论回到复核队列。"""
    await triage.record(db, [_draft("k", 0.70)])
    await triage.record(db, [_draft("k", 0.70)])
    row = await rule_evolution.propose(
        db, rule_key=TRIAGE, raw_params={"threshold": 0.80},
        note="复核经验：0.70 的结论被改写过多", proposed_by="user_007")
    # 上线前不生效
    assert (await triage.record(db, [_draft("k", 0.70)]))["k"] == "auto"

    activated = await rule_evolution.activate(db, row.id, actor="user_009")
    assert activated.status == "active" and activated.activated_at is not None
    assert await rule_evolution.active_params(db) == {TRIAGE: {"threshold": 0.8}}
    assert (await triage.record(db, [_draft("k", 0.70)]))["k"] == "pending"
    item = (await db.execute(select(TriageItem))).scalars().one()
    assert item.status == "pending" and item.occurrences == 4

    events = (await db.execute(select(propagation.PropagationEvent).where(
        propagation.PropagationEvent.event_type == "rule.activated"))).scalars().all()
    assert len(events) == 1
    assert json.loads(events[0].payload)["actor"] == "user_009"
    affected = json.loads(events[0].affected)
    assert affected[0]["object"] == "governance_rule" and affected[0]["applied"] is True
    assert any(a["object"] == "triage_item" and a["applied"] is True for a in affected)


@pytest.mark.asyncio
async def test_activation_replaces_previous_version_and_retire_falls_back(db):
    v1 = await rule_evolution.propose(
        db, rule_key=EVAL, raw_params={"threshold": 0.80, "min_threshold": 0.60},
        note="首轮收紧", proposed_by="user_007")
    await rule_evolution.activate(db, v1.id, actor="user_009")
    v2 = await rule_evolution.propose(
        db, rule_key=EVAL, raw_params={"threshold": 0.75, "min_threshold": 0.60},
        note="收紧过猛，回调到 0.75", proposed_by="user_007")
    await rule_evolution.activate(db, v2.id, actor="user_009")
    assert v1.status == "retired" and v1.retired_at is not None
    assert v2.status == "active" and v2.version == 2
    assert await rule_evolution.active_params(db) == {
        EVAL: {"threshold": 0.75, "min_threshold": 0.6}}
    assert rule_evolution.verify_chain(await _rules(db)) is True

    # 质保门热生效：0.72 的应用在 0.75 分线下被驳回
    app_row = await exchange_qa.submit_application(
        db, app_name="应用", provider="A_三甲医院",
        manifest=_good_manifest(eval_evidence={"metric": "auc", "value": 0.72}))
    assert app_row.status == "rejected"

    # 淘汰 → 回落代码默认值 0.70
    retired = await rule_evolution.retire(db, v2.id, actor="user_009")
    assert retired.status == "retired" and retired.retired_at is not None
    assert await rule_evolution.active_params(db) == {}
    app_row2 = await exchange_qa.submit_application(
        db, app_name="应用二", provider="A_三甲医院",
        manifest=_good_manifest(eval_evidence={"metric": "auc", "value": 0.72}))
    assert app_row2.status == "certified"
    rule = next(r for r in (await rule_evolution.catalog(db))["rules"] if r["key"] == EVAL)
    assert rule["source"] == "default"
    assert rule["effective"] == {"threshold": 0.70, "min_threshold": 0.60}

    types = sorted(e.event_type for e in (await db.execute(
        select(propagation.PropagationEvent))).scalars().all())
    assert types == ["rule.activated", "rule.activated", "rule.retired"]
    assert propagation.verify_chain((await db.execute(
        select(propagation.PropagationEvent))).scalars().all()) is True


@pytest.mark.asyncio
async def test_activation_flags_certified_apps_that_no_longer_pass(db):
    """分线上调：已上架应用在新规则下不再达标 → 传播闭包标记复核（只标记，不自动下架）。"""
    app_row = await exchange_qa.submit_application(
        db, app_name="应用", provider="A_三甲医院",
        manifest=_good_manifest(eval_evidence={"metric": "auc", "value": 0.75}))
    assert app_row.status == "certified"
    row = await rule_evolution.propose(
        db, rule_key=EVAL, raw_params={"threshold": 0.80, "min_threshold": 0.60},
        note="院内评审要求上调", proposed_by="user_007")
    await rule_evolution.activate(db, row.id, actor="user_009")
    event = (await db.execute(select(propagation.PropagationEvent).where(
        propagation.PropagationEvent.event_type == "rule.activated"))).scalars().one()
    affected = json.loads(event.affected)
    flagged = next(a for a in affected if a["object"] == "exchange_app")
    assert flagged["ref"] == app_row.id and flagged["action"] == "flag_review"
    assert flagged["applied"] is False
    assert (await db.get(ExchangeApplication, app_row.id)).status == "certified"


@pytest.mark.asyncio
async def test_activation_rechecks_and_rejects_if_degraded(db):
    """提案到上线之间参数被改写/证据已变化：上线复验必须拦下，并经 rule.rejected 留痕。"""
    row = await rule_evolution.propose(
        db, rule_key=EVAL, raw_params={"threshold": 0.80, "min_threshold": 0.60},
        note="上调分线", proposed_by="user_007")
    assert row.status == "proposed"
    row.params = json.dumps({"threshold": 0.42, "min_threshold": 0.40})
    await db.commit()
    with pytest.raises(RuleError) as e:
        await rule_evolution.activate(db, row.id, actor="user_009")
    assert e.value.code == "replay_degraded" and e.value.report["degraded"] is True
    assert (await db.get(GovernanceRule, row.id)).status == "rejected"
    assert await rule_evolution.active_params(db) == {}
    events = (await db.execute(select(propagation.PropagationEvent).where(
        propagation.PropagationEvent.event_type == "rule.rejected"))).scalars().all()
    assert len(events) == 1

    # 参数被改写成结构非法：同样上不了线（只有绕过 API 写库才会出现，fail-closed）
    bad = await rule_evolution.propose(
        db, rule_key=EVAL, raw_params={"threshold": 0.80, "min_threshold": 0.60},
        note="上调分线", proposed_by="user_007")
    bad.params = json.dumps({"threshold": 0.42, "min_threshold": 0.60})
    await db.commit()
    with pytest.raises(RuleError) as e:
        await rule_evolution.activate(db, bad.id, actor="user_009")
    assert e.value.code == "invalid_params"
    assert (await db.get(GovernanceRule, bad.id)).status == "proposed"
    assert await rule_evolution.active_params(db) == {}


@pytest.mark.asyncio
async def test_retire_refused_when_default_would_degrade(db, monkeypatch):
    """回落默认值也是一次生效参数变更：默认值劣于现行版本时拒绝淘汰。"""
    spec = rule_evolution.RULE_CATALOG[CONTRA]
    monkeypatch.setitem(rule_evolution.RULE_CATALOG, CONTRA,
                        dataclasses.replace(spec, default={"attributes": []}))
    row = await rule_evolution.propose(
        db, rule_key=CONTRA, raw_params={"attributes": ["sex"]},
        note="补上性别矛盾检测", proposed_by="user_007")
    assert row.status == "proposed"  # 相对有缺陷的默认值是改进
    await rule_evolution.activate(db, row.id, actor="user_009")
    with pytest.raises(RuleError) as e:
        await rule_evolution.retire(db, row.id, actor="user_009")
    assert e.value.code == "retire_degrades"
    assert (await db.get(GovernanceRule, row.id)).status == "active"
    assert await rule_evolution.active_params(db) == {CONTRA: {"attributes": ["sex"]}}


@pytest.mark.asyncio
async def test_lifecycle_state_errors(db):
    for call in (rule_evolution.activate, rule_evolution.retire):
        with pytest.raises(RuleError) as e:
            await call(db, "no-such-id", actor="regulator")
        assert e.value.code == "rule_not_found"
    row = await rule_evolution.propose(
        db, rule_key=TRIAGE, raw_params={"threshold": 0.75}, note="微调", proposed_by="user_007")
    with pytest.raises(RuleError) as e:
        await rule_evolution.retire(db, row.id, actor="regulator")
    assert e.value.code == "rule_not_active"
    await rule_evolution.activate(db, row.id, actor="regulator")
    with pytest.raises(RuleError) as e:
        await rule_evolution.activate(db, row.id, actor="regulator")
    assert e.value.code == "rule_not_proposed"
    with pytest.raises(RuleError) as e:
        await rule_evolution.replay(db, "nope", {})
    assert e.value.code == "unknown_rule"


@pytest.mark.asyncio
async def test_conflict_detection_reads_active_rule(db):
    """矛盾检测属性上线后，下一次检测即按新属性比对。"""
    db.add(_rec("r1", 7, "h" * 64, {"sex": "男", "blood_type": "A"}))
    db.add(_rec("r2", 7, "i" * 64, {"sex": "男", "blood_type": "B"}))
    await db.commit()
    first = await conflict.run_detection(db)
    assert first["contradictions"] == 0 and first["duplicates"] == 0

    row = await rule_evolution.propose(
        db, rule_key=CONTRA, raw_params={"attributes": ["sex", "blood_type"]},
        note="血型是稳定属性，纳入矛盾比对", proposed_by="user_007")
    await rule_evolution.activate(db, row.id, actor="user_009")
    # 上线闭包把新检出的属性矛盾标记复核
    event = (await db.execute(select(propagation.PropagationEvent).where(
        propagation.PropagationEvent.event_type == "rule.activated"))).scalars().one()
    assert any(a["ref"] == "user:7:blood_type" and a["action"] == "flag_review"
               for a in json.loads(event.affected))
    assert await conflict.count_governed_records(db) == 2

    second = await conflict.run_detection(db)
    assert second["contradictions"] == 1 and second["new_conflicts"] == 1
    con = (await db.execute(select(GovernanceConflict).where(
        GovernanceConflict.subject_type == "patient_attribute"))).scalars().one()
    assert con.subject_key == "user:7:blood_type"
    assert "血型" in con.detail


def test_contradictions_in_rows_isolation():
    """纯检测逻辑：同一患者多属性、跨患者互不串线。"""
    rows = [_rec("r1", 7, "h" * 64, {"sex": "男", "age": 50}),
            _rec("r2", 7, "i" * 64, {"sex": "女", "age": 50}),
            _rec("r3", 8, "j" * 64, {"sex": "男"})]
    found = conflict.contradictions_in_rows(rows, ["sex", "age"])
    assert [(f["user_id"], f["attribute"]) for f in found] == [("7", "sex")]
    assert found[0]["payload_a"]["record_id"] == "r1"
    assert conflict.contradictions_in_rows(rows, []) == []


def test_rule_table_registered_as_low_sensitivity():
    """规则表只存配置与聚合回放指标，不含个人数据（全部 ≤2 级）。"""
    from app.data_classification import registry
    assert all(meta["level"] <= 2 for meta in registry()["governance_rules"].values())
    assert get_field_level("governance_rules", "replay_report") == 2


# ---------------------------------------------------------------------------
# 路由 + RBAC（提案与上线分离）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_rules_routes_and_rbac(client):
    tc, factory = client
    regulator = issue_user_token(9, role="regulator")
    operator = issue_user_token(8, role="operator")
    member = issue_user_token(1, role="member")

    paths = [("get", "/api/governance/rules", None), ("get", "/api/governance/rules/history", None),
             ("post", "/api/governance/rules/replay", {"rule_key": EVAL, "params": {}}),
             ("post", "/api/governance/rules/propose", {"rule_key": EVAL, "params": {}, "note": "x"}),
             ("post", "/api/governance/rules/x/activate", None),
             ("post", "/api/governance/rules/x/retire", None)]
    for method, path, body in paths:
        kwargs = {"headers": {"X-User-Token": member}}
        if body is not None:
            kwargs["json"] = body
        assert getattr(tc, method)(path, **kwargs).status_code == 403, path
    async with factory() as s:
        assert len((await s.execute(select(AccessDenialLog))).scalars().all()) == 6

    catalog = tc.get("/api/governance/rules", headers={"X-User-Token": operator}).json()
    assert len(catalog["rules"]) == 6 and catalog["golden_version"] == 2
    assert all(r["source"] == "default" and r["version"] is None for r in catalog["rules"])

    preview = tc.post("/api/governance/rules/replay", json={
        "rule_key": EVAL, "params": {"threshold": 0.42, "min_threshold": 0.40}},
        headers={"X-User-Token": operator}).json()
    assert preview["degraded"] is True and "golden" in preview

    # 劣化提案：入库留痕为 rejected（200 + 报告），不是服务器错误
    rejected = tc.post("/api/governance/rules/propose", json={
        "rule_key": EVAL, "params": {"threshold": 0.42, "min_threshold": 0.40},
        "note": "想放宽"}, headers={"X-User-Token": operator})
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["proposed_by"] == "user_008"

    proposed = tc.post("/api/governance/rules/propose", json={
        "rule_key": TRIAGE, "params": {"threshold": 0.75}, "note": "复核经验"},
        headers={"X-User-Token": operator}).json()
    assert proposed["status"] == "proposed" and "golden" in proposed["replay_report"]

    # 调用方错误 → 422 并带 code
    for body, code in (({"rule_key": "nope", "params": {}, "note": "x"}, "unknown_rule"),
                       ({"rule_key": EVAL, "params": {"threshold": 0.3, "min_threshold": 0.6},
                         "note": "x"}, "invalid_params")):
        r = tc.post("/api/governance/rules/propose", json=body,
                    headers={"X-User-Token": operator})
        assert r.status_code == 422 and r.json()["detail"]["code"] == code, body
    # 请求体校验（空理由 / 非法 source）同样 422
    for body in ({"rule_key": EVAL, "params": {}, "note": ""},
                 {"rule_key": EVAL, "params": {}, "note": "x", "source": "gut"}):
        assert tc.post("/api/governance/rules/propose", json=body,
                       headers={"X-User-Token": operator}).status_code == 422

    # 上线/淘汰仅 regulator：operator 403
    assert tc.post(f"/api/governance/rules/{proposed['id']}/activate",
                   headers={"X-User-Token": operator}).status_code == 403
    assert tc.post(f"/api/governance/rules/{proposed['id']}/retire",
                   headers={"X-User-Token": operator}).status_code == 403
    activated = tc.post(f"/api/governance/rules/{proposed['id']}/activate",
                        headers={"X-User-Token": regulator})
    assert activated.status_code == 200 and activated.json()["status"] == "active"

    again = tc.post(f"/api/governance/rules/{proposed['id']}/activate",
                    headers={"X-User-Token": regulator})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "rule_not_proposed"
    blocked = tc.post(f"/api/governance/rules/{rejected.json()['id']}/activate",
                      headers={"X-User-Token": regulator})
    assert blocked.status_code == 409 and blocked.json()["detail"]["code"] == "rule_not_proposed"
    retired = tc.post(f"/api/governance/rules/{proposed['id']}/retire",
                      headers={"X-User-Token": regulator})
    assert retired.status_code == 200 and retired.json()["status"] == "retired"

    history = tc.get(f"/api/governance/rules/history?rule_key={TRIAGE}",
                     headers={"X-User-Token": regulator}).json()
    assert [(h["version"], h["status"]) for h in history["items"]] == [(1, "retired")]
    assert len(tc.get("/api/governance/rules/history",
                      headers={"X-User-Token": regulator}).json()["items"]) == 2
    async with factory() as s:
        stats = await rule_evolution.rule_stats(s)
    assert stats == {"rules": 6, "overrides_active": 0, "versions": 2,
                     "by_status": {"rejected": 1, "retired": 1}, "lifecycle_events": 2,
                     "chain_valid": True, "golden_version": 2}


@pytest.mark.asyncio
async def test_admin_console_token_runs_rule_lifecycle(client):
    """管理后台用 X-Admin-Token（超管）：提案 → 上线 → 淘汰 全程走得通。"""
    from app.routers.admin import _admin_credentials, _issue_admin_token

    tc, _factory = client
    username, _ = _admin_credentials()
    headers = {"X-Admin-Token": _issue_admin_token(username)}
    assert tc.get("/api/governance/rules", headers=headers).status_code == 200
    preview = tc.post("/api/governance/rules/replay",
                      json={"rule_key": TRIAGE, "params": {"threshold": 0.75}},
                      headers=headers)
    assert preview.status_code == 200 and preview.json()["degraded"] is False
    row = tc.post("/api/governance/rules/propose",
                  json={"rule_key": TRIAGE, "params": {"threshold": 0.75}, "note": "后台调整"},
                  headers=headers).json()
    assert row["status"] == "proposed" and row["proposed_by"] == "super_admin"
    activated = tc.post(f"/api/governance/rules/{row['id']}/activate", headers=headers)
    assert activated.status_code == 200 and activated.json()["status"] == "active"
    retired = tc.post(f"/api/governance/rules/{row['id']}/retire", headers=headers)
    assert retired.status_code == 200 and retired.json()["status"] == "retired"
    # 被超管淘汰后规则表无 active 版本：分流阈值回到代码默认值 0.60
    async with _factory() as s:
        effective = rule_evolution.params(await rule_evolution.active_params(s), TRIAGE)
        assert effective == {"threshold": 0.60}
