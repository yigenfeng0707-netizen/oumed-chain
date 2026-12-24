"""医疗知识库统一路由（一期检索 / 二期慢路判证据 / 三期 Agent 化对外入口）

前端「医疗知识库」页面（/knowledge）依赖以下三个端点：
- GET  /api/kb/stats       知识库统计（片段数 / 原文篇数 / 分类）
- POST /api/kb/search      检索证据：mode=fast 三路 RRF 快路；mode=slow 决策模型判证据 + 多跳
- POST /api/kb/ask         政策参谋 Agent 问答：慢路判证据 → 回读原文 → 多跳 → 引用 + 免责声明
- GET  /api/kb/doc/{doc_id} 回读政策原文整篇（证据卡片「查看原文」）

三条医疗约束（docs/医疗知识库完整方案.md）：
1. 可溯源：每条证据带 citation / doc_id / chunk_id（前端可回读原文）；
2. 不确定必须明说：判无必要证据返回「知识库未覆盖」，绝不走 mock 编造；
3. 固定免责声明：响应统一附 KB_DISCLAIMER。
慢路疑似失败/超时由 search_evidence 内部降级快路候选，绝不阻塞。
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services import orchestrator
from app.services.kb_corpus_sync import get_last_sync_result
from app.services.knowledge_base import (
    KB_DISCLAIMER,
    KB_NOT_COVERED,
    ensure_disclaimer,
    serialize_result,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/kb", tags=["医疗知识库"])

# 问答端点外层超时：须大于 orchestrator 内部慢路 15s 超时 + 快路兜底，留足 LLM RAG 余量
KB_ASK_TIMEOUT = 25.0
# 慢路检索端点外层超时：超时/异常一律降级快路候选，绝不阻塞交互（医疗知识库慢路约束）
KB_SLOW_TIMEOUT = 20.0


class KbSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=500)
    mode: str = Field(default="fast", pattern="^(fast|slow)$")
    category: str | None = None
    top_k: int = Field(default=6, ge=1, le=20)


class KbAskRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=500)


@router.get("/stats")
async def kb_stats():
    """知识库统计（前端页头展示索引规模；知识库未初始化时优雅返回 available=false）。"""
    kb = orchestrator._kb
    if kb is None:
        return {
            "available": False,
            "status": "未初始化",
            "total_chunks": 0,
            "total_documents": 0,
            "categories": [],
            "category_count": 0,
            "corpus_sync": get_last_sync_result(),
            "disclaimer": KB_DISCLAIMER,
        }
    try:
        stats = await kb.get_stats()
    except Exception as e:  # noqa: BLE001
        logger.warning("获取医疗知识库统计失败: %s", e)
        stats = {"status": f"错误: {e}"}
    return {
        "available": bool(stats.get("total_chunks")),
        **stats,
        "corpus_sync": get_last_sync_result(),
        "disclaimer": KB_DISCLAIMER,
    }


@router.get("/doc/{doc_id}")
async def kb_read_original(doc_id: str):
    """回读政策原文整篇（检索命中后按 doc_id 回原文补读；不存在返回 404）。"""
    kb = orchestrator._kb
    if kb is None:
        raise HTTPException(status_code=503, detail="医疗知识库不可用")
    try:
        doc = await kb.read_original(doc_id)
    except Exception as e:  # noqa: BLE001
        logger.error("回读政策原文失败 (%s): %s", doc_id, e)
        raise HTTPException(status_code=503, detail="回读原文失败，请稍后重试") from e
    if doc is None:
        raise HTTPException(status_code=404, detail=f"政策文档 {doc_id} 不存在")
    return {**doc, "disclaimer": KB_DISCLAIMER}


@router.post("/search")
async def kb_search(request: KbSearchRequest):
    """检索证据段落：快路（三路 RRF）或慢路（决策模型判必要证据 + 多跳补证）。"""
    kb = orchestrator._kb
    if kb is None:
        raise HTTPException(status_code=503, detail="医疗知识库不可用")

    degraded = False
    hops = 0
    judged = 0
    try:
        if request.mode == "slow":
            try:
                ev = await asyncio.wait_for(
                    kb.search_evidence(
                        request.query, top_k=request.top_k, category=request.category,
                        llm=orchestrator._llm,
                    ),
                    timeout=KB_SLOW_TIMEOUT,
                )
                results = ev.get("results") or []
                degraded = bool(ev.get("degraded"))
                hops = int(ev.get("hops") or 0)
                judged = int(ev.get("judged") or 0)
            except Exception as e:  # noqa: BLE001
                # 慢路疑似失败/超时：降级为快路候选并标注 degraded，绝不阻塞
                logger.warning("医疗知识库慢路检索失败/超时: %s，降级快路候选", e)
                degraded = True
                results = await kb.search(
                    request.query, top_k=request.top_k, min_score=0.2,
                    category=request.category,
                )
        else:
            results = await kb.search(
                request.query, top_k=request.top_k, min_score=0.2,
                category=request.category,
            )
    except Exception as e:  # noqa: BLE001
        logger.error("医疗知识库检索失败: %s", e)
        raise HTTPException(status_code=503, detail="医疗知识库检索失败，请稍后重试") from e

    return {
        "query": request.query,
        "mode": request.mode,
        "total": len(results),
        "degraded": degraded,
        "hops": hops,
        "judged": judged,
        "not_covered": len(results) == 0,
        "disclaimer": KB_DISCLAIMER,
        "results": [serialize_result(r, max_chars=1200) for r in results],
    }


@router.post("/ask")
async def kb_ask(request: KbAskRequest):
    """政策参谋 Agent 问答（医疗知识库慢路）：带引用、回读原文与免责声明。"""
    kb = orchestrator._kb
    if kb is None:
        raise HTTPException(status_code=503, detail="医疗知识库不可用")

    try:
        result = await asyncio.wait_for(
            orchestrator._handle_policy_agent(request.query),
            timeout=KB_ASK_TIMEOUT,
        )
    except TimeoutError as e:
        logger.warning("医疗知识库问答超时（%.0fs）: %s", KB_ASK_TIMEOUT, request.query)
        raise HTTPException(status_code=504, detail="知识库问答超时，请稍后重试") from e
    except Exception as e:  # noqa: BLE001
        logger.error("医疗知识库问答失败: %s", e)
        raise HTTPException(status_code=503, detail="知识库问答失败，请稍后重试") from e

    data = dict((result or {}).get("data") or {})
    response = str((result or {}).get("response") or "").strip()

    # 幻觉红线兜底：知识库已初始化时不允许把 orchestrator 的 mock 兜底当作答案返回。
    # mock 分支特征：既无引用/证据（citations/references），也未标记 not_covered。
    if not data.get("citations") and not data.get("not_covered"):
        logger.warning("医疗知识库问答命中兜底分支（无引用），改为明说未覆盖: %s", request.query)
        response = f"{KB_NOT_COVERED}\n\n{KB_DISCLAIMER}"
        data = {
            "matched_count": 0,
            "sources": [],
            "citations": [],
            "references": [],
            "not_covered": True,
            "degraded": True,
        }
    else:
        response = ensure_disclaimer(response)
        data.setdefault("references", [])
        data.setdefault("citations", [])

    return {
        "query": request.query,
        "response": response,
        "disclaimer": KB_DISCLAIMER,
        "data": data,
        "evidence": (result or {}).get("evidence") or [],
    }
