"""浙江电信·医疗数链平台 · 证据透明路由（P3-2）

GET /api/evidence —— 全部对外 KPI 的口径/样本/局限/版本（公开可查）。
"""

import logging

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.services import evidence

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/evidence", tags=["证据透明"])


@router.get("")
async def get_evidence(db: AsyncSession = Depends(get_db)):
    """证据透明报告（公开：透明页本身不要求登录，数字口径全部公开）。"""
    return await evidence.evidence_report(db)
