"""P3 本体落库测试：术语种子幂等 / 解析 / 同义词展开 / ask 链路无回归。

全部离线（内存库）。覆盖：
- seed_terminology 幂等（二次调用 created=0）
- resolve_term 精确/同义词/子串三级解析
- synonym_expansion 消息同义词追加规范名（空表零副作用）
- 四表经 Alembic 单轨与 create_all 一致（由 test_schema_consistency 门禁覆盖）
"""

import sys
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models import Base, Concept, ConceptSynonym  # noqa: E402
from app.services.ontology.terminology import (  # noqa: E402
    invalidate_synonym_cache,
    resolve_term,
    seed_terminology,
    synonym_expansion,
)


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    await engine.dispose()


async def test_seed_idempotent(db):
    first = await seed_terminology(db)
    assert first["created"] > 0
    second = await seed_terminology(db)
    assert second["created"] == 0
    assert second["skipped"] == first["created"]


async def test_seed_covers_loinc_and_icd(db):
    await seed_terminology(db)
    loinc = (await db.execute(
        __import__("sqlalchemy").select(Concept).where(Concept.system == "LOINC")
    )).scalars().all()
    assert {c.code for c in loinc} >= {"8480-6", "39156-5", "4548-4"}
    icd = (await db.execute(
        __import__("sqlalchemy").select(Concept).where(Concept.system == "ICD-10")
    )).scalars().all()
    assert "C16" in {c.code for c in icd}


async def test_resolve_term_three_levels(db):
    await seed_terminology(db)
    exact = await resolve_term(db, "收缩压")
    assert exact and exact[0].code == "8480-6"
    by_syn = await resolve_term(db, "胃痛")
    assert by_syn and by_syn[0].code == "SYM-EPIGASTRIC-PAIN"
    contains = await resolve_term(db, "胃恶")
    assert any(c.code == "C16" for c in contains)


async def test_synonym_expansion_appends_canonical(db):
    await seed_terminology(db)
    invalidate_synonym_cache()
    expanded = await synonym_expansion("我胃痛还有反酸", db)
    assert "上腹痛" in expanded and "反酸" in expanded
    assert expanded.startswith("我胃痛还有反酸")  # 原消息保留（追加非替换）


async def test_synonym_expansion_empty_table_noop(db):
    invalidate_synonym_cache()
    msg = "我胃痛"
    assert await synonym_expansion(msg, db) == msg


async def test_ask_chain_with_synonym_expansion(db):
    """ask 链路：同义词展开后关键词命中应命中对应本体查询（无回归保护）。"""
    await seed_terminology(db)
    invalidate_synonym_cache()
    from app.services.ontology.ask import match_ontology_query

    expanded = await synonym_expansion("上腹痛的人有多少", db)
    q, score = match_ontology_query(expanded)
    # 展开后的消息至少不应比原消息命中更差
    q0, score0 = match_ontology_query("上腹痛的人有多少")
    assert score >= score0
