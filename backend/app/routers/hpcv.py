"""浙江电信·医疗数链平台 · HPCV-GV1.0 专病数据集路由

温州幽门螺杆菌队列数据集（燎原课题第二组）的平台化落点：
五源 CSV → 管线加工（主索引 R1-R4 / 有效人份五条件 / S1-S5 / E1-E5 / 双标一裁）
→ G0-G5 门禁 → 一人一档导出 → 数据产品。门禁证书入存证链。

口径声明：演示数据为模拟数据（固定种子可复现），门禁阈值已经医院 M1 标准冻结会
（2026-12-11）书面确认；医院真实样例（GV1.0-S2000V2.1，2000 例）口径见
GET /api/hpcv/real-caliber（κ=0.9085、门禁三态 34=28+3+3、字典 V1.4，经 12/15 独立核验）。
证据透明页（/api/evidence）同步披露。
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import SessionDep, get_current_user, require_roles
from app.models import (
    AccessDenialLog,
    HpcvCohortRecord,
    HpcvConsent,
    HpcvEndoscopy,
    HpcvGateRun,
    HpcvLabel,
    HpcvMergeLog,
    HpcvResident,
    HpcvScreeningVisit,
    TriageItem,
)
from app.services import triage
from app.services.hpcv import anonymize, dataset_qa, real_caliber, sources, store
from app.services.hpcv.labels import InvalidLabelTransition, validate_transition
from app.services.ontology import propagation

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/hpcv", tags=["HPCV 专病数据集"])

DATASET_VERSION = "GV1.0"
BATCH_ID = "GV1.0-DEMO"

# 懒播种实现见 store.ensure_seeded（部署环境开箱即用）
_ensure_seeded = store.ensure_seeded


async def _latest_gate(db: AsyncSession) -> dict | None:
    run = (await db.execute(
        select(HpcvGateRun).order_by(HpcvGateRun.created_at.desc()).limit(1)
    )).scalar_one_or_none()
    return dataset_qa.run_to_dict(run) if run else None


@router.get("/sources")
async def list_sources():
    """五源 schema 全景（方言/人员键/频率/文件）——「一主五源」的接入面。"""
    return {"dataset_version": DATASET_VERSION, "sources": sources.source_overview()}


@router.get("/overview")
async def overview(db: AsyncSession = Depends(get_db)):
    """队列概况：计数 / 感染状态分布 / 内镜分级 / 标注分层 / 门禁摘要。"""
    await _ensure_seeded(db)
    residents = (await db.execute(select(func.count()).select_from(HpcvResident))).scalar()
    visits = (await db.execute(select(func.count()).select_from(HpcvScreeningVisit))).scalar()
    valid_persons = (await db.execute(
        select(func.count()).select_from(HpcvScreeningVisit)
        .where(HpcvScreeningVisit.valid_person.is_(True)))).scalar()
    endoscopies = (await db.execute(select(func.count()).select_from(HpcvEndoscopy))).scalar()
    labels_total = (await db.execute(select(func.count()).select_from(HpcvLabel))).scalar()
    labels_double = (await db.execute(
        select(func.count()).select_from(HpcvLabel)
        .where(HpcvLabel.annotator_2 != ""))).scalar()
    labels_disagree = (await db.execute(
        select(func.count()).select_from(HpcvLabel)
        .where(HpcvLabel.disagree.is_(True)))).scalar()
    merges = (await db.execute(select(func.count()).select_from(HpcvMergeLog))).scalar()
    pending = (await db.execute(
        select(func.count()).select_from(HpcvResident)
        .where(HpcvResident.merge_status == "待核"))).scalar()

    s_dist: dict[str, int] = {}
    e_dist: dict[str, int] = {}
    class_dist: dict[str, int] = {}
    for row in (await db.execute(
            select(HpcvCohortRecord.infection_state, func.count())
            .group_by(HpcvCohortRecord.infection_state))).all():
        s_dist[row[0]] = row[1]
    for row in (await db.execute(
            select(HpcvEndoscopy.endo_class, func.count())
            .group_by(HpcvEndoscopy.endo_class))).all():
        e_dist[row[0] or "待人工"] = row[1]
    for row in (await db.execute(
            select(HpcvLabel.label_class, func.count())
            .group_by(HpcvLabel.label_class))).all():
        class_dist[row[0]] = row[1]

    gate = await _latest_gate(db)
    triage_rows = (await db.execute(
        select(TriageItem.status, func.count()).where(TriageItem.source == "hpcv")
        .group_by(TriageItem.status))).all()
    return {
        "dataset_version": DATASET_VERSION,
        "batch_id": BATCH_ID,
        "residents": residents,
        "visits": visits,
        "valid_persons": valid_persons,
        "valid_person_rate": round(valid_persons / visits, 4) if visits else None,
        "endoscopies": endoscopies,
        "labels": {"total": labels_total, "double_annotated": labels_double,
                   "disagree": labels_disagree, "by_class": class_dist},
        "merge": {"auto_merged": merges, "pending": pending},
        "s_distribution": s_dist,
        "e_distribution": e_dist,
        "gate": gate,
        "triage_review": {status: n for status, n in triage_rows},
        "caliber": "模拟数据（固定种子）；门禁阈值已按 M1 标准冻结会（2026-12-11）医院书面确认；"
                   "真实课题样例口径见 GET /api/hpcv/real-caliber",
    }


@router.get("/real-caliber")
async def real_caliber_snapshot():
    """真实课题样例口径（GV1.0-S2000V2.1，医院真实数据，非平台模拟）。

    κ=0.9085（G5 通过）、门禁三态 34=28+3+3、字典 V1.4（cutoff 4.0→15）——
    均出自医院 2026-12-13 书面回复件，并经 2026-12-15 副本独立复跑核验零差异。
    行级数据不出院，本端点仅承载口径陈述。
    """
    return real_caliber.real_caliber()


async def _audit_pipeline_run(db: AsyncSession, request: Request, actor: dict) -> None:
    """管线重跑成功审计（复用 AccessDenialLog 落可核查记录：actor/路径/结果码）。

    与 ``require_roles("operator","regulator")`` 同批上线；``DEMO_MODE=true`` 时
    角色守卫放行是既有全站行为，风险在验收报告如实披露。
    """
    db.add(AccessDenialLog(
        method=request.method if request else "POST",
        path=request.url.path if request else "/api/hpcv/pipeline/run",
        target_user_id=str(actor.get("public_id") or ""),
        status_code=200,
        reason="pipeline_run",
        client_ip=(request.client.host if request and request.client else ""),
        token_present=not bool(actor.get("demo_mode", False)),
    ))
    await db.commit()


@router.post("/pipeline/run")
async def run_pipeline(request: Request, batch_id: str = BATCH_ID,
                       db: AsyncSession = Depends(get_db),
                       actor: dict = Depends(require_roles("operator", "regulator"))):
    """重跑全链路：五源 CSV → 加工 → 落库 → 从库读回 → G0-G5 门禁 → 证书。

    权限收紧为 operator/regulator（防越权触发重跑）；成功重跑写审计记录。
    管线固定真实路径 ``simulate_double=False``，线上永不产生模拟 certified。
    """
    try:
        summary = await store.run_and_verify(db, batch_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    await _audit_pipeline_run(db, request, actor)
    return summary


@router.get("/gates")
async def latest_gates(db: AsyncSession = Depends(get_db)):
    """最新门禁运行结果（G0-G5 逐项 + 月度六项指标 + 证书）。"""
    gate = await _latest_gate(db)
    if gate is None:
        raise HTTPException(status_code=404, detail="尚未运行门禁（POST /api/hpcv/pipeline/run）")
    return gate


@router.get("/merge-log")
async def merge_log(limit: int = 100, db: AsyncSession = Depends(get_db)):
    """主索引合并日志（R1-R4 留痕，支持回滚审计）。"""
    await _ensure_seeded(db)
    rows = (await db.execute(
        select(HpcvMergeLog).order_by(HpcvMergeLog.id.asc()).limit(limit))).scalars().all()
    return [{
        "id": r.id, "rule": r.rule, "confidence": r.confidence,
        "from_key": r.from_key, "to_resident": r.to_resident,
        "action": r.action,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in rows]


@router.get("/cohort")
async def cohort(page: int = Query(1, ge=1), page_size: int = Query(50, le=200),
                 state: str = "", db: AsyncSession = Depends(get_db)):
    """一人一档导出视图（分页；可按感染状态过滤）。

    注意：本端点为平台内视图；对外导出走 /cohort/export（k≥10 匿名 + 最小单元格抑制）。
    """
    await _ensure_seeded(db)
    q = select(HpcvCohortRecord)
    if state:
        q = q.where(HpcvCohortRecord.infection_state == state)
    total = (await db.execute(select(func.count()).select_from(q.subquery()))).scalar()
    rows = (await db.execute(
        q.order_by(HpcvCohortRecord.id)
        .offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return {
        "total": total, "page": page, "page_size": page_size,
        "items": [{
            "resident_id": r.id, "age_group": r.age_group, "gender": r.gender,
            "district_code": r.district_code, "community_code": r.community_code,
            "cohort_batch": r.cohort_batch, "test_count": r.test_count,
            "latest_method": r.latest_method, "latest_judge": r.latest_judge,
            "severity_grade": r.severity_grade, "push_level": r.push_level,
            "retest_count": r.retest_count, "infection_state": r.infection_state,
            "state_basis": r.state_basis, "treatment_history": r.treatment_history,
            "endoscopy_flag": r.endoscopy_flag, "endoscopy_class": r.endoscopy_class,
            "pathology_flag": r.pathology_flag, "cancer_flag": r.cancer_flag,
            "push_flag": r.push_flag, "visit_status": r.visit_status,
            "auth_complete": r.auth_complete, "valid_person": r.valid_person,
            "dataset_version": r.dataset_version,
        } for r in rows],
    }


@router.get("/labels")
async def labels(label_class: str = "", label_type: str = "", disagree: bool | None = None,
                 limit: int = Query(200, le=1000), db: AsyncSession = Depends(get_db)):
    """队列标注（双标一裁载体；可按分层 A/B/C、类型、分歧过滤）。"""
    q = select(HpcvLabel)
    if label_class:
        q = q.where(HpcvLabel.label_class == label_class)
    if label_type:
        q = q.where(HpcvLabel.label_type == label_type)
    if disagree is not None:
        q = q.where(HpcvLabel.disagree == disagree)
    await _ensure_seeded(db)
    rows = (await db.execute(q.order_by(HpcvLabel.id.asc()).limit(limit))).scalars().all()
    return [{
        "label_id": r.id, "resident_id": r.resident_id, "label_type": r.label_type,
        "label_value": r.label_value, "pre_label": r.pre_label,
        "annotator_1": r.annotator_1, "annotator_2": r.annotator_2,
        "disagree": r.disagree, "arbiter": r.arbiter,
        "arbitrate_result": r.arbitrate_result, "label_version": r.label_version,
        "label_class": r.label_class,
    } for r in rows]


@router.get("/consents/stats")
async def consent_stats(db: AsyncSession = Depends(get_db)):
    """四项授权台账统计（G3 授权合规口径）。"""
    rows = (await db.execute(
        select(HpcvConsent.consent_type, HpcvConsent.granted, func.count())
        .group_by(HpcvConsent.consent_type, HpcvConsent.granted))).all()
    out: dict[str, dict[str, int]] = {}
    for ctype, granted, n in rows:
        out.setdefault(ctype, {"granted": 0, "revoked": 0})["granted" if granted else "revoked"] = n
    return {"dataset_version": DATASET_VERSION, "by_type": out}


class ArbitrateRequest(BaseModel):
    action: str = Field(default="approve", description="approve=维持/按 final_value 裁决；reject=退回重标")
    final_value: str = Field(default="", max_length=20, description="仲裁结论（如 E5 降级 E3）；空=维持预标")
    note: str = Field(default="", max_length=400)
    # 兼容旧调用保留字段，但服务端忽略请求体身份，一律取登录 token 的 public_id
    reviewer_id: str = Field(default="AR-01", max_length=50)


@router.post("/labels/{label_id}/arbitrate")
async def arbitrate_label(label_id: str, req: ArbitrateRequest,
                          db: AsyncSession = Depends(get_db),
                          actor: dict = Depends(get_current_user)):
    """仲裁（双标一裁终态）：复核 triage 队列中的对应结论并回写标注。

    严格状态机（Spec §5.4 S5）：
    - 仅当前状态 ``arbitrating`` 可迁移：approve → ``certified``、reject → ``annotated``；
      其余状态/迁移一律 409，不动 label 与 ADS；
    - 审核人取登录 token 的 ``actor["public_id"]``，不信任请求体 ``reviewer_id``；
    - approve 后经 ``store.sync_ads_from_label`` 回写 ADS 单口径（消除预标分叉）；
    - 复核动作入 triage 复核存证链 + triage.reviewed 传播事件（两链分别验证）。
    """
    if req.action not in triage.REVIEW_ACTIONS:
        raise HTTPException(status_code=422, detail="action 须为 approve/reject")
    reviewer = str(actor.get("public_id") or "anonymous")
    label = await db.get(HpcvLabel, label_id)
    if label is None:
        raise HTTPException(status_code=404, detail="标注不存在")
    # 先严格校验状态迁移：非 arbitrating（含 prelabel/certified/annotated）直接 409
    target_status = "certified" if req.action == "approve" else "annotated"
    try:
        validate_transition(label.status, target_status)
    except InvalidLabelTransition as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    key = f"hpcv_{label.label_type}:{label.id}"
    item = (await db.execute(
        select(TriageItem).where(TriageItem.conclusion_key == key).limit(1)
    )).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="该标注不在复核队列（C 类预标直通，无需仲裁）")
    if item.status != "pending":
        raise HTTPException(status_code=409, detail=f"该结论已复核（终态 {item.status}）")

    # 状态迁移已通过：写入仲裁结果与审核身份（随 triage.review 的事务提交）
    label.arbiter = reviewer
    if req.action == "approve":
        label.arbitrate_result = req.final_value or label.pre_label
        if req.final_value:
            label.label_value = req.final_value
        label.status = target_status  # arbitrating → certified（仲裁终态：训练可用）
    else:
        label.arbitrate_result = "退回重标"
        label.status = target_status  # arbitrating → annotated（待重标）
    try:
        review = await triage.review(db, item.id, req.action, req.note, reviewer)
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=f"复核失败：{e}") from e
    # 仲裁回写 ADS：一人一档视图的结论字段以认证终值为准（单口径）
    if req.action == "approve":
        await store.sync_ads_from_label(db, label)
    return {
        "label": {"label_id": label.id, "resident_id": label.resident_id,
                  "label_type": label.label_type, "label_value": label.label_value,
                  "pre_label": label.pre_label, "arbitrate_result": label.arbitrate_result,
                  "arbiter": reviewer, "status": label.status},
        "review": review,
    }


@router.post("/consents/{consent_id}/withdraw")
async def withdraw_consent(consent_id: int, note: str = "",
                           db: AsyncSession = Depends(get_db), _session: str = SessionDep):
    """授权撤回：15 日内全链路生效，按版本化语义自下一版本起移除其记录（cohort.consent_withdrawn 事件）。

    状态机边界（Spec §5.4 / T6.3）：本入口只撤回授权台账并发传播事件，
    不写 ``hpcv_labels.status``（标签仅由初始生成/仲裁路径迁移），无需状态校验。
    """
    consent = await db.get(HpcvConsent, consent_id)
    if consent is None:
        raise HTTPException(status_code=404, detail="授权记录不存在")
    if not consent.granted:
        raise HTTPException(status_code=409, detail="该授权已撤回")
    event = await propagation.execute_event(
        db, "cohort.consent_withdrawn", str(consent_id), {"note": note})
    if event is None:
        await db.rollback()
        raise HTTPException(status_code=409, detail="撤回事件未生效")
    return {
        "consent": {"id": consent.id, "resident_id": consent.resident_id,
                    "consent_type": consent.consent_type, "granted": consent.granted,
                    "withdrawn_at": consent.withdrawn_at.isoformat() if consent.withdrawn_at else None},
        "event": event,
    }


@router.get("/cohort/export")
async def cohort_export(min_k: int | None = Query(None, ge=2, le=1000), state: str = "",
                        db: AsyncSession = Depends(get_db)):
    """对外导出（k≥匿名 + 最小单元格抑制）：社区分组计数 < min_k 的组整组抑制。

    min_k 缺省取 dataset.anonymity_k 规则 active 版本（无则代码默认 10）；
    显式传参可覆盖（演示口径）。
    """
    if min_k is None:
        from app.services import rule_evolution

        rules = await rule_evolution.active_params(db)
        min_k = int(rules.get("dataset.anonymity_k", {}).get("min_k", 10))
    q = select(HpcvCohortRecord)
    if state:
        q = q.where(HpcvCohortRecord.infection_state == state)
    await _ensure_seeded(db)
    rows = (await db.execute(q.order_by(HpcvCohortRecord.id))).scalars().all()
    payload = [{
        "resident_id": r.id, "age_group": r.age_group, "gender": r.gender,
        "community_code": r.community_code, "infection_state": r.infection_state,
        "endoscopy_class": r.endoscopy_class, "valid_person": r.valid_person,
        "dataset_version": r.dataset_version,
    } for r in rows]
    return anonymize.k_anonymize(payload, min_k=min_k)
