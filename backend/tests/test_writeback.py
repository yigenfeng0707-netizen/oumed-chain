"""P2-1 智能体回写分级测试（治理产物 L2 闭环 + 回写分级登记）：

验收标准（对标 docs/FDP对标升级改造计划.md P2-1）：
- 全部智能体登记回写层级（无遗漏），L1/L2/L3 各有代表；
- L2 闭环：治理产物 persist=true 直入 governed_records 正式资产
  （原文不落库、入湖仓目录、存证链连续）；
- /api/ontology/writeback-levels 与 /api/governance 路由行为。
"""

import hashlib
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
from app.models import Base, GovernedRecord  # noqa: E402
from app.services.agents_writeback import AGENT_WRITEBACK_LEVELS, LEVELS  # noqa: E402
from app.services.data_lake import engine as dl_engine  # noqa: E402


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
    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()
    await session.close()
    await engine.dispose()


# ---------------------------------------------------------------------------
# 回写分级登记
# ---------------------------------------------------------------------------

def test_all_agents_registered_with_valid_levels():
    assert len(AGENT_WRITEBACK_LEVELS) >= 12, "全部智能体意图必须登记回写层级"
    for a in AGENT_WRITEBACK_LEVELS:
        assert a["level"] in LEVELS, f"{a['agent']} 层级非法"
        assert a["evidence"] and a["writeback"], f"{a['agent']} 缺证据/回写说明"


def test_three_levels_represented():
    used = {a["level"] for a in AGENT_WRITEBACK_LEVELS}
    assert used == {"L1", "L2", "L3"}, "三级标尺必须各有代表（回写三深浅完整）"


def test_l2_closure_assets_are_warehouse_tables():
    """L2 声明的落库目标必须是湖仓目录中的正式资产（L2 闭环硬校验）。"""
    l2 = [a for a in AGENT_WRITEBACK_LEVELS if a["level"] == "L2"]
    assert l2, "至少一个 L2 智能体"
    for a in l2:
        for token in a["writeback"].replace("（", " ").replace("）", " ").split():
            if token in ("governed_records", "body_records", "body_documents",
                         "body_archive_files", "eeg_records", "imaging_records",
                         "cancer_prediction_records", "data_authorizations"):
                assert token in dl_engine.WAREHOUSE_TABLES, \
                    f"{a['agent']} 的 L2 目标 {token} 不在湖仓目录"


# ---------------------------------------------------------------------------
# L2 闭环：治理产物直入正式资产
# ---------------------------------------------------------------------------

NOTE = ("患者张阿姨，62岁，女，因乏力心悸入院。入院诊断：心力衰竭（心功能III级）。"
        "血压 150/90 mmHg，心率 88 次/分。既往高血压病史10年。"
        "给予呋塞米 20mg qd 利尿，美托洛尔 25mg bid 控制心率。")


def test_govern_persist_creates_formal_asset(client):
    resp = client.post("/api/governance/govern",
                       json={"text": NOTE, "use_llm": False, "persist": True})
    assert resp.status_code == 200
    body = resp.json()
    asset = body["asset"]
    assert asset["id"] and len(asset["event_hash"]) == 64

    # 资产列表可查（湖仓目录口径）
    records = client.get("/api/governance/records").json()
    assert len(records) == 1
    r = records[0]
    assert r["id"] == asset["id"]
    assert r["engine"] == "rule"
    assert r["structured"].get("patient", {}).get("age") == 62
    # 原文不落库：只存指纹
    assert r["source_note_hash"] == hashlib.sha256(NOTE.encode()).hexdigest()
    assert NOTE not in str(r["structured"])


def test_govern_without_persist_no_asset(client):
    resp = client.post("/api/governance/govern",
                       json={"text": NOTE, "use_llm": False, "persist": False})
    assert resp.status_code == 200
    assert "asset" not in resp.json()
    assert client.get("/api/governance/records").json() == []


def test_governed_records_in_warehouse_catalog(client):
    """治理产物进入湖仓资产目录（L2「可被产品/联邦引用」的前提）。"""
    client.post("/api/governance/govern",
                json={"text": NOTE, "use_llm": False, "persist": True})
    cat = client.get("/api/data/catalog").json()
    tables = [t["table"] for t in cat["warehouse"]]
    assert "governed_records" in tables
    row = next(t for t in cat["warehouse"] if t["table"] == "governed_records")
    assert row["row_count"] == 1


def test_governed_records_chain_continuous(client):
    client.post("/api/governance/govern",
                json={"text": NOTE, "use_llm": False, "persist": True})
    client.post("/api/governance/govern",
                json={"text": "患者李先生，45岁，男，头晕入院。诊断：高血压。",
                      "use_llm": False, "persist": True})
    records = client.get("/api/governance/records").json()
    assert len(records) == 2
    assert records[0]["prev_hash"] == records[1]["event_hash"]


# ---------------------------------------------------------------------------
# 本体映射与分类台账覆盖新表
# ---------------------------------------------------------------------------

def test_governed_records_registered_everywhere():
    from app import data_classification as dc
    from app.services.ontology import mapping
    tables = {t for t in Base.metadata.tables}
    assert "governed_records" in tables
    assert not mapping.missing_table_mappings(tables)
    assert mapping.mapping_errors(tables) == {}
    assert "governed_records" in dc.registry()


def test_router_writeback_levels(client):
    resp = client.get("/api/ontology/writeback-levels")
    assert resp.status_code == 200
    body = resp.json()
    assert body["summary"] == {"L1": 5, "L2": 6, "L3": 1}
    assert any(a["agent"] == "data" and a["level"] == "L3" for a in body["agents"])
