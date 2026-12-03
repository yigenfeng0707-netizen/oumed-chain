"""T2 混合检索测试（Ask-数链目录向量召回）：

验收标准（下一步提升计划 #4）：
- 语义召回：关键词未命中的表达变体（意译）能经向量召回命中正确目录项；
- 低于阈值返回 None（不强行匹配）；
- 嵌入失败优雅降级（跳过语义层，不阻塞关键词/LLM/兜底路径）；
- ask_chain 集成：语义命中时 trace.mode == "semantic"；
- 目录索引只构建一次（模块级缓存）。
"""

import os
import sys

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models import Base  # noqa: E402
from app.services.ontology import ask as ask_module  # noqa: E402
from app.services.ontology.ask import (  # noqa: E402
    ONTOLOGY_QUERIES,
    ask_chain,
    match_ontology_query_semantic,
)


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(engine, class_=AsyncSession,
                                 expire_on_commit=False)()
    yield session
    await session.close()
    await engine.dispose()


def _marker_embed_fn(texts):
    """确定性伪嵌入：dim i = 1 当且仅当文本包含第 i 个目录项的任一关键词。"""
    out = []
    for t in texts:
        out.append([1.0 if any(kw in t for kw in q.keywords) else 0.0
                    for q in ONTOLOGY_QUERIES])
    return out


@pytest.fixture(autouse=True)
def reset_index(monkeypatch):
    """每个测试重置模块级语义索引缓存。"""
    monkeypatch.setattr(ask_module, "_SEMANTIC_INDEX", None)


def test_semantic_match_paraphrase():
    """向量召回机制：含语义标记的意译问题召回正确目录项（余弦最高且过阈值）。"""
    q, score = match_ontology_query_semantic(
        "三家医院的纳入标准差别如何", embed_fn=_marker_embed_fn)
    assert q is not None and q.key == "source_schema_mapping"
    assert score >= ask_module.SEMANTIC_THRESHOLD


def test_semantic_below_threshold_returns_none():
    """无语义标记的问题 → 全零向量 → 余弦 0 → 不强行匹配。"""
    q, score = match_ontology_query_semantic(
        "今天天气怎么样", embed_fn=_marker_embed_fn)
    assert q is None
    assert score == 0.0


def test_semantic_embed_failure_graceful():
    """嵌入失败 → (None, 0.0)，不抛异常（不阻塞后续路径）。"""

    def boom(texts):
        raise RuntimeError("ONNX 模型不可用")

    q, score = match_ontology_query_semantic("任何问题", embed_fn=boom)
    assert q is None and score == 0.0


def test_semantic_index_built_once(monkeypatch):
    """目录索引只构建一次（两次查询：首次构建+查询，二次仅查询）。"""
    calls = {"n": 0}

    def counting_embed(texts):
        calls["n"] += 1
        return _marker_embed_fn(texts)

    match_ontology_query_semantic("纳入标准差异", embed_fn=counting_embed)
    assert calls["n"] == 2, "首次调用 = 目录构建 1 次 + 问题嵌入 1 次"
    match_ontology_query_semantic("数据格式差异", embed_fn=counting_embed)
    assert calls["n"] == 3, "第二次调用命中索引缓存，仅问题嵌入 1 次"


@pytest.mark.asyncio
async def test_ask_chain_uses_semantic_stage(db, monkeypatch):
    """ask_chain 集成：关键词未命中 + 语义命中 → trace.mode == "semantic"。"""
    q = next(x for x in ONTOLOGY_QUERIES if x.key == "market_flow")
    monkeypatch.setattr(ask_module, "match_ontology_query_semantic",
                        lambda message, embed_fn=None: (q, 0.88))
    result = await ask_chain(db, "帮我看看最近的情况")
    assert result["ontology_trace"]["mode"] == "semantic"
    assert result["ontology_trace"]["matched"] == "market_flow"
    assert "self_scoped" in result["ontology_trace"]


@pytest.mark.asyncio
async def test_ask_chain_semantic_failure_falls_through(db, monkeypatch):
    """语义层失败 → 继续走 LLM/兜底，不中断。"""
    monkeypatch.setattr(
        ask_module, "match_ontology_query_semantic",
        lambda message, embed_fn=None: (_ for _ in ()).throw(RuntimeError("boom")))
    result = await ask_chain(db, "今天天气怎么样")
    assert result["ontology_trace"]["mode"] == "fallback_to_nl2sql"
