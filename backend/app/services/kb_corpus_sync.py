"""知识库语料启动幂等增量同步。

背景：ModelScope 持久卷 /mnt/workspace 已有旧 Chroma 索引（embeddings > 0）时，
entrypoint.sh 不会用新镜像内的 /app/chroma_seed 覆盖持久卷；knowledge.db 的 FTS
文档仓也只在 doc_count()==0 时才从 policy_knowledge.json 播种。

因此在 orchestrator 初始化知识库之后、以独立后台任务调用本模块，把仓库内
policy_knowledge.json 通过 ingest_documents（content_hash + 元数据比对）幂等补齐：
- 新增或修订的篇目按 doc_id 增量写入 Chroma + FTS；
- 未变化的篇目（unchanged）直接跳过，不重复生成向量；
- 任何失败只记录日志并返回，不阻塞 FastAPI 启动与服务可用性。
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from app.services.kb_corpus import extract_documents, ingest_documents

logger = logging.getLogger(__name__)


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

    docs = await asyncio.to_thread(extract_documents, seed)
    result = await ingest_documents(kb, docs)
    ingested = result.get("ingested", [])
    summary = {
        "synced": True,
        "path": str(seed),
        "total_in_corpus": len(docs),
        "ingested_count": len(ingested),
        "new_count": sum(1 for d in ingested if d.get("status") == "new"),
        "updated_count": sum(1 for d in ingested if d.get("status") == "updated"),
        "skipped_count": len(result.get("skipped", [])),
        "chunks": result.get("chunks", 0),
    }
    logger.info("知识库启动语料增量同步完成: %s", summary)
    return summary
