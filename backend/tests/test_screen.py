"""动态大屏聚合接口（/api/screen/overview）测试。

- 空库也能 200 返回结构完整、各模块 available=True；
- 写入真实行后计数/分组/验链/事件流正确；
- 返回体不含 PHI / 自由文本 / payload / manifest 等敏感字段；
- 15s 缓存命中不重复查库；单模块异常降级不影响其它模块；
- DEMO_MODE=false 下仍匿名可用（不挂鉴权依赖，不写 access_denial_logs）。
"""

import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.models import (  # noqa: E402
    Base,
    ChainAnchor,
    DataProduct,
    DataTransaction,
    ExchangeApplication,
    FederationJob,
    HpcvGateRun,
    HpcvLabel,
    HpcvResident,
    HpcvScreeningVisit,
    PropagationEvent,
    TriageItem,
)
from app.routers import screen  # noqa: E402

GENESIS = "0" * 64
H1 = "a" * 64
H2 = "b" * 64
H3 = "c" * 64


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    screen.clear_cache()
    yield factory
    screen.clear_cache()
    await engine.dispose()


async def _seed(factory):
    async with factory() as db:
        now = datetime(2026, 12, 24, 8, 0, 0, tzinfo=UTC)
        db.add_all([
            PropagationEvent(
                id="evt-1", event_type="patient.transferred", source_object="patient:user_001",
                payload='{"note": "患者张三 13800000000 转院"}', affected='[{"ref": "张三"}]',
                affected_count=3, status="executed", prev_hash=GENESIS, event_hash=H1,
                seq=1, created_at=now,
            ),
            PropagationEvent(
                id="evt-2", event_type="triage.reviewed", source_object="triage:t1",
                payload='{"note": "复核意见自由文本"}', affected="[]",
                affected_count=1, status="executed", prev_hash=H1, event_hash=H2,
                seq=2, created_at=now,
            ),
            FederationJob(
                id="job-1", task="hf_readmission", rounds=12, status="done",
                result='{"final_auc": 0.6914}', duration_ms=121,
                prev_hash=GENESIS, event_hash=H1, seq=1, created_at=now,
            ),
            DataProduct(id="p1", name="脱敏结构化病历数据集", provider="瓯医数链治理平台",
                        data_type="治理产物", price=1000, status="在售"),
            DataTransaction(id="t1", product_id="p1", product_name="脱敏结构化病历数据集",
                            buyer="应用生态", amount=50000, status="已成交",
                            purpose="临床科研分析", prev_hash=GENESIS, event_hash=H1,
                            seq=1, created_at=now),
            ExchangeApplication(id="app-1", app_name="影像预标注服务", provider="三甲医院",
                                status="certified", self_built=False, manifest='{"secret": "x"}',
                                qa_results='[{"rule": "phi_zero_residual", "passed": true, "detail": "masked"}]',
                                certificate_hash="d" * 64, prev_hash=GENESIS, event_hash=H2,
                                seq=1, created_at=now),
            TriageItem(id="tr-1", source="hpcv", subject_ref="HPCV000001",
                       conclusion_key="hpv-risk", conclusion="胃癌即时风险 12%",
                       confidence=0.5, threshold=0.6, status="pending", created_at=now),
            TriageItem(id="tr-2", source="cancer", subject_ref="u1",
                       conclusion_key="lung-risk", conclusion="肺癌风险 30%",
                       confidence=0.9, threshold=0.6, status="auto", created_at=now),
            HpcvResident(id="HPCV000001", age=50, gender="男", community_code="C1",
                         age_group="50-54"),
            HpcvScreeningVisit(id="V000001", resident_id="HPCV000001", batch_id="GV1.0-DEMO",
                               org_code="O1", register_channel="现场", test_method="C13",
                               valid_person=True),
            HpcvLabel(id="L000001", resident_id="HPCV000001", label_type="感染状态",
                      status="prelabel"),
            HpcvLabel(id="L000002", resident_id="HPCV000001", label_type="感染状态",
                      status="certified"),
            HpcvGateRun(id="g1", batch_id="GV1.0-DEMO", passed_count=16, total_count=16,
                        certificate_hash="e" * 64, prev_hash=GENESIS, event_hash=H3,
                        seq=1, created_at=now),
            ChainAnchor(tip_hash="f" * 64, fed_tip=H1, market_tip=H1, event_count=3,
                        status="anchored", created_at=now),
        ])
        await db.commit()


