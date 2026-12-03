"""浙江电信·医疗数链平台 · 治理冲突裁定路由（P3-4 对标 FDP 数据治理）

POST /api/governance/conflicts/detect        —— 跑重复/矛盾检测（运营/监管）
GET  /api/governance/conflicts               —— 冲突台账列表（监管/运营/医院管理员）
GET  /api/governance/conflicts/stats         —— 台账统计 + 双链校验
POST /api/governance/conflicts/{id}/adjudicate —— 监管仲裁（keep_a/keep_b/dismiss）

权限：检测与仲裁是治理动作（operator 可检测、仅 regulator 可仲裁）；
台账查看对治理相关角色开放；member/doctor 无权（生产模式 403 落审计）。
"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import require_roles
from app.models import GovernanceConflict
from app.services import conflict

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/governance/conflicts", tags=["治理冲突裁定"])


class AdjudicateRequest(BaseModel):
    action: str = Field(description="keep_a / keep_b / dismiss")
    note: str = Field(default="", max_length=500, description="仲裁意见（入传播事件留痕）")


@router.post("/detect")
async def run_conflict_detection(
        db: AsyncSession = Depends(get_db),
        _actor: dict = Depends(require_roles("operator", "regulator"))):
    """跑重复/矛盾检测：确定性规则、只读扫描，新冲突入台账存证链。"""
    return await conflict.run_detection(db)


@router.get("")
async def list_conflicts(
        status: str | None = None,
        db: AsyncSession = Depends(get_db),
        _actor: dict = Depends(require_roles(
            "regulator", "operator", "hospital_admin"))):
    """冲突台账（可按 status 过滤：open / adjudicated / dismissed）。"""
    stmt = select(GovernanceConflict).order_by(
        GovernanceConflict.created_at.desc())
    if status:
        stmt = stmt.where(GovernanceConflict.status == status)
    rows = (await db.execute(stmt)).scalars().all()
    return {"total": len(rows), "items": [conflict.conflict_to_dict(c) for c in rows]}


@router.get("/stats")
async def conflict_statistics(
        db: AsyncSession = Depends(get_db),
        _actor: dict = Depends(require_roles(
            "regulator", "operator", "hospital_admin"))):
    """台账统计 + 双链校验（台账登记链 / 仲裁传播事件数）。"""
    return await conflict.conflict_stats(db)


@router.post("/{conflict_id}/adjudicate")
async def adjudicate_conflict(
        conflict_id: str,
        req: AdjudicateRequest,
        db: AsyncSession = Depends(get_db),
        actor: dict = Depends(require_roles("regulator"))):
    """监管仲裁：keep_a/keep_b 撤下落选治理产物，dismiss 仅结案。

    仲裁动作经传播事件链留痕（conflict.adjudicated），失败返回 409。
    """
    try:
        result = await conflict.adjudicate(
            db, conflict_id, req.action, req.note,
            adjudicator_id=actor.get("public_id") or "regulator")
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return result
