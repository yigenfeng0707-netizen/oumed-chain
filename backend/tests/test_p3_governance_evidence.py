"""P3 委托方治理台 + 证据透明测试：

验收标准（对标 docs/FDP对标升级改造计划.md P3-1/P3-2）：
- 委托方治理台：审批/审计/报表三类数据一屏返回（RBAC regulator/operator）；
- 证据透明：每个对外 KPI 带口径/样本/局限/来源/可复现标记；NHS 案例引用声明在场。
"""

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


async def _fresh_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, class_=AsyncSession,
                              expire_on_commit=False)(), engine


@pytest_asyncio.fixture
async def client():
    session, engine = await _fresh_db()

    async def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    import app.services as _services
    # LLM 离线（联邦基准首次调用不触发 LLM，但保持测试隔离惯例）
    yield TestClient(app)
    app.dependency_overrides.clear()
    await session.close()
    await engine.dispose()


def test_commissioner_overview_shape(client):
    resp = client.get("/api/admin/commissioner/overview")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["approvals"]) == {"pending_applications", "recently_delisted", "certified_apps"}
    assert set(body["audits"]) == {"access_denials", "propagation_events", "last_anchor"}
    assert set(body["reports"]) == {"hospital_tenants", "market_total_amount"}
    assert "一屏整合" in body["note"]


def test_evidence_report_shape(client):
    resp = client.get("/api/evidence")
    assert resp.status_code == 200
    body = resp.json()
    assert body["version"]
    assert body["updated_at"]
    assert len(body["principles"]) >= 3
    keys = {i["key"] for i in body["items"]}
    assert {"federation_benchmark", "uci_validation", "synthea_validation",
            "structure_accuracy", "governed_assets", "market_volume",
            "lighthouse", "nhs_case_citation"} <= keys
    for item in body["items"]:
        assert item["caliber"], f"{item['key']} 缺口径"
        assert "source" in item and "limitations" in item


def test_evidence_nhs_citation_honest(client):
    """案例引用必须标注「自报口径」与独立评估状态（证据强度声明）。"""
    resp = client.get("/api/evidence")
    item = next(i for i in resp.json()["items"] if i["key"] == "nhs_case_citation")
    assert "自报" in item["value"]
    assert "2029" in item["caliber"]


def test_evidence_includes_conflict_ledger(client):
    """P3-4 治理冲突裁定台账接入证据透明页（含双链校验口径）。"""
    resp = client.get("/api/evidence")
    assert resp.status_code == 200
    item = next(i for i in resp.json()["items"]
                if i["key"] == "governance_conflicts")
    assert item["reproducible"] is True
    assert "确定性规则检测" in item["caliber"]
    assert "双链" in item["caliber"]


def test_evidence_includes_agent_decision_stack(client):
    """Agent 分层决策四项证据在场：判别路由 / 参数抽取 / 置信度分流 / 规则演化。"""
    resp = client.get("/api/evidence")
    assert resp.status_code == 200
    items = {i["key"]: i for i in resp.json()["items"]}
    assert {"ask_router", "ask_params", "triage", "rule_evolution"} <= set(items)

    # 判别路由：数字来自固定 seed 重训的留出集实测，并公开门控阈值
    router = items["ask_router"]
    assert router["reproducible"] is True
    assert "Top-1" in router["value"] and "留出集" in router["sample"]
    assert "非本页实时测量" in router["caliber"]  # 延迟只给验收线，不冒充实测

    params = items["ask_params"]
    assert "参数准确率" in params["value"] and "参数化查询 3 个" in params["caliber"]

    # 置信度分流：如实声明「启发式、非临床验证、只标注不拦截」
    triage = items["triage"]
    assert "待复核" in triage["value"]
    assert "非临床验证" in triage["caliber"] and "只标注不拦截" in triage["limitations"]

    # 规则演化：金标回放口径 + 小样本局限
    rules = items["rule_evolution"]
    assert "准确率不降" in rules["caliber"] and "不作放行门" in rules["limitations"]


def test_evidence_ask_eval_sample_tracks_eval_set(client):
    """Ask-数链基线的样本数取自结果文件（不再写死旧的 62 条）。"""
    resp = client.get("/api/evidence")
    ask = next(i for i in resp.json()["items"] if i["key"] == "ask_eval")
    assert ask["sample"].startswith("168 条") and "四项评分" in ask["caliber"]
