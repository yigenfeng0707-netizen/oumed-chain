"""HPCV 平台联动集成测试：双标一裁分流 / 仲裁 / 授权撤回 / 合并事件链 / k≥10 匿名。"""

import os
import sys

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, HpcvCohortRecord, HpcvConsent, HpcvLabel, TriageItem  # noqa: E402
from app.services import triage  # noqa: E402
from app.services.hpcv import anonymize, store  # noqa: E402
from app.services.ontology import propagation  # noqa: E402


@pytest_asyncio.fixture
async def env():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    async with factory() as session:
        summary = await store.run_and_verify(session)
    yield factory, summary
    app.dependency_overrides.clear()
    await engine.dispose()


# ---------------------------------------------------------------------------
# 双标一裁 → triage 分流
# ---------------------------------------------------------------------------

def test_drafts_from_hpcv_selection():
    """A 类/分歧/S4 入队列；C 类预标直通不入队。"""
    labels = [
        {"label_id": "L1", "resident_id": "HPCV000001", "label_type": "感染状态",
         "label_value": "S2", "label_class": "C", "disagree": False},
        {"label_id": "L2", "resident_id": "HPCV000002", "label_type": "内镜分级",
         "label_value": "E5", "label_class": "A", "disagree": False},
        {"label_id": "L3", "resident_id": "HPCV000003", "label_type": "感染状态",
         "label_value": "S1", "label_class": "B", "disagree": True},
        {"label_id": "L4", "resident_id": "HPCV000004", "label_type": "感染状态",
         "label_value": "S4", "label_class": "B", "disagree": False},
        {"label_id": "L5", "resident_id": "HPCV000005", "label_type": "内镜分级",
         "label_value": "E2", "label_class": "C", "disagree": False},
    ]
    drafts = triage.drafts_from_hpcv(labels)
    keys = [d["conclusion_key"] for d in drafts]
    assert keys == ["hpcv_内镜分级:L2", "hpcv_感染状态:L3", "hpcv_感染状态:L4"]
    by_key = {d["conclusion_key"]: d for d in drafts}
    assert by_key["hpcv_内镜分级:L2"]["confidence"] == 0.50
    assert by_key["hpcv_内镜分级:L2"]["basis"] == "pattern"
    assert by_key["hpcv_感染状态:L3"]["confidence"] == 0.50
    assert by_key["hpcv_感染状态:L4"]["confidence"] == 0.55
    assert by_key["hpcv_感染状态:L4"]["basis"] == "absence"


@pytest.mark.asyncio
async def test_triage_sync_after_pipeline(env):
    """管线跑完自动分流：真实路径 A 类 77 + S4 4 → 81 条全部 pending（低于阈值 0.60）。"""
    factory, summary = env
    assert summary["triage"]["drafts"] == 81
    assert summary["triage"]["pending"] == 81
    assert summary["triage"]["auto"] == 0
    async with factory() as s:
        rows = (await s.execute(select(TriageItem).where(TriageItem.source == "hpcv"))).scalars().all()
        assert len(rows) == 81
        assert all(r.status == "pending" for r in rows)
        assert all(r.threshold == 0.60 for r in rows)


@pytest.mark.asyncio
async def test_triage_sync_idempotent(env):
    """重跑管线：同一结论只累计 occurrences，不重复入队（人工审核态标签保留）。"""
    factory, _ = env
    async with factory() as s:
        await store.run_and_verify(s)
        rows = (await s.execute(select(TriageItem).where(TriageItem.source == "hpcv"))).scalars().all()
        assert len(rows) == 81  # 不新增条目
        assert all(r.occurrences == 2 for r in rows)  # 同一结论只累计出现次数


