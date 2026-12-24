"""知识库语料启动幂等增量同步 + 索引一致性自愈。

背景：ModelScope 持久卷 /mnt/workspace 已有旧 Chroma 索引（embeddings > 0）时，
entrypoint.sh 不会用新镜像内的 /app/chroma_seed 覆盖持久卷；knowledge.db 的 FTS
文档仓也只在 doc_count()==0 时才从 policy_knowledge.json 播种。

因此在 orchestrator 初始化知识库之后、以独立后台任务调用本模块，把仓库内
policy_knowledge.json 通过 ingest_documents（content_hash + 元数据比对）幂等补齐：
- 新增或修订的篇目按 doc_id 增量写入 Chroma + FTS；
- 未变化的篇目（unchanged）直接跳过，不重复生成向量；
- 一致性自愈：若 FTS 文档仓段落数 > Chroma 向量块数（上次写入失败/持久卷向量
  索引落后），plan_ingest 会把全部篇目判为 unchanged 而永不补写——此时强制把
  语料全量重写进 Chroma（store 写入幂等），恢复向量检索；
- 任何失败只记录日志并返回，不阻塞 FastAPI 启动与服务可用性。
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.services.kb_corpus import extract_documents, ingest_documents

logger = logging.getLogger(__name__)

_CST = timezone(timedelta(hours=8))

# 最近一次同步结果（供 /api/kb/stats 观测；仅聚合数字与截断错误摘要，无敏感内容）
_LAST_SYNC: dict = {}


def get_last_sync_result() -> dict:
    """返回最近一次启动同步结果（未执行过返回空 dict）。"""
    return dict(_LAST_SYNC)


def find_policy_corpus(json_path: str | Path | None = None) -> Path | None:
    """定位 policy_knowledge.json（显式路径优先，其次开发/容器常见路径）。"""
    if json_path is not None:
        p = Path(json_path)
        return p.resolve() if p.is_file() else None
    candidates = [
        Path("../data/policy_knowledge.json"),   # cwd=backend/
        Path("/app/data/policy_knowledge.json"),  # ModelScope 容器内
        Path("data/policy_knowledge.json"),       # cwd=仓库根目录
        Path(__file__).resolve().parents[3] / "data" / "policy_knowledge.json",
        Path(__file__).resolve().parents[4] / "data" / "policy_knowledge.json",
    ]
    for p in candidates:
        if p is not None and p.is_file():
            return p.resolve()
    return None


async def _index_counts(kb) -> tuple[int | None, int | None]:
    """读取 (FTS 文档仓段落数, Chroma 向量块数)；读取失败返回 None。"""
    store = getattr(kb, "_store", None)
    collection = getattr(kb, "_collection", None)
    store_chunks: int | None = None
    chroma_chunks: int | None = None
    try:
        if store is not None and hasattr(store, "chunk_count"):
            store_chunks = int(await asyncio.to_thread(store.chunk_count))
    except Exception as e:  # noqa: BLE001
        logger.warning("读取文档仓段落数失败: %s", e)
    try:
        if collection is not None and hasattr(collection, "count"):
            chroma_chunks = int(await asyncio.to_thread(collection.count))
    except Exception as e:  # noqa: BLE001
        logger.warning("读取 Chroma 块数失败: %s", e)
    return store_chunks, chroma_chunks


async def sync_policy_corpus(
    kb,
    json_path: str | Path | None = None,
) -> dict:
    """把 policy_knowledge.json 幂等增量同步进已初始化的知识库。"""
    if kb is None or not getattr(kb, "_initialized", False):
        return {"synced": False, "reason": "kb_not_initialized", "ingested_count": 0}

    seed = find_policy_corpus(json_path)
    if seed is None:
        logger.warning("未找到 policy_knowledge.json，跳过知识库语料增量同步")
        return {"synced": False, "reason": "seed_not_found", "ingested_count": 0}

    started = time.time()
    docs = await asyncio.to_thread(extract_documents, seed)
    try:
        result = await ingest_documents(kb, docs)
    except Exception as e:  # noqa: BLE001
        logger.exception("知识库语料增量同步失败: %s", e)
        summary = {
            "synced": False,
            "reason": "ingest_failed",
            "path": str(seed),
            "total_in_corpus": len(docs),
            "ingested_count": 0,
            "new_count": 0,
            "updated_count": 0,
            "skipped_count": 0,
            "chunks": 0,
            "error": f"{type(e).__name__}: {e}"[:300],
            "elapsed_s": round(time.time() - started, 1),
            "finished_at": datetime.now(_CST).isoformat(timespec="seconds"),
        }
        _LAST_SYNC.clear()
        _LAST_SYNC.update(summary)
        return summary

    ingested = result.get("ingested", [])
    chunks = int(result.get("chunks", 0) or 0)
    error = str(
        getattr(kb, "_last_upsert_error", "")
        or getattr(kb, "_last_embed_error", "")
        or ""
    )[:300]

    store_chunks, chroma_chunks = await _index_counts(kb)
    healed = False
    # 自愈：FTS 文档仓已有语料但 Chroma 向量缺失（例如上次向量写入失败、
    # 持久卷仍为旧索引）。此时 plan_ingest 会把所有篇目判 unchanged，必须强制重写。
    if (
        store_chunks is not None
        and chroma_chunks is not None
        and store_chunks > chroma_chunks
    ):
        logger.warning(
            "索引不一致：文档仓 %d 段 > Chroma %d 块，强制全量重写向量",
            store_chunks, chroma_chunks,
        )
        try:
            force_chunks = int(await kb.upsert_documents(docs) or 0)
            chunks += force_chunks
            healed = force_chunks > 0
            error = str(
                getattr(kb, "_last_upsert_error", "")
                or getattr(kb, "_last_embed_error", "")
                or error
            )[:300]
            store_chunks, chroma_chunks = await _index_counts(kb)
        except Exception as e:  # noqa: BLE001
            logger.exception("强制重写 Chroma 向量失败: %s", e)
            error = error or f"{type(e).__name__}: {e}"[:300]

    consistent = True
    if store_chunks is not None and chroma_chunks is not None:
        consistent = chroma_chunks >= store_chunks

    summary = {
        "synced": True,
        "path": str(seed),
        "total_in_corpus": len(docs),
        "ingested_count": len(ingested),
        "new_count": sum(1 for d in ingested if d.get("status") == "new"),
        "updated_count": sum(1 for d in ingested if d.get("status") == "updated"),
        "skipped_count": len(result.get("skipped", [])),
        "chunks": chunks,
        "store_chunks": store_chunks,
        "chroma_chunks": chroma_chunks,
        "consistent": consistent,
        "healed": healed,
        "error": error,
        "elapsed_s": round(time.time() - started, 1),
        "finished_at": datetime.now(_CST).isoformat(timespec="seconds"),
    }
    _LAST_SYNC.clear()
    _LAST_SYNC.update(summary)
    logger.info("知识库启动语料增量同步完成: %s", summary)
    return summary
