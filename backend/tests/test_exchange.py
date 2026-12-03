"""P1-1/P1-2/P1-3 Solution Exchange 测试（app/services/exchange_qa.py + routers/exchange.py）：

验收标准（对标 docs/FDP对标升级改造计划.md）：
- 质量门四规则各有正负测试（PHI 零残留/评估分数/数据分级合规/安全扫描）；
- 全部通过 → 质保证书签发 + 自动上架「应用」类数据产品 + 存证链；
- 任一失败 → 驳回并列明原因；
- 人工治理（certify/delist）RBAC 与意见留痕；
- 跨院采用/调用/评分统计与写入点精确一致。
"""

import os
import sys

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Base,
    DataProduct,
    ExchangeAdoption,
    ExchangeApplication,
)
from app.services.exchange_qa import run_qa  # noqa: E402


async def _fresh_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, class_=AsyncSession,
                              expire_on_commit=False)(), engine


@pytest_asyncio.fixture
async def db():
    session, engine = await _fresh_db()
    yield session
    await session.close()
    await engine.dispose()


def _good_manifest(**overrides):
    manifest = {
        "capability": "心衰再入院风险分层，输出分层建议",
        "description": "基于联邦模型的临床辅助分层工具",
        "data_domains": ["encounter", "medication"],
        "privacy_tech": "联邦学习 + 差分隐私",
        "consent_basis": "患者单独同意（授权页）",
        "eval_evidence": {"metric": "auc", "value": 0.75, "threshold": 0.70},
        "security_scan": {"scanned": True, "high_severity": 0, "scanner": "内部扫描器"},
        "price": 50000,
    }
    manifest.update(overrides)
    return manifest


@pytest_asyncio.fixture
async def client(monkeypatch, db):
    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 质量门四规则（单元）
# ---------------------------------------------------------------------------

def test_qa_all_pass():
    results = run_qa(_good_manifest())
    by = {r["rule"]: r for r in results}
    assert set(by) == {"phi_zero_residual", "eval_score", "data_classification", "security_scan"}
    assert all(r["passed"] for r in results), results


def test_qa_phi_detected():
    results = run_qa(_good_manifest(
        description="患者张阿姨 13800001234 的心衰分层"))
    phi = next(r for r in results if r["rule"] == "phi_zero_residual")
    assert not phi["passed"]
    assert "PHI" in phi["detail"]

def test_qa_eval_missing_and_below_threshold():
    m = _good_manifest()
    del m["eval_evidence"]
    assert not next(r for r in run_qa(m) if r["rule"] == "eval_score")["passed"]
    m2 = _good_manifest(eval_evidence={"metric": "auc", "value": 0.55})
    r = next(r for r in run_qa(m2) if r["rule"] == "eval_score")
    assert not r["passed"] and "未达标" in r["detail"]
    # 阈值下限保护：声明过低阈值也会被抬到 0.60
    m3 = _good_manifest(eval_evidence={"metric": "auc", "value": 0.62, "threshold": 0.1})
    assert next(r for r in run_qa(m3) if r["rule"] == "eval_score")["passed"]


def test_qa_classification_unknown_and_level4():
    m = _good_manifest(data_domains=["not_an_object"])
    r = next(r for r in run_qa(m) if r["rule"] == "data_classification")
    assert not r["passed"] and "未知数据域" in r["detail"]
    # 触及 4 级域但缺隐私技术/同意依据
    m2 = _good_manifest(data_domains=["eeg_session"])
    m2.pop("privacy_tech")
    r2 = next(r for r in run_qa(m2) if r["rule"] == "data_classification")
    assert not r2["passed"] and "4 级" in r2["detail"]
    # 无 4 级域时无需隐私声明
    m3 = _good_manifest(data_domains=["hospital", "policy"])
    m3.pop("privacy_tech")
    m3.pop("consent_basis")
    assert next(r for r in run_qa(m3) if r["rule"] == "data_classification")["passed"]


def test_qa_security_scan():
    m = _good_manifest()
    m.pop("security_scan")
    assert not next(r for r in run_qa(m) if r["rule"] == "security_scan")["passed"]
    m2 = _good_manifest(security_scan={"scanned": True, "high_severity": 2})
    r = next(r for r in run_qa(m2) if r["rule"] == "security_scan")
    assert not r["passed"] and "高危" in r["detail"]


# ---------------------------------------------------------------------------
# 提交 → 证书 → 自动上架 → 存证链
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_submit_certified_auto_listing(db):
    from app.services import exchange_qa

    app_row = await exchange_qa.submit_application(
        db, app_name="心衰分层助手", provider="A_三甲医院",
        manifest=_good_manifest())
    assert app_row.status == "certified"
    assert len(app_row.certificate_hash) == 64
    assert app_row.product_id
    product = await db.get(DataProduct, app_row.product_id)
    assert product is not None and product.data_type == "应用"
    # 存证链
    assert app_row.prev_hash == "0" * 64
    assert len(app_row.event_hash) == 64


