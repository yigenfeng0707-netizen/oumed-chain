"""HPCV API 测试：in-memory 库 + run_and_verify（真实五源 CSV）→ 端点行为。"""

import os
import sys

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402
from app.services.hpcv import store  # noqa: E402


@pytest_asyncio.fixture
async def client():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    # 预跑一次全链路（真实五源 CSV → 落库 → 门禁证书）
    async with factory() as session:
        await store.run_and_verify(session)
    yield TestClient(app)
    app.dependency_overrides.clear()
    await engine.dispose()


def test_sources_endpoint(client):
    resp = client.get("/api/hpcv/sources")
    assert resp.status_code == 200
    body = resp.json()
    assert body["dataset_version"] == "GV1.0"
    assert len(body["sources"]) == 5
    dialects = " ".join(s["dialect"] for s in body["sources"])
    assert "EN-" in dialects and "拼音" in dialects  # 五源方言真实异构


def test_pipeline_run_reproducible(client):
    """重跑管线：数字可复现、门禁 16/16、证书入链。"""
    resp = client.post("/api/hpcv/pipeline/run")
    assert resp.status_code == 200
    body = resp.json()
    assert body["counts"]["residents"] == 1200
    assert body["counts"]["visits"] == 1653
    assert body["persons_count"] == 1224
    assert body["gate_run"]["all_passed"] is True
    assert body["gate_run"]["passed_count"] == body["gate_run"]["total_count"] == 16
    assert body["gate_run"]["certificate_hash"]
    assert body["metrics"]["标注 Kappa（分类型最小）"] == "0.963"
    assert body["s_distribution"]["S2"] == 305


def test_overview_endpoint(client):
    resp = client.get("/api/hpcv/overview")
    assert resp.status_code == 200
    body = resp.json()
    assert body["residents"] == 1200
    assert body["visits"] == 1653
    assert body["valid_persons"] == 1492
    assert body["merge"] == {"auto_merged": 24, "pending": 0}
    assert body["labels"]["total"] == 1445
    assert body["labels"]["disagree"] == 8
    assert body["s_distribution"]["S1"] == 719
    assert body["e_distribution"]["E5"] == 27
    assert body["gate"]["all_passed"] is True


def test_gates_endpoint(client):
    resp = client.get("/api/hpcv/gates")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_count"] == 16 and body["passed_count"] == 16
    gates = {r["gate"] for r in body["results"]}
    assert gates == {"G0 源完整性", "G1 唯一性", "G2 完整性",
                     "G3 授权合规", "G4 结果有效性", "G5 标注一致性"}
    # 证书链首行 prev_hash 为 genesis
    assert body["prev_hash"] == "0" * 64
    assert len(body["event_hash"]) == 64


def test_gates_404_before_run():
    """未运行门禁时 404（独立于预跑夹具的全新库）。"""
    import asyncio

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    async def _run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        async def override_get_db():
            async with factory() as session:
                yield session

        app.dependency_overrides[get_db] = override_get_db
        try:
            tc = TestClient(app)
            resp = tc.get("/api/hpcv/gates")
            assert resp.status_code == 404
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(_run())


def test_merge_log_endpoint(client):
    resp = client.get("/api/hpcv/merge-log")
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 24
    assert all(r["rule"] == "R2" for r in rows)
    assert all(r["to_resident"].startswith("HPCV") for r in rows)
    assert all(r["from_key"].endswith("D") for r in rows)  # 源人员键保留原貌


def test_cohort_endpoint_paged_and_filtered(client):
    resp = client.get("/api/hpcv/cohort?page=1&page_size=50")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1200
    assert len(body["items"]) == 50
    assert body["items"][0]["dataset_version"] == "GV1.0"

    resp2 = client.get("/api/hpcv/cohort?state=S2&page_size=200")
    body2 = resp2.json()
    assert body2["total"] == 305
    assert all(i["infection_state"] == "S2" for i in body2["items"])


def test_labels_endpoint_filters(client):
    resp = client.get("/api/hpcv/labels?label_class=A")
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 83
    assert all(r["label_class"] == "A" for r in rows)

    resp2 = client.get("/api/hpcv/labels?disagree=true")
    rows2 = resp2.json()
    assert len(rows2) == 8
    assert all(r["disagree"] for r in rows2)
    assert all(r["arbitrate_result"] for r in rows2)  # 分歧全部仲裁闭环


def test_consent_stats_endpoint(client):
    resp = client.get("/api/hpcv/consents/stats")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["by_type"]) == {"informed", "personal", "datause", "followup"}
    # 授权齐备率 95.95%：每类授权 1200 人中约 4% 缺项
    for ctype, d in body["by_type"].items():
        assert d["granted"] + d["revoked"] == 1200
