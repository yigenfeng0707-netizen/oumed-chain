"""浙江电信·医疗数链平台 · AI 病历治理路由（数据供给侧）

POST /api/governance/deidentify  —— PHI 脱敏（规则引擎，确定性）
POST /api/governance/govern      —— 脱敏 + 结构化全流水线（本地 LLM 优先，规则兜底）
                                    persist=true 时产物直入正式资产（governed_records，
                                    P2-1 回写分层 L2：采集直入正式资产）
GET  /api/governance/records     —— 治理产物资产列表（湖仓可查）
"""

import hashlib
import json
import logging
import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import SessionDep
from app.models import GovernedRecord
from app.services.governance import deidentify, govern

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/governance", tags=["AI病历治理"])


class NoteRequest(BaseModel):
    text: str = Field(min_length=5, max_length=20000, description="非结构化病历文本")
    use_llm: bool = Field(default=True, description="是否使用本地大模型结构化")
    persist: bool = Field(default=False, description="产物直入正式资产（回写 L2）")


@router.post("/deidentify")
def deidentify_endpoint(req: NoteRequest, _session: str = SessionDep):
    """PHI 脱敏：身份证/手机号/姓名/住院号等敏感实体识别与掩码。"""
    result = deidentify(req.text)
    return result.to_dict()


@router.post("/govern")
async def govern_endpoint(req: NoteRequest, db: AsyncSession = Depends(get_db),
                          _session: str = SessionDep):
    """完整治理流水线：脱敏 → 结构化（本地 qwen3:4b，失败自动规则兜底）。

    persist=true：治理产物登记为正式资产（governed_records，入湖仓目录与存证链），
    原文与 PHI 不落库（仅存脱敏结果 + 原文 sha256 指纹）——「采集直入正式资产」。
    """
    result = govern(req.text, use_llm=req.use_llm)
    if not req.persist:
        return result

    extractor = str(result.get("structured", {}).get("extractor", ""))
    record = GovernedRecord(
        id=str(uuid.uuid4()),
        source_note_hash=hashlib.sha256(req.text.encode()).hexdigest(),
        structured=json.dumps(result.get("structured", {}), ensure_ascii=False),
        entity_count=int(result.get("deid", {}).get("entity_count", 0)),
        engine="llm" if extractor.startswith("llm") else "rule",
    )
    # 存证链
    last = (await db.execute(
        select(GovernedRecord)
        .where(GovernedRecord.event_hash.isnot(None))
        .order_by(GovernedRecord.created_at.desc())
        .limit(1))).scalar_one_or_none()
    record.prev_hash = last.event_hash if last else "0" * 64
    digest = json.dumps({
        "id": record.id, "source_note_hash": record.source_note_hash,
        "entity_count": record.entity_count, "engine": record.engine,
    }, ensure_ascii=False, sort_keys=True)
    record.event_hash = hashlib.sha256(
        (record.prev_hash + hashlib.sha256(digest.encode()).hexdigest()).encode()
    ).hexdigest()
    db.add(record)
    await db.commit()
    return {
        **result,
        "asset": {
            "id": record.id, "status": record.status,
            "source_note_hash": record.source_note_hash,
            "event_hash": record.event_hash,
            "note": "治理产物已登记为湖仓正式资产（可被数据产品/联邦引用）",
        },
    }


@router.get("/records")
async def list_records(limit: int = 20, db: AsyncSession = Depends(get_db),
                       _session: str = SessionDep):
    """治理产物资产列表（湖仓目录口径，含存证哈希）。"""
    rows = (await db.execute(
        select(GovernedRecord)
        .order_by(GovernedRecord.created_at.desc())
        .limit(max(1, min(limit, 100))))).scalars().all()
    return [{
        "id": r.id, "source_note_hash": r.source_note_hash,
        "entity_count": r.entity_count, "engine": r.engine, "status": r.status,
        "structured": r.structured_json,
        "prev_hash": r.prev_hash, "event_hash": r.event_hash,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in rows]
