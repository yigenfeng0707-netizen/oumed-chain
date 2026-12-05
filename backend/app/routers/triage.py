"""浙江电信·医疗数链平台 · 置信度分流路由（P1 · 对标 SAGEAgent 不确定性驱动的人工在环）

GET  /api/governance/triage               —— 分流台账（默认只列待复核；status 可筛）
GET  /api/governance/triage/stats         —— 分流统计 + 复核链校验 + 生效阈值
POST /api/governance/triage/{id}/review   —— 人工复核（approve / reject）

权限：台账是患者级健康结论（4 级加密存储）——regulator / operator 全局可见；
doctor / hospital_admin 仅见本院患者的结论（账号未绑定租户则 403）；复核仅
doctor / regulator；member 无权（生产模式 403 落越权审计）。分流阈值经规则表
演化（/api/governance/rules），调高后已自动通过的低置信结论回到本队列。
"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import require_roles
from app.models import TriageItem
from app.services import triage

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/governance/triage", tags=["置信度分流"])

_VIEW_ROLES = ("regulator", "operator", "hospital_admin", "doctor")
# 仅见本院患者结论的角色（P2.3 多租户：账号未绑定租户 → 403，与租户端点同口径）
_HOSPITAL_ROLES = ("doctor", "hospital_admin")
_STATUSES = ("auto", "pending", "approved", "rejected")


class ReviewRequest(BaseModel):
    action: str = Field(description="approve（结论成立）/ reject（结论不成立）")
    note: str = Field(default="", max_length=200, description="复核意见（入存证链与传播事件）")


def _scope(stmt, actor: dict):
    """医院侧角色强制本院 scope；平台角色全局。"""
    if actor.get("role") in _HOSPITAL_ROLES:
        hid = actor.get("hospital_id")
        if hid is None:
            raise HTTPException(
                status_code=403,
                detail="账号未绑定医院租户，请联系平台分配归属医院后重新登录")
        stmt = stmt.where(TriageItem.hospital_id == hid)
    return stmt


@router.get("")
async def list_triage(status: str = "pending", source: str | None = None,
                      limit: int = 50, db: AsyncSession = Depends(get_db),
                      actor: dict = Depends(require_roles(*_VIEW_ROLES))):
    """分流台账：默认只列待复核队列；status=all 列全部（auto/approved/rejected）。"""
    if status not in _STATUSES and status != "all":
        raise HTTPException(status_code=422,
                            detail=f"status 须为 {'/'.join(_STATUSES)}/all")
    stmt = _scope(select(TriageItem), actor).order_by(
        TriageItem.created_at.desc())
    if status != "all":
        stmt = stmt.where(TriageItem.status == status)
    if source:
        stmt = stmt.where(TriageItem.source == source)
    rows = (await db.execute(stmt.limit(max(1, min(limit, 200))))).scalars().all()
    return {"total": len(rows), "status": status, "scope_hospital_id": actor.get("hospital_id"),
            "items": [triage.item_to_dict(t) for t in rows]}


@router.get("/stats")
async def triage_statistics(db: AsyncSession = Depends(get_db),
                            actor: dict = Depends(require_roles(*_VIEW_ROLES))):
    """分流统计（按调用方 scope）+ 复核存证链校验 + 当前生效阈值。"""
    rows = (await db.execute(_scope(select(TriageItem), actor))).scalars().all()
    return await triage.stats(db, rows)


@router.post("/{item_id}/review")
async def review_item(item_id: str, req: ReviewRequest,
                      db: AsyncSession = Depends(get_db),
                      actor: dict = Depends(require_roles("doctor", "regulator"))):
    """人工复核待复核结论：approve / reject；复核字段、传播事件同一事务落库。

    医院侧医师只能复核本院患者的结论；非待复核条目 409。
    """
    item = await db.get(TriageItem, item_id)
    if item is not None and actor.get("role") in _HOSPITAL_ROLES:
        hid = actor.get("hospital_id")
        if hid is None or item.hospital_id != hid:
            raise HTTPException(status_code=403, detail="只能复核本院患者的结论")
    try:
        return await triage.review(
            db, item_id, req.action, req.note,
            reviewer_id=actor.get("public_id") or "reviewer")
    except ValueError as e:
        code = str(e)
        raise HTTPException(
            status_code=404 if code == "triage_not_found" else 409, detail=code) from e
