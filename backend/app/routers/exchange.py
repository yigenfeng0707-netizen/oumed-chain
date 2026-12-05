"""浙江电信·医疗数链平台 · Solution Exchange 路由（P1-1/P1-2/P1-3）

应用上架（manifest + 自动质量门四规则）→ 质保证书（入存证链）→ 自动上架市场；
一线自建通道走同一质保门（治理而非禁止）；跨院采用/调用/评分统计
（按 NHS「按临床有用性竞争的市场」口径）。
"""

import json
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import SessionDep, require_roles
from app.models import ExchangeAdoption, ExchangeApplication
from app.services import exchange_qa, rule_evolution

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/exchange", tags=["Solution Exchange"])


class ApplyRequest(BaseModel):
    app_name: str = Field(min_length=2, max_length=120)
    provider: str = Field(min_length=2, max_length=60)
    version: str = Field(default="1.0", max_length=20)
    self_built: bool = False
    manifest: dict = Field(default_factory=dict)


class ReviewRequest(BaseModel):
    action: str = Field(pattern="^(certify|delist)$")
    note: str = Field(default="", max_length=500)


class AdoptRequest(BaseModel):
    hospital: str = Field(min_length=2, max_length=60)


class RateRequest(BaseModel):
    hospital: str = Field(min_length=2, max_length=60)
    score: int = Field(ge=1, le=5)


@router.post("/apply")
async def apply(req: ApplyRequest, db: AsyncSession = Depends(get_db),
                _session: str = SessionDep):
    """提交上架申请：自动质量门四规则 → 全过签发质保证书并自动上架市场。"""
    app_row = await exchange_qa.submit_application(
        db, app_name=req.app_name, provider=req.provider, manifest=req.manifest,
        version=req.version, self_built=req.self_built)
    return exchange_qa.application_to_dict(app_row)


@router.get("/applications")
async def list_applications(status: str | None = None,
                            db: AsyncSession = Depends(get_db),
                            _session: str = SessionDep):
    """应用申请列表（可按状态过滤：certified/rejected/pending/delisted）。"""
    stmt = select(ExchangeApplication).order_by(ExchangeApplication.created_at.desc())
    if status:
        stmt = stmt.where(ExchangeApplication.status == status)
    rows = (await db.execute(stmt.limit(50))).scalars().all()
    return [exchange_qa.application_to_dict(r) for r in rows]


@router.get("/applications/{app_id}")
async def get_application(app_id: str, db: AsyncSession = Depends(get_db),
                          _session: str = SessionDep):
    row = await db.get(ExchangeApplication, app_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"应用申请 {app_id} 不存在")
    return exchange_qa.application_to_dict(row)


@router.post("/applications/{app_id}/review")
async def review(app_id: str, req: ReviewRequest, db: AsyncSession = Depends(get_db),
                 actor: dict = Depends(require_roles("operator", "regulator"))):
    """人工治理：运营/监管角色可上架（certify）或下架（delist），意见留痕。"""
    row = await db.get(ExchangeApplication, app_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"应用申请 {app_id} 不存在")
    if req.action == "delist":
        row.status = "delisted"
        row.reviewer_note = req.note or "运营下架"
    else:  # certify
        qa = exchange_qa.run_qa(row.manifest_json,
                                await rule_evolution.active_params(db))
        if not all(r["passed"] for r in qa):
            raise HTTPException(status_code=422, detail="质量门未全部通过，不能签发质保证书")
        row.status = "certified"
        row.certificate_hash = exchange_qa.certificate_hash_for(row)
        row.reviewer_note = req.note or "人工复核签发"
    row.reviewed_at = datetime.now(UTC)
    await exchange_qa._append_chain(db, row)
    await db.commit()
    return exchange_qa.application_to_dict(row)


@router.get("/applications/{app_id}/stats")
async def app_stats(app_id: str, db: AsyncSession = Depends(get_db),
                    _session: str = SessionDep):
    """跨院采用统计（P1-3）：采用医院/调用次数/平均评分——按临床有用性竞争。"""
    row = await db.get(ExchangeApplication, app_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"应用申请 {app_id} 不存在")
    return await exchange_qa.adoption_stats(db, app_id)


@router.post("/applications/{app_id}/adopt")
async def adopt(app_id: str, req: AdoptRequest, db: AsyncSession = Depends(get_db),
                _session: str = SessionDep):
    """记录医院采用（跨院分发）。"""
    await _require_app(db, app_id)
    db.add(ExchangeAdoption(app_id=app_id, hospital=req.hospital, event="adopt"))
    await db.commit()
    return {"ok": True, "app_id": app_id, "hospital": req.hospital, "event": "adopt"}


@router.post("/applications/{app_id}/call")
async def record_call(app_id: str, req: AdoptRequest, db: AsyncSession = Depends(get_db),
                      _session: str = SessionDep):
    """记录一次调用（按临床有用性统计）。"""
    await _require_app(db, app_id)
    db.add(ExchangeAdoption(app_id=app_id, hospital=req.hospital, event="call"))
    await db.commit()
    return {"ok": True, "app_id": app_id, "event": "call"}


@router.post("/applications/{app_id}/rate")
async def rate(app_id: str, req: RateRequest, db: AsyncSession = Depends(get_db),
               _session: str = SessionDep):
    """临床有用性评分（1-5）。"""
    await _require_app(db, app_id)
    db.add(ExchangeAdoption(app_id=app_id, hospital=req.hospital,
                            event="rate", score=req.score))
    await db.commit()
    return {"ok": True, "app_id": app_id, "score": req.score}


async def _require_app(db: AsyncSession, app_id: str) -> None:
    row = await db.get(ExchangeApplication, app_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"应用申请 {app_id} 不存在")