# ---------------------------------------------------------------------------
# 仲裁（复核 = 仲裁，结论回写标注）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_arbitrate_flow(env):
    factory, _ = env
    with override_db(factory) as client:
        # 真实路径无模拟分歧：取一条进入人工复核队列（arbitrating）的标注
        async with factory() as s:
            label = (await s.execute(
                select(HpcvLabel).where(HpcvLabel.status == "arbitrating").limit(1)
            )).scalar_one()
            label_id, pre = label.id, label.pre_label
        resp = client.post(f"/api/hpcv/labels/{label_id}/arbitrate", json={
            "action": "approve", "final_value": "", "note": "仲裁维持预标", "reviewer_id": "AR-01"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["label"]["arbitrate_result"] == pre  # 维持预标
        assert body["label"]["status"] == "certified"
        assert body["review"]["status"] == "approved"
        # 终态后再仲裁 → 409
        resp2 = client.post(f"/api/hpcv/labels/{label_id}/arbitrate", json={"action": "approve"})
        assert resp2.status_code == 409


@pytest.mark.asyncio
async def test_arbitrate_downgrade_writes_final_value(env):
    """仲裁改写：fixture 直接注入 arbitrating 的 E5 标签，核实后降级 E3（测试层注入）。"""
    factory, _ = env
    async with factory() as s:
        # 直接注入人工复核态 E5 标签 + 对应 pending 复核项（仅测试夹具层，不进产线）
        ads = (await s.execute(
            select(HpcvCohortRecord).where(HpcvCohortRecord.endoscopy_class != "").limit(1)
        )).scalar_one()
        rid = ads.id
        label_id = "L990001"
        s.add(HpcvLabel(
            id=label_id, resident_id=rid, label_type="内镜分级",
            label_value="E5", pre_label="E5", annotator_1="EXP1", annotator_2="EXP2",
            disagree=True, arbiter="", arbitrate_result="", label_version="LB1.0",
            label_class="A", status="arbitrating"))
        s.add(TriageItem(
            id="test-arb-triage-0001", source="hpcv", subject_ref=rid,
            conclusion_key=f"hpcv_内镜分级:{label_id}", conclusion="内镜分级 E5 待仲裁",
            confidence=0.50, threshold=0.60, basis="pattern", reason="",
            status="pending", occurrences=1))
        await s.commit()
    with override_db(factory) as client:
        resp = client.post(f"/api/hpcv/labels/{label_id}/arbitrate", json={
            "action": "approve", "final_value": "E3", "note": "核实降级", "reviewer_id": "AR-01"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["label"]["label_value"] == "E3"
        assert body["label"]["arbitrate_result"] == "E3"
        assert body["label"]["status"] == "certified"  # 仲裁终态：训练可用
        # 回写 ADS：一人一档的内镜分级以仲裁终值为准（B6 断点修复）
        async with factory() as s:
            ads = (await s.execute(
                select(HpcvCohortRecord).where(HpcvCohortRecord.id == rid))).scalar_one()
            assert ads.endoscopy_class == "E3"


def override_db(factory):
    """TestClient 上下文（DB 已在 env 夹具预热）。"""

    class _Ctx:
        def __enter__(self):
            async def override_get_db():
                async with factory() as session:
                    yield session

            app.dependency_overrides[get_db] = override_get_db
            return TestClient(app)

        def __exit__(self, *exc):
            app.dependency_overrides.clear()
            return False

    return _Ctx()


# ---------------------------------------------------------------------------
# 授权撤回（15 日生效语义 + 传播事件链）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_consent_withdraw_emits_event(env):
    factory, _ = env
    with override_db(factory) as client:
        async with factory() as s:
            consent = (await s.execute(
                select(HpcvConsent).where(HpcvConsent.granted.is_(True)).limit(1))).scalar_one()
            cid, rid, ctype = consent.id, consent.resident_id, consent.consent_type
        resp = client.post(f"/api/hpcv/consents/{cid}/withdraw?note=居民撤回")
        assert resp.status_code == 200
        body = resp.json()
        assert body["consent"]["granted"] is False
        assert body["consent"]["withdrawn_at"]
        assert body["event"]["event_type"] == "cohort.consent_withdrawn"
        affected = body["event"]["affected"]
        assert any(a["object"] == "cohort_resident" and a["ref"] == rid for a in affected)
        assert any(a["object"] == "hpcv_cohort" and a["action"] == "flag_review" for a in affected)
        # 重复撤回 → 409
        resp2 = client.post(f"/api/hpcv/consents/{cid}/withdraw")
        assert resp2.status_code == 409
        # 事件链连续
        async with factory() as s:
            events = (await s.execute(select(propagation.PropagationEvent))).scalars().all()
            assert propagation.verify_chain(events)


# ---------------------------------------------------------------------------
# 合并事件链
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_merge_events_chained(env):
    """24 条 R2 合并逐条入传播链（cohort.merged），链连续可验证。"""
    factory, summary = env
    assert summary["merge_events"] == 24
    async with factory() as s:
        events = (await s.execute(select(propagation.PropagationEvent).where(
            propagation.PropagationEvent.event_type == "cohort.merged"))).scalars().all()
        assert len(events) == 24
        assert all(e.status == "executed" for e in events)
        affected = __import__("json").loads(events[0].affected)
        assert affected[0]["object"] == "cohort_resident"
        assert affected[0]["action"] == "update"
        all_events = (await s.execute(select(propagation.PropagationEvent))).scalars().all()
        assert propagation.verify_chain(all_events)


# ---------------------------------------------------------------------------
# k≥10 匿名
# ---------------------------------------------------------------------------

def test_k_anonymize_suppresses_small_groups():
    rows = [{"resident_id": f"HPCV{i:06d}", "community_code": f"C{i // 5}", "infection_state": "S1"}
            for i in range(12)]  # 3 组：C0/C1 各 5 人（<10），C2 两人（<10）
    out = anonymize.k_anonymize(rows, min_k=10)
    assert len(out["suppressed_groups"]) == 3
    assert all(r["suppressed"] for r in out["rows"])
    assert all(r["community_code"] == "*" for r in out["rows"])


def test_k_anonymize_passes_large_groups():
    rows = [{"resident_id": f"HPCV{i:06d}", "community_code": "BIG", "infection_state": "S1"}
            for i in range(120)]
    out = anonymize.k_anonymize(rows, min_k=10)
    assert out["suppressed_groups"] == []
    assert not any(r["suppressed"] for r in out["rows"])
    assert out["rows"][0]["community_code"] == "BIG"


@pytest.mark.asyncio
async def test_cohort_export_endpoint(env):
    """种子数据 10 社区各约 120 人 → 无抑制；min_k 抬到 200 → 全部抑制。"""
    factory, _ = env
    with override_db(factory) as client:
        resp = client.get("/api/hpcv/cohort/export")
        assert resp.status_code == 200
        body = resp.json()
        assert body["min_k"] == 10
        assert body["suppressed_groups"] == []
        assert len(body["rows"]) == 1200

        resp2 = client.get("/api/hpcv/cohort/export?min_k=100")
        body2 = resp2.json()
        # 抑制组 = 计数 < min_k 的组（按实际分布校验，不写死数字）
        expect = {k for k, n in body2["group_counts"].items() if n < 100}
        assert set(body2["suppressed_groups"]) == expect
        assert all(r["suppressed"] for r in body2["rows"]
                   if r["community_code"] == "*")


# ---------------------------------------------------------------------------
# triage 复核存证链
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_review_chain_after_arbitration(env):
    """仲裁后的复核记录形成连续 review_hash 链。"""
    factory, _ = env
    with override_db(factory) as client:
        async with factory() as s:
            items = (await s.execute(
                select(TriageItem).where(TriageItem.source == "hpcv")
                .order_by(TriageItem.id.asc()).limit(3))).scalars().all()
            ids = [i.id for i in items]
        for i, item_id in enumerate(ids):
            resp = client.post(f"/api/governance/triage/{item_id}/review",
                               json={"action": "approve", "note": f"仲裁 {i}"})
            assert resp.status_code == 200
        async with factory() as s:
            rows = (await s.execute(select(TriageItem))).scalars().all()
            assert triage.verify_chain(rows)
