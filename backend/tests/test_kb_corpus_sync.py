"""知识库启动幂等增量同步测试。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.kb_corpus import extract_documents  # noqa: E402
from app.services.kb_corpus_sync import sync_policy_corpus  # noqa: E402


class _FakeStore:
    def __init__(self):
        self.meta: dict[str, dict] = {}

    def list_doc_meta(self):
        return list(self.meta.values())


class _FakeKB:
    def __init__(self, initialized=True):
        self._initialized = initialized
        self._store = _FakeStore()
        self.upsert_calls: list[list[dict]] = []

    async def upsert_documents(self, docs):
        self.upsert_calls.append(list(docs))
        for d in docs:
            self._store.meta[d["id"]] = {
                "doc_id": d["id"],
                "content_hash": d["content_hash"],
                "title": d["title"],
                "category": d.get("category", ""),
                "source": d.get("source", ""),
                "publish_date": d.get("publish_date", ""),
                "effective_date": d.get("effective_date", ""),
                "expire_date": d.get("expire_date", ""),
                "version": d.get("version", ""),
            }
        return len(docs) * 2

    async def mark_expired(self, doc_id, expire_date):
        self._store.meta[doc_id]["expire_date"] = expire_date


def _seed(tmp_path: Path, items: list[dict]) -> Path:
    p = tmp_path / "policy_knowledge.json"
    import json

    p.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    return p


@pytest.mark.asyncio
async def test_sync_incremental_and_idempotent(tmp_path):
    seed = _seed(tmp_path, [
        {"id": "policy_001", "title": "政策A", "content": "正文A",
         "source": "国家医保局", "category": "医保政策",
         "publish_date": "2025-01-01", "effective_date": "2025-01-01"},
        {"id": "policy_013", "title": "政策B", "content": "正文B",
         "source": "国家卫健委", "category": "卫健政策",
         "publish_date": "2025-02-01", "effective_date": "2025-02-01"},
    ])
    kb = _FakeKB()

    first = await sync_policy_corpus(kb, seed)
    assert first["synced"] is True
    assert first["ingested_count"] == 2
    assert first["chunks"] == 4
    assert len(kb.upsert_calls) == 1

    # 第二次语料文件未变 → 全 unchanged，不再触发 upsert
    second = await sync_policy_corpus(kb, seed)
    assert second["ingested_count"] == 0
    assert second["skipped_count"] == 2
    assert len(kb.upsert_calls) == 1

    # 模拟持久卷原本只有 policy_001（旧库 12 篇场景）：仅增量补入新增篇
    seed2 = _seed(tmp_path, [
        {"id": "policy_001", "title": "政策A", "content": "正文A",
         "source": "国家医保局", "category": "医保政策",
         "publish_date": "2025-01-01", "effective_date": "2025-01-01"},
        {"id": "policy_014", "title": "政策C", "content": "正文C",
         "source": "国家数据局", "category": "数据要素",
         "publish_date": "2025-03-01", "effective_date": "2025-03-01"},
    ])
    third = await sync_policy_corpus(kb, seed2)
    assert third["new_count"] == 1
    assert kb.upsert_calls[-1][0]["id"] == "policy_014"


@pytest.mark.asyncio
async def test_sync_graceful_skip_when_unavailable(tmp_path):
    kb = _FakeKB(initialized=False)
    res = await sync_policy_corpus(kb, tmp_path / "missing.json")
    assert res["synced"] is False
    assert res["reason"] == "kb_not_initialized"

    kb_ok = _FakeKB(initialized=True)
    res2 = await sync_policy_corpus(kb_ok, tmp_path / "missing.json")
    assert res2["synced"] is False
    assert res2["reason"] == "seed_not_found"
    assert kb_ok.upsert_calls == []


def test_real_policy_corpus_extractable_and_valid():
    """仓库真实 policy_knowledge.json 可经 extract_documents 解析且字段齐全。"""
    from app.services.kb_corpus_sync import find_policy_corpus

    seed = find_policy_corpus()
    assert seed is not None
    docs = extract_documents(seed)
    assert len(docs) >= 12
    for d in docs[:12]:
        assert d["id"].startswith("policy_")
        assert d["content"] and d["title"] and d["content_hash"]


class _FakeCollection:
    def __init__(self, count=0):
        self._count = count

    def count(self):
        return self._count


class _HealStore(_FakeStore):
    def __init__(self):
        super().__init__()
        self.chunks = 0

    def chunk_count(self):
        return self.chunks


class _HealKB:
    """带 Chroma 计数的假知识库：模拟 FTS 段落数 > Chroma 向量块的失配场景。"""

    def __init__(self, store_chunks=0, chroma_chunks=0, fail=False):
        self._initialized = True
        self._store = _HealStore()
        self._store.chunks = store_chunks
        self._collection = _FakeCollection(chroma_chunks)
        self._last_upsert_error = ""
        self._last_embed_error = ""
        self.upsert_calls: list[list[dict]] = []
        self.fail = fail

    async def upsert_documents(self, docs):
        self.upsert_calls.append(list(docs))
        if self.fail:
            self._last_upsert_error = "RuntimeError: embedding boom"
            return 0
        for d in docs:
            self._store.meta[d["id"]] = {
                "doc_id": d["id"],
                "content_hash": d["content_hash"],
                "title": d["title"],
                "category": d.get("category", ""),
                "source": d.get("source", ""),
                "publish_date": d.get("publish_date", ""),
                "effective_date": d.get("effective_date", ""),
                "expire_date": d.get("expire_date", ""),
                "version": d.get("version", ""),
            }
        self._store.chunks = len(docs) * 2
        self._collection._count = len(docs) * 2
        return len(docs) * 2

    async def mark_expired(self, doc_id, expire_date):
        self._store.meta[doc_id]["expire_date"] = expire_date


def _prefill_meta(kb, seed: Path):
    for d in extract_documents(seed):
        kb._store.meta[d["id"]] = {
            "doc_id": d["id"],
            "content_hash": d["content_hash"],
            "title": d["title"],
            "category": d.get("category", ""),
            "source": d.get("source", ""),
            "publish_date": d.get("publish_date", ""),
            "effective_date": d.get("effective_date", ""),
            "expire_date": d.get("expire_date", ""),
            "version": d.get("version", ""),
        }


@pytest.mark.asyncio
async def test_sync_self_heals_chroma_when_store_ahead(tmp_path):
    """文档仓已有语料但 Chroma 向量落后 → 强制全量重写向量并恢复一致。"""
    seed = _seed(tmp_path, [
        {"id": "policy_001", "title": "政策A", "content": "正文A",
         "source": "国家医保局", "category": "医保政策",
         "publish_date": "2025-01-01", "effective_date": "2025-01-01"},
        {"id": "policy_013", "title": "政策B", "content": "正文B",
         "source": "国家卫健委", "category": "卫健政策",
         "publish_date": "2025-02-01", "effective_date": "2025-02-01"},
    ])
    kb = _HealKB(store_chunks=4, chroma_chunks=2)
    _prefill_meta(kb, seed)  # 全部 unchanged（增量计划不会写任何篇）

    res = await sync_policy_corpus(kb, seed)
    assert res["ingested_count"] == 0
    assert res["healed"] is True
    assert res["consistent"] is True
    assert res["chroma_chunks"] == 4
    assert res["error"] == ""
    assert len(kb.upsert_calls) == 1
    assert len(kb.upsert_calls[0]) == 2


@pytest.mark.asyncio
async def test_sync_reports_error_when_heal_write_fails(tmp_path):
    """强制重写仍失败时：如实返回 error 与不一致，不伪装成功。"""
    seed = _seed(tmp_path, [
        {"id": "policy_001", "title": "政策A", "content": "正文A",
         "source": "国家医保局", "category": "医保政策",
         "publish_date": "2025-01-01", "effective_date": "2025-01-01"},
        {"id": "policy_013", "title": "政策B", "content": "正文B",
         "source": "国家卫健委", "category": "卫健政策",
         "publish_date": "2025-02-01", "effective_date": "2025-02-01"},
    ])
    kb = _HealKB(store_chunks=4, chroma_chunks=2, fail=True)
    _prefill_meta(kb, seed)

    res = await sync_policy_corpus(kb, seed)
    assert res["synced"] is True
    assert res["healed"] is False
    assert res["consistent"] is False
    assert "embedding boom" in res["error"]
    assert res["store_chunks"] == 4
    assert res["chroma_chunks"] == 2
