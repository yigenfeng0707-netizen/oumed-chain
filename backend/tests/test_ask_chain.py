"""P0-4 Ask-数链测试（app/services/ontology/ask.py）：

验收标准（对标 docs/FDP对标升级改造计划.md P0-4）：
- 本体语义查询目录关键词匹配正确；
- LLM 意图选择（只在本体目录上推理，不生成 SQL）与容错解析；
- federation 后端（源 schema 映射/队列口径）与 sql 后端（交易流转等）执行正确；
- 回答附带 ontology_trace（traversed 的 CDM 对象与关系边）；
- 未命中时回退物理表级 NL2SQL，trace 标注 fallback；
- smart_query 前门集成与 /api/data/query 路由行为。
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
from app.models import (  # noqa: E402
    Base,
    DataProduct,
    DataTransaction,
    User,
)
from app.services.data_lake import engine as dl_engine  # noqa: E402
from app.services.ontology.ask import (  # noqa: E402
    ONTOLOGY_QUERIES,
    ask_chain,
    extract_query_id,
    match_ontology_query,
)


async def _fresh_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, class_=AsyncSession,
                              expire_on_commit=False)(), engine


async def _seed(session):
    session.add(User(id=1, name="张阿姨", age=62, gender="女", city="杭州",
                     insurance_type="职工医保", employee_status="退休"))
    session.add(DataProduct(id="prod-1", name="心衰队列", provider="A_三甲医院",
                            data_type="数据集", price=120000))
    session.add(DataTransaction(id="tx-1", product_id="prod-1", product_name="心衰队列",
                                buyer="研究机构", amount=120000, status="已成交"))
    await session.commit()


@pytest_asyncio.fixture
async def db():
    session, engine = await _fresh_db()
    await _seed(session)
    yield session
    await session.close()
    await engine.dispose()


class _FakeLLM:
    def __init__(self, reply: str = "", replies: list[str] | None = None):
        self.replies = list(replies) if replies is not None else [reply]
        self.calls = 0

    async def chat(self, messages, temperature=0.0):
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        return reply


# ---------------------------------------------------------------------------
# 匹配与解析
# ---------------------------------------------------------------------------

def test_keyword_match():
    q, score = match_ontology_query("三家医院的纳入标准有什么差异？")
    assert q is not None and q.key == "source_schema_mapping" and score > 0
    q2, _ = match_ontology_query("数据产品成交情况怎么样")
    assert q2 is not None and q2.key == "market_flow"
    q3, s3 = match_ontology_query("今天天气怎么样")
    assert q3 is None and s3 == 0


def test_catalog_queries_have_traces():
    """每个本体查询必须声明 traversed 对象与关系边（可解释性契约）。"""
    for q in ONTOLOGY_QUERIES:
        assert q.objects and q.relations, f"本体查询 {q.key} 缺对象/关系声明"
        assert q.explain, f"本体查询 {q.key} 缺语义路径说明"
        if q.backend == "sql":
            assert q.sql.strip().upper().startswith("SELECT")
        else:
            assert q.federation_fn is not None


def test_extract_query_id():
    assert extract_query_id('{"query_id": "market_flow"}') == "market_flow"
    assert extract_query_id('前置说明 {"query_id": "cohort_inclusion"} 后缀') == "cohort_inclusion"
    assert extract_query_id('{"query_id": "nope"}') is None
    assert extract_query_id("不是 JSON") is None
    assert extract_query_id('{"query_id": null}') is None


# ---------------------------------------------------------------------------
# 执行：federation 后端与 sql 后端
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_ask_federation_source_schema(db):
    q, _ = match_ontology_query("三家医院的字段差异")
    assert q is not None
    result = await ask_chain(db, "三家医院的纳入标准有什么差异？")
    assert result["ontology_trace"]["matched"] == "source_schema_mapping"
    assert result["ontology_trace"]["mode"] == "keyword"
    assert result["ontology_trace"]["objects"] == ["hospital", "encounter", "observation"]
    assert result["result_table"]["row_count"] == 3
    assert "映射" in result["answer_summary"] or "归一" in result["answer_summary"]


@pytest.mark.asyncio
async def test_ask_federation_cohort(db):
    result = await ask_chain(db, "心衰队列的建模人群差异")
    assert result["ontology_trace"]["matched"] == "cohort_inclusion"
    assert result["result_table"]["row_count"] == 3
    assert any("缺失" in (n or "") for n in result["quality_notes"]) or result["quality_notes"] == []


@pytest.mark.asyncio
async def test_ask_sql_market_flow(db):
    result = await ask_chain(db, "数据产品成交情况怎么样")
    assert result["ontology_trace"]["matched"] == "market_flow"
    assert result["ontology_trace"]["backend"] == "sql"
    assert result["result_table"]["row_count"] >= 1
    assert result["result_table"]["columns"][0] == "product"


@pytest.mark.asyncio
async def test_ask_llm_intent(db):
    """LLM 只做意图选择：返回目录中的 query_id 即执行对应语义查询。

    market_flow 带参数 Schema（P0-2）：第 1 次调用 = 意图选择，第 2 次 = 参数抽取
    （规则层未命中 → LLM Schema 层；本例返回 {} 即无参数，按默认口径执行）。
    """
    llm = _FakeLLM(replies=['{"query_id": "market_flow"}', "{}"])
    result = await ask_chain(db, "帮我看看最近的情况", llm=llm)
    assert llm.calls == 2
    assert result["ontology_trace"]["mode"] == "llm"
    assert result["ontology_trace"]["matched"] == "market_flow"
    assert result["ontology_trace"].get("params") == {}


@pytest.mark.asyncio
async def test_ask_llm_invalid_intent_falls_back(db):
    """LLM 返回未知 query_id → 回退目录兜底（catalog 摘要）。"""
    llm = _FakeLLM('{"query_id": "brand_new_query"}')
    result = await ask_chain(db, "帮我看看最近的情况", llm=llm)
    assert result["ontology_trace"]["mode"] in ("fallback_to_nl2sql", "fallback")


@pytest.mark.asyncio
async def test_ask_fallback_to_nl2sql(db):
    """未命中本体查询 → 回退物理表级路径，trace 标注 fallback。"""
    result = await ask_chain(db, "今天天气怎么样")
    assert result["ontology_trace"]["mode"] == "fallback_to_nl2sql"
    assert result["ontology_trace"]["matched"] is None


@pytest.mark.asyncio
async def test_smart_query_front_door(db):
    """smart_query 前门：命中本体查询时返回 trace（数据管家聊天同款链路）。"""
    result = await dl_engine.smart_query(db, "三院数据格式差异")
    assert result["ontology_trace"]["matched"] == "source_schema_mapping"
    # 兜底路径不报错
    result2 = await dl_engine.smart_query(db, "今天天气怎么样")
    assert "answer_summary" in result2


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def client(monkeypatch, db):
    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    import app.services as _services
    monkeypatch.setattr(_services.orchestrator, "_llm", None)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_router_data_query_with_trace(client):
    resp = client.post("/api/data/query", json={"question": "三家医院的字段差异"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ontology_trace"]["matched"] == "source_schema_mapping"
    assert body["result_table"]["row_count"] == 3


def test_router_data_query_fallback(client):
    resp = client.post("/api/data/query", json={"question": "今天天气怎么样"})
    assert resp.status_code == 200
    assert resp.json()["ontology_trace"]["mode"] == "fallback_to_nl2sql"
