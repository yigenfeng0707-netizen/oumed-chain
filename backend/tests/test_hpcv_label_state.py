"""HPCV 标签防伪造、严格状态机与 ADS 单口径测试（WP6 / Spec §5.4）。

覆盖：
- 四态迁移矩阵（合法通过 / 非法抛 InvalidLabelTransition / 非法枚举报错）；
- ``build_labels`` 默认 ``simulate_double=False`` 永不产生模拟 certified；
  显式演练带 ``simulated`` 水印且禁止落库；
- ``POST /api/hpcv/pipeline/run`` 严格模式限 operator/regulator 并落审计；
- 仲裁仅允许 ``arbitrating → certified/annotated``，审核人取自 token；
- ``build_ads`` 优先 certified 标签终值，缺失回退规则预标；
- 仲裁 approve 后重跑管线保留 certified 终值与 arbitrating 标签，不删除不覆盖。

数据说明：测试夹具中的 certified/arbitrating 仅存在于内存测试库（模拟数据），
不写入线上演示库；真实数据认证另行安排。
"""

import os
import sys

import pandas as pd
import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    AccessDenialLog,
    Base,
    HpcvCohortRecord,
    HpcvLabel,
    TriageItem,
)
from app.services.hpcv import pipeline, store  # noqa: E402
from app.services.hpcv.labels import (  # noqa: E402
    LABEL_STATUSES,
    LABEL_TRANSITIONS,
    InvalidLabelTransition,
    validate_transition,
)


