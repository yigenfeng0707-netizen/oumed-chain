"""知识库文档仓测试（医疗知识库一期，app/services/knowledge_store.py）：

- 重建入库：docs/chunks/FTS 行数一致
- FTS 检索：中文词/同义词扩展命中；短词 LIKE 兜底
- 回读原文：chunk 定位 → 整篇 content
- 分类过滤与空查询
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.knowledge_store import KnowledgeStore, content_hash  # noqa: E402

DOCS = [
    {
        "id": "policy_001", "title": "跨省异地就医直接结算与备案政策",
        "category": "异地就医政策", "source": "国家医保局",
        "publish_date": "2026-01-15", "effective_date": "2026-03-01",
        "content": "一、备案流程\n跨省异地就医前需完成备案。\n二、结算范围\n住院与门诊费用可直接结算。",
        "summary": "跨省异地就医需先备案", "key_points": ["备案后可直接结算", "支持线上备案"],
    },
    {
        "id": "policy_002", "title": "基本医疗保险门诊慢特病保障政策",
        "category": "门诊慢病政策", "source": "温州市医保局",
        "publish_date": "2026-02-01", "effective_date": "2026-04-01",
        "content": "慢特病待遇：高血压、糖尿病等门诊用药纳入统筹。",
        "summary": "门诊慢特病保障", "key_points": ["高血压糖尿病门诊用药纳入统筹"],
    },
]


def _split(doc: dict) -> list[dict]:
    """与 KnowledgeBase._split_document 输出对齐的最小切分。"""
    out = []
    for i, kp in enumerate(doc.get("key_points", [])):
        out.append({"id": f"{doc['id']}_kp_{i}",
                    "content": f"【要点】{doc['title']}\n{kp}",
                    "metadata": {"doc_id": doc["id"], "title": doc["title"],
                                 "chunk_type": "key_point"}})
    out.append({"id": f"{doc['id']}_content_0",
                "content": f"【正文】{doc['title']}\n{doc['content']}",
                "metadata": {"doc_id": doc["id"], "title": doc["title"],
                             "chunk_type": "content"}})
    return out


@pytest.fixture
def store(tmp_path):
    s = KnowledgeStore(tmp_path / "knowledge.db")
    s.rebuild(DOCS, _split)
    yield s
    s.close()


def test_rebuild_counts(store):
    assert store.doc_count() == 2
    assert store.chunk_count() == 5  # policy_001: 2kp+1content；policy_002: 1kp+1content


def test_fts_search_chinese(store):
    rows = store.fts_search("异地就医 备案", limit=5)
    assert rows, "中文检索无命中"
    assert rows[0]["doc_id"] == "policy_001"
    assert "备案" in rows[0]["text"] or "异地" in rows[0]["text"]


def test_fts_search_synonym_expansion(store):
    """同义词扩展：问题里出现「胃痛」，规范名「上腹痛」也参与召回。"""
    store.set_synonyms({"胃痛": "上腹痛", "慢特病": "门诊慢特病"})
    rows = store.fts_search("慢特病待遇", limit=5)
    assert any(r["doc_id"] == "policy_002" for r in rows)


def test_fts_search_category_filter(store):
    rows = store.fts_search("备案", limit=5, category="门诊慢病政策")
    assert all(r["category"] == "门诊慢病政策" for r in rows)


def test_fts_search_short_query_fallback(store):
    """2 字短词走 LIKE 兜底（trigram 需 ≥3 字符）。"""
    rows = store.fts_search("备案", limit=5)
    assert rows, "短词兜底无命中"


def test_read_original(store):
    doc = store.read_original("policy_001")
    assert doc is not None
    assert doc["title"] == "跨省异地就医直接结算与备案政策"
    assert "备案流程" in doc["content"]
    assert store.read_original("nope") is None


def test_rebuild_idempotent(store):
    store.rebuild(DOCS, _split)  # 重建不报错、行数不翻倍
    assert store.doc_count() == 2
    assert store.chunk_count() == 5


def test_fts_survives_reopen(tmp_path):
    """回归：进程重启（重新构造 KnowledgeStore）不得清空 FTS 索引。

    旧实现每次启动 DROP + 重建 knowledge_fts，导致重启后 FTS 行数为 0，
    检索静默退化为 LIKE 兜底。
    """
    db = tmp_path / "knowledge.db"
    s1 = KnowledgeStore(db)
    s1.rebuild(DOCS, _split)
    assert s1.fts_count() == 5
    s1.close()

    s2 = KnowledgeStore(db)
    try:
        assert s2.fts_count() == 5
        rows = s2.fts_search("异地就医 备案", limit=5)
        assert rows and rows[0]["doc_id"] == "policy_001"
        assert all(r["chunk_id"] for r in rows)
    finally:
        s2.close()


def test_fts_backfilled_when_empty(tmp_path):
    """FTS 表为空但 chunks 非空（历史库/异常退出）→ 打开时自动回填。"""
    db = tmp_path / "knowledge.db"
    s1 = KnowledgeStore(db)
    s1.rebuild(DOCS, _split)
    with s1._con:
        s1._con.execute("DELETE FROM knowledge_fts")
    assert s1.fts_count() == 0
    s1.close()

    s2 = KnowledgeStore(db)
    try:
        assert s2.fts_count() == 5
        rows = s2.fts_search("慢特病待遇", limit=5)
        assert any(r["doc_id"] == "policy_002" for r in rows)
    finally:
        s2.close()


def test_migrates_legacy_schema_and_backfills_hash(tmp_path):
    """三期迁移：旧库无 expire_date/version/content_hash 列 → 自动补列并回填正文指纹。"""
    import sqlite3

    db = tmp_path / "legacy.db"
    con = sqlite3.connect(db)
    con.executescript(
        """
        CREATE TABLE knowledge_docs (
            doc_id TEXT PRIMARY KEY, title TEXT NOT NULL, category TEXT DEFAULT '',
            source TEXT DEFAULT '', publish_date TEXT DEFAULT '',
            effective_date TEXT DEFAULT '', content TEXT NOT NULL,
            indexed_at TEXT NOT NULL
        );
        INSERT INTO knowledge_docs VALUES
            ('old', '旧政策', '门诊慢病政策', '温州市医保局', '2025-01-01',
             '2025-02-01', '旧版正文', '2025-01-01T00:00:00');
        """
    )
    con.commit()
    con.close()

    s = KnowledgeStore(db)
    try:
        meta = s.list_doc_meta()
        assert meta[0]["doc_id"] == "old"
        assert meta[0]["expire_date"] == ""
        assert meta[0]["version"] == ""
        assert meta[0]["content_hash"] == content_hash("旧版正文")
        assert s.fts_count() == 0  # 旧库无 chunks，不报错
        n = s.upsert_documents(
            [{"id": "new", "title": "新政策", "content": "新版正文",
              "expire_date": "2026-12-31", "version": "v2"}],
            _split,
        )
        assert n == 1
        assert s.doc_count() == 2
        assert s.read_original("new")["expire_date"] == "2026-12-31"
        assert s.read_original("new")["version"] == "v2"
        assert s.fts_count() == 1
    finally:
        s.close()
