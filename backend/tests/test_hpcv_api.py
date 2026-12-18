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
    """重跑管线（真实路径固定 simulate_double=False）：数字可复现、G5 空集如实拦截。"""
    resp = client.post("/api/hpcv/pipeline/run")
    assert resp.status_code == 200
    body = resp.json()
    assert body["counts"]["residents"] == 1200
    assert body["counts"]["visits"] == 1653
    assert body["persons_count"] == 1224
    # 真实路径无模拟双标：16 项门禁中 G5 三项「未认证」如实失败，其余 13 项通过
    assert body["gate_run"]["total_count"] == 16
    assert body["gate_run"]["passed_count"] == 13
    assert body["gate_run"]["all_passed"] is False
    assert body["gate_run"]["certificate_hash"]
    assert body["metrics"]["标注一致率（分类型最小）"] == "未认证"
    assert body["metrics"]["标注 Kappa（分类型最小）"] == "—"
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
    assert body["labels"]["disagree"] == 0  # 真实路径不做模拟双标：无模拟分歧
    assert body["s_distribution"]["S1"] == 719
    assert body["e_distribution"]["E5"] == 27
    assert body["gate"]["all_passed"] is False  # G5 空集未认证，如实不过


def test_gates_endpoint(client):
    resp = client.get("/api/hpcv/gates")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_count"] == 16 and body["passed_count"] == 13  # G5 三项未认证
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
    assert len(rows) == 77  # 真实路径无模拟双标分歧：A 类仅来自规则分层
    assert all(r["label_class"] == "A" for r in rows)

    resp2 = client.get("/api/hpcv/labels?disagree=true")
    rows2 = resp2.json()
    assert len(rows2) == 0  # 真实路径不生成模拟分歧标注


def test_consent_stats_endpoint(client):
    resp = client.get("/api/hpcv/consents/stats")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["by_type"]) == {"informed", "personal", "datause", "followup"}
    # 授权齐备率 95.95%：每类授权 1200 人中约 4% 缺项
    for ctype, d in body["by_type"].items():
        assert d["granted"] + d["revoked"] == 1200


def test_real_caliber_endpoint(client):
    """真实课题样例口径（GV1.0-S2000V2.1）：与平台模拟管线分列的静态快照。"""
    resp = client.get("/api/hpcv/real-caliber")
    assert resp.status_code == 200
    body = resp.json()
    assert body["dataset_version"] == "GV1.0-S2000V2.1"
    assert body["sample_size"] == 2000
    assert body["dictionary_version"] == "V1.4"
    # 双标 κ：真实口径 0.9085（门槛 0.85，G5 通过，5/5 仲裁闭环）
    da = body["double_annotation"]
    assert da["kappa"] == 0.9085 and da["threshold"] == 0.85 and da["passed"] is True
    assert da["disagree"] == da["arbitrated"] == 5 and da["closed"] is True
    # 门禁三态：34 = 28 + 3 + 3
    g = body["gates"]
    assert g["total"] == 34
    assert g["passed"] + g["confirmed_limitations"] + g["failed"] == g["total"]
    assert (g["passed"], g["confirmed_limitations"], g["failed"]) == (28, 3, 3)
    assert body["valid_persons"]["count"] == 1879
    assert body["serum_cutoff"]["actual"] == 15.0
    assert body["serum_cutoff"]["deprecated_dict"] == 4.0
    assert "12-13" in body["sources"][0] or "12/13" in body["sources"][0]
    # 不随平台模拟管线变化：两次请求一致（静态快照）
    assert client.get("/api/hpcv/real-caliber").json() == body


def test_overview_caliber_updated(client):
    """口径声明已更新：M1 已确认 + 指向 real-caliber 端点。"""
    resp = client.get("/api/hpcv/overview")
    assert resp.status_code == 200
    caliber = resp.json()["caliber"]
    assert "M1 标准冻结会" in caliber and "已" in caliber
    assert "real-caliber" in caliber