@pytest.mark.asyncio
async def test_submit_rejected_with_reasons(db):
    from app.services import exchange_qa

    bad = _good_manifest()
    bad.pop("security_scan")
    bad["eval_evidence"] = {"metric": "auc", "value": 0.4}
    app_row = await exchange_qa.submit_application(
        db, app_name="不合格应用", provider="B_县人民医院", manifest=bad)
    assert app_row.status == "rejected"
    assert app_row.certificate_hash == ""
    assert not app_row.product_id
    failed = [r["rule"] for r in app_row.qa_results_json if not r["passed"]]
    assert set(failed) == {"eval_score", "security_scan"}


@pytest.mark.asyncio
async def test_chain_continuous(db):
    from app.services import exchange_qa

    await exchange_qa.submit_application(db, app_name="应用一", provider="A_三甲医院",
                                         manifest=_good_manifest())
    bad = _good_manifest()
    bad.pop("security_scan")
    await exchange_qa.submit_application(db, app_name="应用二", provider="B_县人民医院",
                                         manifest=bad)
    rows = (await db.execute(select(ExchangeApplication))).scalars().all()
    assert len(rows) == 2
    assert rows[1].prev_hash == rows[0].event_hash


# ---------------------------------------------------------------------------
# 路由：提交/列表/治理/采用统计
# ---------------------------------------------------------------------------

def test_router_apply_certified(client):
    resp = client.post("/api/exchange/apply", json={
        "app_name": "心衰分层助手", "provider": "A_三甲医院",
        "manifest": _good_manifest()})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "certified"
    assert body["certificate_hash"]
    assert len(body["qa_results"]) == 4


def test_router_apply_rejected(client):
    bad = _good_manifest()
    bad.pop("security_scan")
    resp = client.post("/api/exchange/apply", json={
        "app_name": "不合格应用", "provider": "B_县人民医院", "manifest": bad})
    assert resp.status_code == 200
    assert resp.json()["status"] == "rejected"
    assert "安全扫描" in resp.json()["reviewer_note"] or "高危" in resp.json()["reviewer_note"]


def test_router_list_and_detail(client):
    created = client.post("/api/exchange/apply", json={
        "app_name": "心衰分层助手", "provider": "A_三甲医院",
        "manifest": _good_manifest()}).json()
    listing = client.get("/api/exchange/applications?status=certified")
    assert listing.status_code == 200
    assert any(a["id"] == created["id"] for a in listing.json())
    detail = client.get(f"/api/exchange/applications/{created['id']}")
    assert detail.status_code == 200
    assert detail.json()["app_name"] == "心衰分层助手"
    assert client.get("/api/exchange/applications/nope").status_code == 404


def test_router_review_delist(client):
    created = client.post("/api/exchange/apply", json={
        "app_name": "心衰分层助手", "provider": "A_三甲医院",
        "manifest": _good_manifest()}).json()
    resp = client.post(f"/api/exchange/applications/{created['id']}/review",
                       json={"action": "delist", "note": "隐私技术复核中"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "delisted"


def test_router_adoption_stats_consistency(client):
    """P1-3 精确一致性：stats 数字与写入点逐条一致。"""
    created = client.post("/api/exchange/apply", json={
        "app_name": "心衰分层助手", "provider": "A_三甲医院",
        "manifest": _good_manifest()}).json()
    app_id = created["id"]
    for h in ("A_三甲医院", "B_县人民医院"):
        assert client.post(f"/api/exchange/applications/{app_id}/adopt",
                           json={"hospital": h}).status_code == 200
    for _ in range(3):
        client.post(f"/api/exchange/applications/{app_id}/call",
                    json={"hospital": "A_三甲医院"})
    for score in (4, 5):
        client.post(f"/api/exchange/applications/{app_id}/rate",
                    json={"hospital": "A_三甲医院", "score": score})
    stats = client.get(f"/api/exchange/applications/{app_id}/stats").json()
    assert stats["adoption_count"] == 2
    assert stats["adopting_hospitals"] == ["A_三甲医院", "B_县人民医院"]
    assert stats["total_calls"] == 3
    assert stats["rating_count"] == 2
    assert stats["avg_rating"] == 4.5


def test_router_stats_404(client):
    assert client.get("/api/exchange/applications/nope/stats").status_code == 404


# ---------------------------------------------------------------------------
# 存量回归保护：exchange 表进入分类台账与本体映射
# ---------------------------------------------------------------------------

def test_exchange_tables_registered():
    from app import data_classification as dc
    from app.services.ontology import mapping
    tables = {t for t in Base.metadata.tables}
    assert "exchange_applications" in tables and "exchange_adoptions" in tables
    assert not mapping.missing_table_mappings(tables)
    errors = mapping.mapping_errors(tables)
    assert errors == {}
    for t in ("exchange_applications", "exchange_adoptions"):
        assert t in dc.registry()
