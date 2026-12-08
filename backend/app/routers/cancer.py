"""泛癌卫士 REST 接口（Oncoformer 泛癌预测）。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud import create_cancer_prediction, get_cancer_predictions, get_user
from app.database import get_db
from app.deps import ScopeDep
from app.services import triage
from app.services.cancer import engine

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/cancer", tags=["泛癌卫士"])


class PredictRequest(BaseModel):
    mode: str = Field(default="ehr_only", description="ehr_only（默认）/ fused（需真实胸片）")


def _patient_summary(p: dict) -> dict:
    """列表视图：每个模式只留 top3 风险，避免整包传输。"""
    modes = {}
    for mode, payload in p.get("modes", {}).items():
        scores = payload.get("scores", {})
        top = {}
        for horizon, row_map in scores.items():
            rows = sorted(row_map.items(), key=lambda kv: -kv[1])[:3]
            top[horizon] = [{"cancer": c, "prob": round(v, 4)} for c, v in rows]
        modes[mode] = {
            "top": top,
            "pred_age": payload.get("pred_age"),
            "n_visits": payload.get("n_visits"),
        }
    return {"pid": p["pid"], "meta": p.get("meta", {}), "modes": modes}


@router.get("/status")
async def cancer_status():
    """泛癌卫士服务形态（真模型 / 预计算）与队列统计。"""
    return engine.status()


@router.post("/{user_id}/predict")
async def predict_for_user(
    user_id: str, req: PredictRequest | None = None, db: AsyncSession = Depends(get_db), _scope: str = ScopeDep
):
    """对平台用户做泛癌风险预测并存档。"""
    user = await get_user(db, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    from app.crud import get_user_health_profile

    profile = await get_user_health_profile(db, user_id)
    report = await engine.predict_for_user(user_id, profile)
    if req and req.mode and req.mode != "ehr_only" and report["engine"] == "oncoformer":
        # 非 ehr_only 需要 picture 级输入，用户档案预测固定走 ehr_only，
        # 这里仅透传给报告标注（防止误标 fused）
        report["requested_mode"] = req.mode
    # P1 置信度分流：结论入台账（幂等留痕），分流状态回注报告后随存档一并落库。
    # 分流是治理增强层——留痕失败只告警，不阻断结论产出。
    try:
        report["triage"] = await triage.record(db, triage.drafts_from_cancer(
            report, subject_ref=f"user_{user.id:03d}", hospital_id=user.hospital_id))
    except Exception as e:  # noqa: BLE001
        logger.warning("泛癌结论置信度分流留痕失败: %s", e)
    record = await create_cancer_prediction(
        db,
        user_id=user_id,
        engine=report["engine"],
        mode=report["mode"],
        source=report["source"],
        result=report,
    )
    return {"record_id": record.id, **report}


@router.get("/records/{user_id}")
async def prediction_history(user_id: str, limit: int = 10, db: AsyncSession = Depends(get_db), _scope: str = ScopeDep):
    """用户泛癌预测历史。"""
    records = await get_cancer_predictions(db, user_id, limit=limit)
    return [
        {
            "id": r.id,
            "recorded_at": r.recorded_at.isoformat() if r.recorded_at else None,
            "engine": r.engine,
            "mode": r.mode,
            "source": r.source,
            "result": r.result,
        }
        for r in records
    ]


@router.get("/cohort/patients")
async def cohort_patients():
    """COMPASS 示例队列列表（真模型实时环境额外标注 has_image）。"""
    from app.services.cancer import cohort as cohort_svc

    patients = [_patient_summary(p) for p in cohort_svc.list_patients()]
    return {"patients": patients, "population": cohort_svc.cohort_stats()}


@router.post("/cohort/{pid}/predict")
async def cohort_predict(pid: str, modes: str = "fused,ehr_only,img_only"):
    """队列患者多模态预测（本地真模型实时；云端返回预计算结果）。"""
    wanted = [m.strip() for m in modes.split(",") if m.strip()]
    try:
        return engine.predict_cohort_patient(pid, wanted)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


# ===========================================================================
# HPCV 专病队列视图（泛癌卫士消费 HPCV-GV1.0 · 胃癌风险分层规则评分版）
# ===========================================================================

from sqlalchemy import func, select  # noqa: E402

from app.models import HpcvCohortRecord  # noqa: E402
from app.services.cancer import hpcv_cohort  # noqa: E402
from app.services.hpcv import store as hpcv_store  # noqa: E402


@router.get("/hpcv/summary")
async def hpcv_cohort_summary(db: AsyncSession = Depends(get_db)):
    """HPCV 队列胃癌风险分层汇总（T0/T1 特征规则评分；高风险名单进医师在环）。"""
    await hpcv_store.ensure_seeded(db)
    rows = (await db.execute(select(HpcvCohortRecord).order_by(HpcvCohortRecord.id))).scalars().all()
    if not rows:
        raise HTTPException(status_code=404, detail="HPCV 队列未就绪（先跑 POST /api/hpcv/pipeline/run）")
    return hpcv_cohort.summary(hpcv_cohort.ads_frames_to_rows(rows))


@router.post("/hpcv/{resident_id}/assess")
async def hpcv_assess_resident(resident_id: str, db: AsyncSession = Depends(get_db),
                               _scope: str = ScopeDep):
    """单人胃癌风险评估（source=hpcv_gv10）；高风险结论自动进 triage 医师在环。"""
    row = await db.get(HpcvCohortRecord, resident_id)
    if row is None:
        raise HTTPException(status_code=404, detail="队列居民不存在")
    assessment = hpcv_cohort.assess_resident(hpcv_cohort.ads_frames_to_rows([row])[0])
    if assessment["level"] == "高":
        drafts = [{
            "source": "hpcv", "subject_ref": resident_id,
            "conclusion_key": f"gastric_risk:{resident_id}",
            "conclusion": f"胃癌高风险（规则评分 {assessment['score']}，T0/T1 特征）",
            "confidence": assessment["confidence"], "basis": assessment["basis"],
            "reason": assessment["confidence_reason"],
        }]
        statuses = await triage.record(db, drafts)
        assessment["triage_status"] = statuses.get(f"gastric:{resident_id}", "")
    return assessment