@pytest_asyncio.fixture
async def seeded_factory():
    """内存库 + 真实路径 ``run_and_verify`` 种子（不含任何模拟 certified）。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        await store.run_and_verify(session)
    yield factory
    await engine.dispose()


class _ClientCtx:
    """覆盖 get_db 指向测试内存库的 TestClient 上下文。"""

    def __init__(self, factory):
        self.factory = factory

    def __enter__(self):
        async def override_get_db():
            async with self.factory() as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db
        return TestClient(app)

    def __exit__(self, *exc):
        app.dependency_overrides.clear()
        return False


# ---------------------------------------------------------------------------
# T6.1 / T6.7 状态迁移矩阵
# ---------------------------------------------------------------------------

def test_transition_matrix_legal_and_illegal():
    """四态枚举 + 严格迁移表：仅四条合法边，其余一律抛错。"""
    assert LABEL_STATUSES == {"prelabel", "annotated", "arbitrating", "certified"}
    assert LABEL_TRANSITIONS == {
        "prelabel": {"arbitrating"},
        "annotated": {"arbitrating"},
        "arbitrating": {"certified", "annotated"},
        "certified": set(),
    }
    assert set(LABEL_TRANSITIONS) == LABEL_STATUSES

    legal = [
        ("prelabel", "arbitrating"),
        ("annotated", "arbitrating"),
        ("arbitrating", "certified"),
        ("arbitrating", "annotated"),
    ]
    for current in LABEL_STATUSES:
        for nxt in LABEL_STATUSES:
            if (current, nxt) in legal:
                validate_transition(current, nxt)  # 不抛错即合法
            else:
                with pytest.raises(InvalidLabelTransition):
                    validate_transition(current, nxt)

    # 专用异常是 ValueError 子类（服务层/路由层共用）
    assert issubclass(InvalidLabelTransition, ValueError)
    # 非法状态枚举本身也拦截
    with pytest.raises(InvalidLabelTransition):
        validate_transition("unknown", "certified")
    with pytest.raises(InvalidLabelTransition):
        validate_transition("prelabel", "bogus")


# ---------------------------------------------------------------------------
# T6.0a / T6.0e / T6.7 build_labels 默认防伪造
# ---------------------------------------------------------------------------

def _label_inputs():
    """构造含 A 类 / S4 / C 类与 E5 / E1 的最小造数输入。"""
    v = pd.DataFrame({
        "resident_id": ["P1", "P2", "P3"],
        "test_judge": ["G", "N", "P"],
    })
    endo = pd.DataFrame({
        "resident_id": ["P1", "P2"],
        "endo_class": ["E5", "E1"],
        "cancer_flag": [False, False],
        "pathology_text": ["", ""],
    })
    states = {
        "P1": ("S4", "B5"),        # 灰区 → arbitrating
        "P2": ("S1", "B2"),        # C 类 → prelabel
        "P3": ("A类人工", "B6"),   # A 类 → arbitrating
    }
    return v, endo, states


def test_build_labels_default_never_fabricates_certified():
    """默认 simulate_double=False：人工队列 arbitrating，其余 prelabel，无 certified。"""
    v, endo, states = _label_inputs()
    labels = pipeline.build_labels(v, pd.DataFrame(), endo, states)
    assert "certified" not in set(labels["status"])
    assert set(labels["status"]) <= {"prelabel", "arbitrating"}
    assert bool(labels["simulated"].any()) is False
    assert (labels["annotator_2"] == "").all()
    assert not labels["disagree"].any()

    by_key = {(r["resident_id"], r["label_type"]): r for r in labels.to_dict("records")}
    assert by_key[("P1", "感染状态")]["status"] == "arbitrating"  # S4 灰区入人工队列
    assert by_key[("P3", "感染状态")]["status"] == "arbitrating"  # A 类人工入队
    assert by_key[("P1", "内镜分级")]["status"] == "arbitrating"  # E5 A 类入队
    assert by_key[("P2", "感染状态")]["status"] == "prelabel"     # C 类直通
    assert by_key[("P2", "内镜分级")]["status"] == "prelabel"     # C 类直通


def test_build_labels_explicit_simulation_watermark_only_for_tests():
    """显式 simulate_double=True 仅测试/演练：带 simulated 水印，禁止落库。"""
    v, endo, states = _label_inputs()
    sim = pipeline.build_labels(v, pd.DataFrame(), endo, states, simulate_double=True)
    assert bool(sim["simulated"].all()) is True
    assert set(sim["status"]) <= LABEL_STATUSES
    assert "certified" in set(sim["status"])
    assert "prelabel" not in set(sim["status"])
    assert (sim["annotator_2"] != "").all()


@pytest.mark.asyncio
async def test_persist_pipeline_rejects_simulated_labels():
    """携带 simulated=True 水印的演练标签禁止写入平台库（防伪造）。"""
    fake = pd.DataFrame([{"simulated": True}])
    with pytest.raises(ValueError, match="模拟双标演练标签禁止写入平台库"):
        await store.persist_pipeline(None, {"labels": fake})


# ---------------------------------------------------------------------------
# T6.4 / T6.5 / T6.9 build_ads 单口径与 sync_ads_from_label 边界
# ---------------------------------------------------------------------------

def test_build_ads_prefers_certified_label_values():
    """ADS 单口径：certified 标签终值优先于 states/内镜规则值，缺失回退。"""
    dim = pd.DataFrame({
        "resident_id": ["R1", "R2"],
        "age_group": ["3", "3"],
        "gender": ["男", "女"],
        "community_code": ["C1", "C2"],
    })
    v = pd.DataFrame({
        "resident_id": ["R1", "R2"],
        "batch_id": ["B1", "B1"],
        "test_method": ["M1", "M1"],
        "dob_value": [1.0, 1.0],
        "dpm_value": [0.0, 0.0],
        "test_judge": ["N", "N"],
        "retest_flag": [False, False],
        "auth_complete": [True, True],
        "valid_person": [True, True],
        "alarm_flag": [False, False],
        "retest_result": [None, None],
        "test_date": ["2026-01-02", "2026-01-02"],
    })
    endo = pd.DataFrame({
        "resident_id": ["R1", "R2"],
        "endo_class": ["E5", "E1"],
        "pathology_text": ["", ""],
        "cancer_flag": [False, False],
    })
    follow = pd.DataFrame(columns=["resident_id", "respond_flag", "visit_status"])
    states = {"R1": ("S2", "B1"), "R2": ("S1", "B2")}
    eradicated = pd.Series({"R1": False, "R2": False})

    labels = pd.DataFrame([
        # R1 认证终值改写规则预标（S2→S3 / E5→E3）
        {"resident_id": "R1", "label_type": "感染状态", "label_value": "S3",
         "status": "certified"},
        {"resident_id": "R1", "label_type": "内镜分级", "label_value": "E3",
         "status": "certified"},
        # R2 非 certified（arbitrating/prelabel）不得覆盖规则值
        {"resident_id": "R2", "label_type": "感染状态", "label_value": "S5",
         "status": "arbitrating"},
        {"resident_id": "R2", "label_type": "内镜分级", "label_value": "E4",
         "status": "prelabel"},
    ])
    ads = pipeline.build_ads(dim, v, endo, follow, labels, states, eradicated)
    by_id = ads.set_index("resident_id")
    assert by_id.loc["R1", "infection_state"] == "S3"
    assert by_id.loc["R1", "endoscopy_class"] == "E3"
    assert by_id.loc["R2", "infection_state"] == "S1"       # 回退 states 预标
    assert by_id.loc["R2", "endoscopy_class"] == "E1"       # 回退规则内镜值

    # 无任何 certified 时全部回退规则值（真实路径默认态）
    plain = labels.assign(status="prelabel")
    ads2 = pipeline.build_ads(dim, v, endo, follow, plain, states, eradicated)
    by_id2 = ads2.set_index("resident_id")
    assert by_id2.loc["R1", "infection_state"] == "S2"
    assert by_id2.loc["R1", "endoscopy_class"] == "E5"


@pytest.mark.asyncio
async def test_sync_ads_from_label_only_accepts_certified_target_types():
    """sync_ads_from_label：仅 certified 且类型为感染状态/内镜分级才回写。"""
    non_cert = HpcvLabel(
        id="LX1", resident_id="R1", label_type="感染状态", label_value="S1",
        pre_label="S1", status="arbitrating")
    assert await store.sync_ads_from_label(None, non_cert) is None
    other_type = HpcvLabel(
        id="LX2", resident_id="R1", label_type="胃癌结局", label_value="阳性",
        pre_label="阳性", status="certified")
    assert await store.sync_ads_from_label(None, other_type) is None


# ---------------------------------------------------------------------------
# T6.8 权限 / 审计 / 状态机 / 审核人身份
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pipeline_run_role_guard_and_audit(
        seeded_factory, strict_mode, make_user_token, monkeypatch):
    """严格模式下 /pipeline/run：非授权 403 / 无 token 401；授权 200 并写审计。"""
    factory = seeded_factory
    # deps._log_denial 走 app.database.async_session：重定向到测试内存库，避免污染本地库
    monkeypatch.setattr("app.database.async_session", factory)
    with _ClientCtx(factory) as client:
        # 无 token → 401（require_roles 守卫）
        assert client.post("/api/hpcv/pipeline/run").status_code == 401
        # member 角色 → 403
        member = make_user_token(role="member", uid=2)
        resp_m = client.post("/api/hpcv/pipeline/run",
                             headers={"X-User-Token": member})
        assert resp_m.status_code == 403
        # operator 允许 → 200 且写成功审计记录
        operator = make_user_token(role="operator", uid=10)
        resp_o = client.post("/api/hpcv/pipeline/run",
                             headers={"X-User-Token": operator})
        assert resp_o.status_code == 200
        assert resp_o.json()["gate_run"]["passed_count"] == 13
        # regulator 允许 → 200
        regulator = make_user_token(role="regulator", uid=11)
        resp_r = client.post("/api/hpcv/pipeline/run",
                             headers={"X-User-Token": regulator})
        assert resp_r.status_code == 200

    async with factory() as s:
        logs = (await s.execute(
            select(AccessDenialLog).where(AccessDenialLog.reason == "pipeline_run")
        )).scalars().all()
        assert {(row.target_user_id, row.status_code) for row in logs} == {
            ("user_010", 200), ("user_011", 200),
        }
        assert all(row.path == "/api/hpcv/pipeline/run" for row in logs)
        assert all(row.token_present is True for row in logs)
        # 拒绝亦留痕（role_forbidden）
        denials = (await s.execute(
            select(AccessDenialLog).where(AccessDenialLog.reason == "role_forbidden")
        )).scalars().all()
        assert len(denials) == 1 and denials[0].status_code == 403


@pytest.mark.asyncio
async def test_arbitrate_state_machine_identity_and_ads_sync(
        seeded_factory, strict_mode, make_user_token, monkeypatch):
    """严格模式仲裁：非 arbitrating 一律 409；approve 认证+同步 ADS；身份取 token。"""
    factory = seeded_factory
    monkeypatch.setattr("app.database.async_session", factory)
    header = {"X-User-Token": make_user_token(role="doctor", uid=7)}

    async with factory() as s:
        prelabeled = (await s.execute(
            select(HpcvLabel).where(HpcvLabel.status == "prelabel").limit(1)
        )).scalar_one()
        arb_endo = (await s.execute(
            select(HpcvLabel).where(HpcvLabel.status == "arbitrating",
                                    HpcvLabel.label_type == "内镜分级").limit(1)
        )).scalar_one()
        arb_inf = (await s.execute(
            select(HpcvLabel).where(HpcvLabel.status == "arbitrating",
                                    HpcvLabel.label_type == "感染状态").limit(1)
        )).scalar_one()
        pre_id, pre_value = prelabeled.id, prelabeled.label_value
        pre_rid = prelabeled.resident_id
        endo_id, endo_rid = arb_endo.id, arb_endo.resident_id
        inf_id, inf_rid = arb_inf.id, arb_inf.resident_id
        ads_pre = await s.get(HpcvCohortRecord, pre_rid)
        ads_pre_state = (ads_pre.infection_state, ads_pre.endoscopy_class)
        ads_inf_before = (await s.get(HpcvCohortRecord, inf_rid)).infection_state

    with _ClientCtx(factory) as client:
        # 无 token → 401（严格模式下 get_current_user）
        assert client.post(
            f"/api/hpcv/labels/{endo_id}/arbitrate",
            json={"action": "approve", "final_value": "E3"}).status_code == 401

        # prelabel 非 arbitrating：approve/reject 一律 409，label 与 ADS 均不变
        for action in ("approve", "reject"):
            resp = client.post(
                f"/api/hpcv/labels/{pre_id}/arbitrate",
                json={"action": action, "final_value": "S2", "reviewer_id": "AR-01"},
                headers=header)
            assert resp.status_code == 409
            assert "非法标签状态迁移" in resp.json()["detail"]
        async with factory() as s:
            row = await s.get(HpcvLabel, pre_id)
            assert row.status == "prelabel" and row.label_value == pre_value
            ads = await s.get(HpcvCohortRecord, pre_rid)
            assert (ads.infection_state, ads.endoscopy_class) == ads_pre_state

        # arbitrating + approve → certified，body 伪造 reviewer_id 无效
        resp = client.post(
            f"/api/hpcv/labels/{endo_id}/arbitrate",
            json={"action": "approve", "final_value": "E3", "note": "核实降级",
                  "reviewer_id": "FAKE-AR"},
            headers=header)
        assert resp.status_code == 200
        body = resp.json()
        assert body["label"]["status"] == "certified"
        assert body["label"]["label_value"] == "E3"
        assert body["label"]["arbiter"] == "user_007"
        assert body["label"]["arbiter"] != "FAKE-AR"
        assert body["review"]["reviewer_id"] == "user_007"
        async with factory() as s:
            ads = await s.get(HpcvCohortRecord, endo_rid)
            assert ads.endoscopy_class == "E3"
            item = (await s.execute(
                select(TriageItem).where(
                    TriageItem.conclusion_key == f"hpcv_内镜分级:{endo_id}")
            )).scalar_one()
            assert item.status == "approved" and item.reviewer_id == "user_007"

        # certified 终态不可再迁移（approve/reject 均 409）
        for action in ("approve", "reject"):
            resp = client.post(
                f"/api/hpcv/labels/{endo_id}/arbitrate",
                json={"action": action, "final_value": "E5"}, headers=header)
            assert resp.status_code == 409

        # arbitrating + reject → annotated；ADS 保持原值；annotated 不可再迁移
        resp = client.post(
            f"/api/hpcv/labels/{inf_id}/arbitrate",
            json={"action": "reject", "note": "退回重标", "reviewer_id": "FAKE-AR"},
            headers=header)
        assert resp.status_code == 200
        assert resp.json()["label"]["status"] == "annotated"
        async with factory() as s:
            ads = await s.get(HpcvCohortRecord, inf_rid)
            assert ads.infection_state == ads_inf_before
            row = await s.get(HpcvLabel, inf_id)
            assert row.status == "annotated" and row.arbiter == "user_007"
        for action in ("approve", "reject"):
            resp = client.post(
                f"/api/hpcv/labels/{inf_id}/arbitrate",
                json={"action": action}, headers=header)
            assert resp.status_code == 409


# ---------------------------------------------------------------------------
# T6.10 仲裁 approve → 重跑保留终值；persist_pipeline 不删/不覆盖人工审核态
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_approve_then_rerun_preserves_certified_and_arbitrating(seeded_factory):
    """approve 后重跑管线：certified 终值与 arbitrating 标签均保留，ADS 不丢终值。"""
    factory = seeded_factory
    async with factory() as s:
        arb_endo = (await s.execute(
            select(HpcvLabel).where(HpcvLabel.status == "arbitrating",
                                    HpcvLabel.label_type == "内镜分级").limit(1)
        )).scalar_one()
        endo_id, endo_rid = arb_endo.id, arb_endo.resident_id

    # 通过 API 仲裁 approve（默认测试态 actor=anonymous，仍走完整状态机与 ADS 同步）
    with _ClientCtx(factory) as client:
        resp = client.post(
            f"/api/hpcv/labels/{endo_id}/arbitrate",
            json={"action": "approve", "final_value": "E3", "note": "重跑保留验证"})
        assert resp.status_code == 200
        assert resp.json()["label"]["status"] == "certified"
    async with factory() as s:
        ads = await s.get(HpcvCohortRecord, endo_rid)
        assert ads.endoscopy_class == "E3"
        # 另取一条 arbitrating 标签改写值：重跑不得覆盖/删除人工审核态
        arb_inf = (await s.execute(
            select(HpcvLabel).where(HpcvLabel.status == "arbitrating",
                                    HpcvLabel.label_type == "感染状态",
                                    HpcvLabel.resident_id != endo_rid).limit(1)
        )).scalar_one()
        arb_id, arb_orig = arb_inf.id, arb_inf.label_value
        arb_sentinel = "S3" if arb_orig != "S3" else "S2"
        arb_inf.label_value = arb_sentinel
        await s.commit()

    # 重跑全链路（真实路径 simulate_double=False）
    async with factory() as s:
        await store.run_and_verify(s)

    async with factory() as s:
        labels = (await s.execute(select(HpcvLabel))).scalars().all()
        assert len(labels) == 1445  # 不重复、不丢失
        cert = await s.get(HpcvLabel, endo_id)
        assert cert is not None and cert.status == "certified"
        assert cert.label_value == "E3"
        kept = await s.get(HpcvLabel, arb_id)
        assert kept is not None and kept.status == "arbitrating"
        assert kept.label_value == arb_sentinel
        ads = await s.get(HpcvCohortRecord, endo_rid)
        assert ads.endoscopy_class == "E3"  # ADS 单口径终值不被重跑抹掉