async def test_overview_empty_db(session_factory):
    out = await screen.build_overview(session_factory)
    assert out["generated_at"]
    assert out["cache_ttl_seconds"] == 15
    for key in ("ontology", "governance", "federation", "market", "hpcv", "chains"):
        assert out[key]["available"] is True, key
    # 单测环境 orchestrator 未初始化：KB 允许 available=False，但字段必须齐全
    assert "available" in out["kb"] and "total_documents" in out["kb"]
    assert out["ontology"]["objects"] >= 30
    assert len(out["ontology"]["edges"]) >= 30
    assert out["feed"] == []


async def test_overview_real_counts_chain_and_feed(session_factory):
    await _seed(session_factory)
    out = await screen.build_overview(session_factory)

    gov = out["governance"]
    assert gov["triage"]["total"] == 2
    assert gov["triage"]["by_status"] == {"pending": 1, "auto": 1}
    assert gov["triage"]["auto_rate"] == 0.5
    assert gov["access_denials"]["count_401_403"] == 0

    fed = out["federation"]
    assert fed["jobs"]["total"] == 1
    assert fed["jobs"]["latest_final_auc"] == 0.6914

    market = out["market"]
    assert market["products"]["total"] == 1
    assert market["transactions"]["total"] == 1
    assert market["transactions"]["completed_amount"] == 50000
    assert market["exchange"]["by_status"] == {"certified": 1}

    hpcv = out["hpcv"]
    assert hpcv["cohort"]["residents"] == 1
    assert hpcv["cohort"]["valid_persons"] == 1
    assert hpcv["cohort"]["labels_by_status"] == {"prelabel": 1, "certified": 1}
    assert hpcv["latest_gate"]["passed"] == 16
    assert hpcv["real_caliber"]["kappa"] == 0.9085

    chains = out["chains"]
    assert chains["propagation"] == {"valid": True, "count": 2, "broken_at": None}
    assert chains["federation"]["valid"] is True
    assert chains["market"]["valid"] is True
    assert chains["anchors"]["latest"]["status"] == "anchored"

    feed = out["feed"]
    assert len(feed) >= 5
    kinds = {f["kind"] for f in feed}
    assert {"ontology", "federation", "market", "exchange", "hpcv", "anchor"} <= kinds


async def test_overview_has_no_phi_or_free_text(session_factory):
    await _seed(session_factory)
    import json

    blob = json.dumps(await screen.build_overview(session_factory), ensure_ascii=False)
    for forbidden in (
        "张三", "13800000000", "胃癌即时风险", "肺癌风险", "复核意见自由文本",
        "临床科研分析", "masked", '"secret"', "subject_ref", "conclusion", "payload",
    ):
        assert forbidden not in blob, forbidden


async def test_overview_cache_and_module_fault_isolation(session_factory, monkeypatch):
    await _seed(session_factory)
    first = await screen.build_overview(session_factory)
    # 新增一行但缓存未过期：仍返回缓存快照
    async with session_factory() as db:
        db.add(DataProduct(id="p2", name="新数据集", provider="医院", data_type="数据集"))
        await db.commit()
    second = await screen.build_overview(session_factory)
    assert second["market"]["products"]["total"] == first["market"]["products"]["total"]

    # 单模块抛错：返回 available=False，其它模块正常
    async def boom(db):
        raise RuntimeError("db down")

    screen.clear_cache()
    monkeypatch.setattr(screen, "_sec_market", boom)
    out = await screen.build_overview(session_factory)
    assert out["market"] == {"available": False, "error": "query_failed"}
    assert out["ontology"]["available"] is True
    assert out["hpcv"]["available"] is True


async def test_overview_anonymous_even_in_strict_mode(session_factory, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "DEMO_MODE", False)
    screen.clear_cache()
    out = await screen.build_overview(session_factory)
    assert out["demo_mode"] is False
    assert out["ontology"]["available"] is True
