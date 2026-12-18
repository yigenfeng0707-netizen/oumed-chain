"""基于真实 DB 的 CDM 对象图谱查询（只读）。

提供：
- object_counts：对象目录行数统计（目录页）；
- patient_graph：一名患者的跨域关联视图（就诊/用药/脑电/影像/泛癌/档案/授权/参保）——
  「急诊医生能看到患者在另一机构的完整图景」的 API 形态；
- neighbors：任意对象的邻接查询（按关系边解析，WP2 注册表分派）；
- resident_graph：HPCV 队列居民的专病链图（授权校验/随访过滤/字段最小化）。

实现约束：邻接表 + SQLAlchemy 查询，零新增依赖、零图数据库。
语义约定（Spec §5.1）：
- 已注册 resolver 空结果：supported=True + notes；
- 未注册对象兜底：supported=False + reason="邻接解析尚未实现"；
- 节点按 id 去重、边按 (source,target,relation) 去重，仅保留端点存在于
  本次图（查询根节点 + 返回节点）中的边；每类节点上限 MAX_NODES_PER_TYPE。
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AccessDenialLog,
    BodyArchiveFile,
    BodyDocument,
    BodyRecord,
    CancerPredictionRecord,
    ChainAnchor,
    ChatConversation,
    ChatMessage,
    Concept,
    DataAuthorization,
    DataProduct,
    DataTransaction,
    DistributedJob,
    DistributedUpdate,
    EEGRecord,
    ExchangeApplication,
    FederatedNode,
    FederationJob,
    GovernedRecord,
    Hospital,
    HpcvConsent,
    HpcvCohortRecord,
    HpcvEndoscopy,
    HpcvFollowUp,
    HpcvGateRun,
    HpcvLabel,
    HpcvMergeLog,
    HpcvResident,
    HpcvScreeningVisit,
    HpcvTreatment,
    ImagingRecord,
    InsuranceRecord,
    MedicalRecord,
    MedicationRecord,
    PaymentOrder,
    PolicyDocument,
    PropagationEvent,
    TenantUsageDaily,
    User,
)
from app.services.ontology.schema import CDM_OBJECTS, OBSERVATION_LOINC

logger = logging.getLogger(__name__)

# 每类节点单患者最大展开数（防止图谱爆炸；演示与 API 均安全）
MAX_NODES_PER_TYPE = 50

# owner_model / owner_relation：有 user_id 归属的对象回指患者
_OWNER_MODELS: dict[str, type] = {
    "medication": MedicationRecord,
    "eeg_session": EEGRecord,
    "imaging_study": ImagingRecord,
    "cancer_assessment": CancerPredictionRecord,
    "archive_document": BodyDocument,
    "archive_record": BodyRecord,
    "archive_attachment": BodyArchiveFile,
    "coverage": InsuranceRecord,
    "authorization": DataAuthorization,
}

_OWNER_RELATION: dict[str, str] = {
    "medication": "patient_medication",
    "eeg_session": "patient_eeg",
    "imaging_study": "patient_imaging",
    "cancer_assessment": "patient_cancer",
    "archive_document": "patient_archive_document",
    "archive_record": "patient_archive_record",
    "archive_attachment": "patient_archive_attachment",
    "coverage": "patient_coverage",
    "authorization": "patient_authorization",
}


def _node(object_key: str, obj_id: Any, label: str, summary: str = "",
          date: datetime | str | None = None) -> dict:
    return {
        "id": f"{object_key}:{obj_id}",
        "object": object_key,
        "object_label": CDM_OBJECTS[object_key].label if object_key in CDM_OBJECTS else object_key,
        "ref": str(obj_id),
        "label": label,
        "summary": (summary or "")[:160],
        "date": date.isoformat() if isinstance(date, datetime) else (date or ""),
    }


def _edge(source_id: str, target_id: str, relation_key: str) -> dict:
    return {"source": source_id, "target": target_id, "relation": relation_key}


class _Collect:
    """邻接结果收集器（构造节点与有向边，最终由图组装器去重/剪裁）。"""

    def __init__(self, object_key: str, ref: str):
        self.object_key = object_key
        self.ref = str(ref)
        self.self_id = f"{object_key}:{self.ref}"
        self.nodes: list[dict] = []
        self.edges: list[dict] = []
        self.notes: list[str] = []

    def node(self, obj_key: str, obj_id: Any, label: str, summary: str = "",
             date: datetime | str | None = None) -> dict:
        n = _node(obj_key, obj_id, label, summary, date)
        self.nodes.append(n)
        return n

    def out(self, obj_key: str, obj_id: Any, relation: str, label: str,
            summary: str = "", date: datetime | str | None = None) -> dict:
        """查询根对象 → 邻居（出边）。"""
        n = self.node(obj_key, obj_id, label, summary, date)
        self.edges.append(_edge(self.self_id, n["id"], relation))
        return n

    def inc(self, obj_key: str, obj_id: Any, relation: str, label: str,
            summary: str = "", date: datetime | str | None = None) -> dict:
        """邻居 → 查询根对象（入边）。"""
        n = self.node(obj_key, obj_id, label, summary, date)
        self.edges.append(_edge(n["id"], self.self_id, relation))
        return n

    def edge(self, source_id: str, target_id: str, relation: str) -> None:
        self.edges.append(_edge(source_id, target_id, relation))

    def as_raw(self, extra: dict | None = None) -> dict:
        return {"nodes": self.nodes, "edges": self.edges,
                "notes": self.notes, "extra": extra}


def _finalize(object_key: str, ref: str, nodes: list[dict], edges: list[dict],
              notes: list[str] | None = None, extra: dict | None = None,
              supported: bool = True, reason: str = "") -> dict:
    """统一组装：节点/边去重 + 每类节点上限 + 悬空边过滤 + 计数。"""
    self_id = f"{object_key}:{ref}"
    kept_nodes: list[dict] = []
    seen_ids: set[str] = set()
    type_counts: dict[str, int] = {}
    for n in nodes:
        nid = n["id"]
        if nid in seen_ids:
            continue
        obj_key = n.get("object", "")
        if type_counts.get(obj_key, 0) >= MAX_NODES_PER_TYPE:
            continue
        seen_ids.add(nid)
        type_counts[obj_key] = type_counts.get(obj_key, 0) + 1
        kept_nodes.append(n)

    allowed_ids = set(seen_ids)
    kept_edges: list[dict] = []
    seen_edges: set[tuple[str, str, str]] = set()
    for e in edges:
        key = (e["source"], e["target"], e["relation"])
        if key in seen_edges:
            continue
        if e["source"] not in allowed_ids or e["target"] not in allowed_ids:
            continue
        seen_edges.add(key)
        kept_edges.append(e)

    counts: dict[str, int] = {}
    for n in kept_nodes:
        counts[n["object"]] = counts.get(n["object"], 0) + 1

    note_list = list(notes or [])
    if supported and not kept_nodes and not note_list:
        note_list.append("对象实例不存在或无关联实例")
    result = {
        "nodes": kept_nodes,
        "edges": kept_edges,
        "counts": counts,
        "relations_used": sorted({e["relation"] for e in kept_edges}),
        "supported": supported,
        "reason": reason,
        "notes": note_list,
    }
    if extra:
        result.update(extra)
    return result


def _wrap(nodes: list[dict], edges: list[dict]) -> dict:
    """兼容旧调用：按通用结构组装（无根节点信息时允许边端点均在节点集）。"""
    allowed_ids = {n["id"] for n in nodes}
    kept_edges = [e for e in edges
                  if e["source"] in allowed_ids and e["target"] in allowed_ids]
    counts: dict[str, int] = {}
    for n in nodes:
        counts[n["object"]] = counts.get(n["object"], 0) + 1
    return {
        "nodes": nodes,
        "edges": kept_edges,
        "counts": counts,
        "relations_used": sorted({e["relation"] for e in kept_edges}),
        "supported": True,
        "reason": "",
        "notes": [],
    }


_COUNT_TABLES: dict[str, type] = {
    "users": User, "hospitals": Hospital, "medical_records": MedicalRecord,
    "medication_records": MedicationRecord, "eeg_records": EEGRecord,
    "imaging_records": ImagingRecord, "cancer_prediction_records": CancerPredictionRecord,
    "body_documents": BodyDocument, "body_records": BodyRecord,
    "body_archive_files": BodyArchiveFile, "insurance_records": InsuranceRecord,
    "data_authorizations": DataAuthorization, "policy_documents": PolicyDocument,
    "data_products": DataProduct, "data_transactions": DataTransaction,
    "payment_orders": PaymentOrder, "federation_jobs": FederationJob,
    "distributed_federation_jobs": DistributedJob,
    "federated_nodes": FederatedNode, "chat_conversations": ChatConversation,
    "chat_messages": ChatMessage, "chain_anchors": ChainAnchor,
    "access_denial_logs": AccessDenialLog, "tenant_usage_daily": TenantUsageDaily,
    "distributed_job_updates": DistributedUpdate,
    "governed_records": GovernedRecord,
    "exchange_applications": ExchangeApplication,
    "propagation_events": PropagationEvent,
    # HPCV-GV1.0 专病队列
    "hpcv_residents": HpcvResident,
    "hpcv_screening_visits": HpcvScreeningVisit,
    "hpcv_endoscopies": HpcvEndoscopy,
    "hpcv_treatments": HpcvTreatment,
    "hpcv_follow_ups": HpcvFollowUp,
    "hpcv_labels": HpcvLabel,
    "hpcv_consents": HpcvConsent,
    "hpcv_merge_log": HpcvMergeLog,
    "hpcv_gate_runs": HpcvGateRun,
    "ads_hpcv_gv10": HpcvCohortRecord,
}


async def object_counts(db: AsyncSession) -> list[dict]:
    """对象目录：每个 CDM 对象的权威源行数（多源求和）。"""
    table_to_object: dict[str, str] = {}
    for key, obj in CDM_OBJECTS.items():
        for t in obj.primary_tables:
            table_to_object[t] = key

    counts: dict[str, int] = {}
    for table, obj_key in table_to_object.items():
        model = _COUNT_TABLES.get(table)
        if model is None:
            continue
        try:
            total = (await db.execute(select(func.count()).select_from(model))).scalar()
        except Exception:  # noqa: BLE001
            logger.exception("对象计数失败 %s", table)
            total = 0
        counts[obj_key] = counts.get(obj_key, 0) + int(total or 0)

    return [{"key": k, "label": CDM_OBJECTS[k].label, "kind": CDM_OBJECTS[k].kind,
             "description": CDM_OBJECTS[k].description,
             "primary_tables": list(CDM_OBJECTS[k].primary_tables),
             "count": counts.get(k, 0)}
            for k in CDM_OBJECTS]


def _parse_patient_ref(user_id: str) -> int | None:
    """患者引用解析：支持数字 id（"1"）与演示格式（"user_001"）；其余返回 None。"""
    t = str(user_id).strip()
    if t.isdigit():
        return int(t)
    if t.startswith("user_") and t[5:].isdigit():
        return int(t[5:])
    return None


def _patient_summary(user: User) -> str:
    return f"{user.city or ''} {user.insurance_type or ''}".strip()


async def patient_graph(db: AsyncSession, user_id: str) -> dict:
    """一名患者的跨域关联视图：节点（各域对象实例）+ 边（关系）。"""
    uid = _parse_patient_ref(user_id)
    user = await db.get(User, uid) if uid is not None else None
    if user is None:
        return {}

    nodes: list[dict] = []
    edges: list[dict] = []
    pid = f"patient:{user.id}"
    nodes.append(_node("patient", user.id, user.name or f"患者{user.id}",
                       _patient_summary(user)))

    encounters = (await db.execute(
        select(MedicalRecord).where(MedicalRecord.user_id == user.id)
        .order_by(MedicalRecord.date.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in encounters:
        n = _node("encounter", r.id, f"{r.date:%Y-%m-%d} {r.hospital} {r.department}",
                  f"{r.visit_type} · {r.diagnosis} · 总费用 ¥{r.total_cost:.0f}", r.date)
        nodes.append(n)
        edges.append(_edge(pid, n["id"], "patient_encounter"))
        if r.diagnosis:
            cn = _node("condition", f"e{r.id}", r.diagnosis, f"来源：就诊 #{r.id} 诊断")
            nodes.append(cn)
            edges.append(_edge(n["id"], cn["id"], "encounter_condition"))

    meds = (await db.execute(
        select(MedicationRecord).where(MedicationRecord.user_id == user.id)
        .order_by(MedicationRecord.date.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in meds:
        n = _node("medication", r.id, f"{r.medication_name} ×{r.quantity}",
                  f"{r.category} · 慢病用药" if r.is_chronic else r.category, r.date)
        nodes.append(n)
        edges.append(_edge(pid, n["id"], "patient_medication"))

    covers = (await db.execute(
        select(InsuranceRecord).where(InsuranceRecord.user_id == user.id)
        .order_by(InsuranceRecord.year.desc(), InsuranceRecord.month.desc())
        .limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in covers:
        n = _node("coverage", r.id, f"{r.year}-{r.month:02d} 缴费",
                  f"基数 ¥{r.base_amount:.0f} · 个人 ¥{r.personal_amount:.0f}")
        nodes.append(n)
        edges.append(_edge(pid, n["id"], "patient_coverage"))

    auths = (await db.execute(
        select(DataAuthorization).where(DataAuthorization.user_id == user.id)
        .order_by(DataAuthorization.authorized_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in auths:
        n = _node("authorization", r.id, f"{r.data_type} → {r.authorized_agent}",
                  "生效中" if r.is_active else "已失效", r.authorized_at)
        nodes.append(n)
        edges.append(_edge(pid, n["id"], "patient_authorization"))

    eegs = (await db.execute(
        select(EEGRecord).where(EEGRecord.user_id == user.id)
        .order_by(EEGRecord.recorded_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in eegs:
        n = _node("eeg_session", r.id, f"脑电 {r.mental_state_label}",
                  f"{r.duration_seconds}s · 预警 {r.alert_count} 条", r.recorded_at)
        nodes.append(n)
        edges.append(_edge(pid, n["id"], "patient_eeg"))

    imagings = (await db.execute(
        select(ImagingRecord).where(ImagingRecord.user_id == user.id)
        .order_by(ImagingRecord.recorded_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in imagings:
        n = _node("imaging_study", r.id, f"{r.study_type} {r.risk_level}",
                  f"检查 {r.study_id}", r.recorded_at)
        nodes.append(n)
        edges.append(_edge(pid, n["id"], "patient_imaging"))

    cancers = (await db.execute(
        select(CancerPredictionRecord).where(CancerPredictionRecord.user_id == user.id)
        .order_by(CancerPredictionRecord.recorded_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in cancers:
        n = _node("cancer_assessment", r.id, f"泛癌评估 {r.mode}",
                  f"引擎 {r.engine} · 源 {r.source}", r.recorded_at)
        nodes.append(n)
        edges.append(_edge(pid, n["id"], "patient_cancer"))

    docs = (await db.execute(
        select(BodyDocument).where(BodyDocument.user_id == user.id)
        .order_by(BodyDocument.uploaded_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    doc_ids = set()
    for r in docs:
        n = _node("archive_document", r.id, r.filename, r.doc_kind, r.uploaded_at)
        nodes.append(n)
        edges.append(_edge(pid, n["id"], "patient_archive_document"))
        doc_ids.add(r.id)

    records = (await db.execute(
        select(BodyRecord).where(BodyRecord.user_id == user.id)
        .order_by(BodyRecord.created_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in records:
        n = _node("archive_record", r.id, f"[{r.organ}] {r.description[:40]}",
                  r.source_label + (f" · {r.event_date}" if r.event_date else ""),
                  r.created_at)
        nodes.append(n)
        edges.append(_edge(pid, n["id"], "patient_archive_record"))
        if r.document_id and r.document_id in doc_ids:
            edges.append(_edge(f"archive_document:{r.document_id}", n["id"], "document_record"))
        cn = _node("condition", f"b{r.id}", r.description[:60],
                   f"来源：档案自述（{r.organ}）")
        nodes.append(cn)
        edges.append(_edge(n["id"], cn["id"], "archive_record_condition"))

    files = (await db.execute(
        select(BodyArchiveFile).where(BodyArchiveFile.user_id == user.id)
        .order_by(BodyArchiveFile.uploaded_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in files:
        n = _node("archive_attachment", r.id, r.filename,
                  f"{r.mime_type} · {r.size_bytes}B", r.uploaded_at)
        nodes.append(n)
        edges.append(_edge(pid, n["id"], "patient_archive_attachment"))

    # 患者图谱根节点 patient:user.id 在 nodes 中；按通用组装器去重/过滤悬空边
    return _finalize("patient", str(user.id), nodes, edges) | {
        "patient": {"id": pid, "name": user.name, "patient_id": user.id},
    }


# ---------------------------------------------------------------------------
# WP2 邻接解析：各对象 resolver（所有 31 个 CDM 对象均有注册）
# ---------------------------------------------------------------------------

def _job_label(job: FederationJob | DistributedJob) -> str:
    return f"联邦任务 {job.task}"


def _job_summary(job: FederationJob | DistributedJob) -> str:
    return f"轮次 {job.rounds} · 状态 {job.status}"


async def _load_job(db: AsyncSession, job_id: str):
    job = await db.get(FederationJob, job_id)
    if job is not None:
        return job, "federation"
    job = await db.get(DistributedJob, job_id)
    if job is not None:
        return job, "distributed"
    return None, None


async def _nb_patient(db: AsyncSession, ref: str) -> dict:
    g = await patient_graph(db, ref)
    if not g:
        return {"nodes": [], "edges": [], "notes": []}
    return {"nodes": g["nodes"], "edges": g["edges"], "notes": [],
            "extra": {"patient": g.get("patient")}}


async def _nb_hospital(db: AsyncSession, ref: str) -> dict:
    c = _Collect("hospital", ref)
    row = await db.get(Hospital, int(ref)) if ref.isdigit() else None
    if row is None:
        row = (await db.execute(
            select(Hospital).where(Hospital.code == ref))).scalars().first()
    if row is None:
        return c.as_raw()

    # hospital_encounter：按机构名称软关联（medical_records.hospital 文本）
    encounters = (await db.execute(
        select(MedicalRecord).where(MedicalRecord.hospital == row.name)
        .order_by(MedicalRecord.date.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in encounters:
        c.out("encounter", r.id, "hospital_encounter",
              f"{r.date:%Y-%m-%d} {r.hospital} {r.department}",
              f"{r.visit_type} · {r.diagnosis} · 总费用 ¥{r.total_cost:.0f}", r.date)

    # hospital_node：部署节点（hospital_id 归属）
    f_nodes = (await db.execute(
        select(FederatedNode).where(FederatedNode.hospital_id == row.id)
        .limit(MAX_NODES_PER_TYPE))).scalars().all()
    for n in f_nodes:
        c.out("federated_node", n.id, "hospital_node", n.name,
              f"节点状态：{n.status}", n.last_seen_at or n.created_at)

    # hospital_job：租户发起的分布式联邦任务
    jobs = (await db.execute(
        select(DistributedJob).where(DistributedJob.hospital_id == row.id)
        .order_by(DistributedJob.created_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for j in jobs:
        c.out("federation_job", j.id, "hospital_job", _job_label(j),
              _job_summary(j), j.created_at)
    return c.as_raw()


async def _nb_encounter(db: AsyncSession, ref: str) -> dict:
    c = _Collect("encounter", ref)
    if not ref.isdigit():
        return c.as_raw()
    r = await db.get(MedicalRecord, int(ref))
    if r is None:
        return c.as_raw()
    u = await db.get(User, r.user_id)
    if u is not None:
        c.inc("patient", u.id, "patient_encounter", u.name or f"患者{u.id}",
              _patient_summary(u))
    if r.diagnosis:
        c.out("condition", f"e{r.id}", "encounter_condition", r.diagnosis,
              f"来源：就诊 #{r.id} 诊断")
    return c.as_raw()


async def _nb_condition(db: AsyncSession, ref: str) -> dict:
    """诊断/健康问题：回指对应就诊/档案条目与患者；本轮无术语边。"""
    c = _Collect("condition", ref)
    c.notes.append("诊断描述为自由文本，未建立术语编码绑定（无 condition_term 边）")
    if ref.startswith("e") and ref[1:].isdigit():
        r = await db.get(MedicalRecord, int(ref[1:]))
        if r is None:
            return c.as_raw()
        enc = c.inc("encounter", r.id, "encounter_condition",
                    f"{r.date:%Y-%m-%d} {r.hospital} {r.department}",
                    f"{r.visit_type} · {r.diagnosis}", r.date)
        u = await db.get(User, r.user_id)
        if u is not None:
            pn = c.node("patient", u.id, u.name or f"患者{u.id}", _patient_summary(u))
            c.edge(pn["id"], enc["id"], "patient_encounter")
    elif ref.startswith("b") and ref[1:].isdigit():
        r = await db.get(BodyRecord, int(ref[1:]))
        if r is None:
            return c.as_raw()
        rec = c.inc("archive_record", r.id, "archive_record_condition",
                    f"[{r.organ}] {r.description[:40]}",
                    r.source_label + (f" · {r.event_date}" if r.event_date else ""),
                    r.created_at)
        u = await db.get(User, r.user_id)
        if u is not None:
            pn = c.node("patient", u.id, u.name or f"患者{u.id}", _patient_summary(u))
            c.edge(pn["id"], rec["id"], "patient_archive_record")
    return c.as_raw()


async def _nb_medication(db: AsyncSession, ref: str) -> dict:
    c = _Collect("medication", ref)
    c.notes.append("药品未建立统一术语编码绑定（无 medication_term 边）")
    if not ref.isdigit():
        return c.as_raw()
    r = await db.get(MedicationRecord, int(ref))
    if r is None:
        return c.as_raw()
    u = await db.get(User, r.user_id)
    if u is not None:
        c.inc("patient", u.id, "patient_medication", u.name or f"患者{u.id}",
              _patient_summary(u))
    return c.as_raw()


# ---- 观测 → 术语（OBSERVATION_LOINC 6 项白名单） ----

_OBS_ALIASES: dict[str, str] = {k.casefold(): k for k in OBSERVATION_LOINC}
_OBS_ALIASES.update({
    "sbp": "systolic_bp", "bp": "systolic_bp", "收缩压": "systolic_bp",
    "血压": "systolic_bp", "高压": "systolic_bp",
    "bmi": "bmi", "体重指数": "bmi", "体质指数": "bmi",
    "hba1c": "hba1c", "hb_a1c": "hba1c", "糖化血红蛋白": "hba1c", "糖化": "hba1c",
    "creatinine": "creatinine", "cr": "creatinine", "肌酐": "creatinine",
    "血肌酐": "creatinine",
    "sodium": "sodium", "na": "sodium", "钠": "sodium", "血钠": "sodium",
    "hemoglobin": "hemoglobin", "hb": "hemoglobin", "血红蛋白": "hemoglobin",
    "血色素": "hemoglobin",
})


def _normalize_observation_name(raw: str) -> str:
    return str(raw or "").strip().casefold().replace("-", "_").replace(" ", "_")


async def _term_node_for_loinc(db: AsyncSession, c: _Collect, feature: str,
                               direction: str) -> dict:
    """返回 feature 对应的 terminology 节点（优先库内 Concept，缺失回退内置种子）。"""
    from app.services.ontology.terminology import _LOINC_SEED

    code = OBSERVATION_LOINC[feature]
    concept = (await db.execute(
        select(Concept).where(Concept.system == "LOINC", Concept.code == code)
        .limit(1))).scalars().first()
    if concept is not None:
        if direction == "out":
            return c.out("terminology", concept.id, "observation_term",
                         concept.display, f"{concept.system}:{concept.code}")
        return c.inc("terminology", concept.id, "observation_term",
                     concept.display, f"{concept.system}:{concept.code}")
    display = _LOINC_SEED.get(feature, (code, feature, []))[1]
    c.notes.append("术语库未种子化，概念回退为内置 LOINC 种子")
    if direction == "out":
        return c.out("terminology", f"LOINC:{code}", "observation_term",
                     display, f"LOINC:{code} · 内置种子")
    return c.inc("terminology", f"LOINC:{code}", "observation_term",
                 display, f"LOINC:{code} · 内置种子")


async def _nb_observation(db: AsyncSession, ref: str) -> dict:
    """外部观测：回指对应就诊/患者 + observation_term（仅 6 项 LOINC 绑定）。

    兼容 ref 形态：``systolic_bp``、``11:systolic_bp``、``e11:systolic_bp``、
    ``encounter:11:systolic_bp``、``observation:encounter:11:systolic_bp``。
    """
    c = _Collect("observation", ref)
    enc_ref = None
    obs_name = ref
    if ":" in ref:
        parts = [p for p in ref.split(":") if p != ""]
        obs_name = parts[-1]
        prefix = parts[:-1]
        if prefix and prefix[0].lower() in ("observation", "obs"):
            prefix = prefix[1:]
        if len(prefix) >= 2 and prefix[0].lower() in ("encounter", "patient", "p", "user"):
            if prefix[0].lower() == "encounter":
                enc_ref = prefix[1]
        elif len(prefix) == 1 and prefix[0].lower() not in ("patient", "p", "user"):
            enc_ref = prefix[0]
        elif len(prefix) >= 2 and prefix[0].isdigit():
            enc_ref = prefix[0]
    enc_id: int | None = None
    if enc_ref:
        token = enc_ref[1:] if enc_ref.lower().startswith("e") and enc_ref[1:].isdigit() else enc_ref
        if token.isdigit():
            enc_id = int(token)
    if enc_id is not None:
        r = await db.get(MedicalRecord, enc_id)
        if r is not None:
            en = c.inc("encounter", r.id, "encounter_observation",
                       f"{r.date:%Y-%m-%d} {r.hospital} {r.department}",
                       f"{r.visit_type} · {r.diagnosis}", r.date)
            u = await db.get(User, r.user_id)
            if u is not None:
                pn = c.node("patient", u.id, u.name or f"患者{u.id}",
                            _patient_summary(u))
                c.edge(pn["id"], en["id"], "patient_encounter")
        else:
            c.notes.append("观测所属就诊实例不存在")
    norm = _normalize_observation_name(obs_name)
    feature = _OBS_ALIASES.get(norm)
    if feature:
        await _term_node_for_loinc(db, c, feature, "out")
    else:
        c.notes.append("观测名未命中 OBSERVATION_LOINC 6 项绑定")
    return c.as_raw()


async def _nb_owner(db: AsyncSession, object_key: str, ref: str) -> dict:
    """9 类患者归属对象：回指患者 + 档案补充边。"""
    c = _Collect(object_key, ref)
    model = _OWNER_MODELS[object_key]
    if not ref.isdigit():
        return c.as_raw()
    row = await db.get(model, int(ref))
    if row is None:
        return c.as_raw()
    u = await db.get(User, row.user_id) if getattr(row, "user_id", None) is not None else None
    if u is not None:
        c.inc("patient", u.id, _OWNER_RELATION[object_key],
              u.name or f"患者{u.id}", _patient_summary(u))

    if object_key == "archive_record":
        # 档案条目派生诊断 + 来源文档回指
        if row.document_id:
            doc = await db.get(BodyDocument, row.document_id)
            if doc is not None:
                dn = c.node("archive_document", doc.id, doc.filename,
                            doc.doc_kind, doc.uploaded_at)
                c.edge(dn["id"], c.self_id, "document_record")
        if row.description:
            c.out("condition", f"b{row.id}", "archive_record_condition",
                  row.description[:60], f"来源：档案自述（{row.organ}）")
    elif object_key == "archive_document":
        records = (await db.execute(
            select(BodyRecord).where(BodyRecord.document_id == row.id)
            .order_by(BodyRecord.created_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
        for r in records:
            c.out("archive_record", r.id, "document_record",
                  f"[{r.organ}] {r.description[:40]}",
                  r.source_label + (f" · {r.event_date}" if r.event_date else ""),
                  r.created_at)
    return c.as_raw()


async def _nb_archive_record(db: AsyncSession, ref: str) -> dict:
    return await _nb_owner(db, "archive_record", ref)


async def _nb_archive_document(db: AsyncSession, ref: str) -> dict:
    return await _nb_owner(db, "archive_document", ref)


async def _nb_eeg_session(db: AsyncSession, ref: str) -> dict:
    return await _nb_owner(db, "eeg_session", ref)


async def _nb_imaging_study(db: AsyncSession, ref: str) -> dict:
    return await _nb_owner(db, "imaging_study", ref)


async def _nb_cancer_assessment(db: AsyncSession, ref: str) -> dict:
    return await _nb_owner(db, "cancer_assessment", ref)


async def _nb_medication_owner(db: AsyncSession, ref: str) -> dict:
    return await _nb_owner(db, "medication", ref)


async def _nb_archive_attachment(db: AsyncSession, ref: str) -> dict:
    return await _nb_owner(db, "archive_attachment", ref)


async def _nb_coverage(db: AsyncSession, ref: str) -> dict:
    return await _nb_owner(db, "coverage", ref)


async def _nb_authorization(db: AsyncSession, ref: str) -> dict:
    return await _nb_owner(db, "authorization", ref)


async def _nb_policy(db: AsyncSession, ref: str) -> dict:
    """政策：仅按 policy_link_count 留痕返回 EEG/影像联动实例（不建临床边）。"""
    c = _Collect("policy", ref)
    policy = await db.get(PolicyDocument, int(ref)) if ref.isdigit() else None
    if policy is None:
        return c.as_raw()
    eegs = (await db.execute(
        select(EEGRecord).where(EEGRecord.policy_link_count > 0)
        .order_by(EEGRecord.recorded_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for e in eegs:
        c.inc("eeg_session", e.id, "eeg_policy", f"脑电 {e.mental_state_label}",
              f"联动政策留痕 {e.policy_link_count} 次", e.recorded_at)
    imagings = (await db.execute(
        select(ImagingRecord).where(ImagingRecord.policy_link_count > 0)
        .order_by(ImagingRecord.recorded_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for im in imagings:
        c.inc("imaging_study", im.id, "imaging_policy",
              f"{im.study_type} {im.risk_level}",
              f"联动政策留痕 {im.policy_link_count} 次", im.recorded_at)
    if not c.nodes:
        c.notes.append("暂无联动政策实例记录（policy_link_count 留痕）")
    return c.as_raw()


async def _nb_data_product(db: AsyncSession, ref: str) -> dict:
    c = _Collect("data_product", ref)
    product = await db.get(DataProduct, ref)
    if product is None:
        return c.as_raw()
    txs = (await db.execute(
        select(DataTransaction).where(DataTransaction.product_id == ref)
        .order_by(DataTransaction.created_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for t in txs:
        c.out("transaction", t.id, "product_transaction",
              f"{t.buyer} ¥{t.amount}", f"{t.status} · {t.purpose}", t.created_at)
        pays = (await db.execute(
            select(PaymentOrder).where(PaymentOrder.ref_id == t.id)
            .order_by(PaymentOrder.created_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
        for p in pays:
            c.out("payment_order", p.order_no, "transaction_payment",
                  f"{p.kind} ¥{p.amount_cents / 100:.0f}", p.status, p.created_at)
            # 语义修正：transaction_payment 边方向为 transaction → payment_order
            c.edges[-1] = _edge(f"transaction:{t.id}",
                                f"payment_order:{p.order_no}", "transaction_payment")
    apps = (await db.execute(
        select(ExchangeApplication).where(ExchangeApplication.product_id == ref)
        .order_by(ExchangeApplication.created_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for a in apps:
        c.out("exchange_app", a.id, "product_exchange_app", a.app_name,
              f"{a.provider} · {a.status}", a.created_at)
    return c.as_raw()


async def _nb_transaction(db: AsyncSession, ref: str) -> dict:
    c = _Collect("transaction", ref)
    tx = await db.get(DataTransaction, ref)
    if tx is None:
        return c.as_raw()
    product = await db.get(DataProduct, tx.product_id)
    if product is not None:
        c.inc("data_product", product.id, "product_transaction", product.name,
              f"{product.provider} · {product.data_type}", product.created_at)
    pays = (await db.execute(
        select(PaymentOrder).where(PaymentOrder.ref_id == ref)
        .order_by(PaymentOrder.created_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for p in pays:
        c.out("payment_order", p.order_no, "transaction_payment",
              f"{p.kind} ¥{p.amount_cents / 100:.0f}", p.status, p.created_at)
    return c.as_raw()


async def _nb_payment_order(db: AsyncSession, ref: str) -> dict:
    c = _Collect("payment_order", ref)
    p = (await db.execute(
        select(PaymentOrder).where(PaymentOrder.order_no == ref)
        .limit(1))).scalars().first()
    if p is None and ref.isdigit():
        p = await db.get(PaymentOrder, int(ref))
    if p is None:
        return c.as_raw()
    tx = await db.get(DataTransaction, p.ref_id) if p.ref_id else None
    if tx is not None:
        c.inc("transaction", tx.id, "transaction_payment",
              f"{tx.buyer} ¥{tx.amount}", f"{tx.status} · {tx.purpose}", tx.created_at)
    return c.as_raw()


async def _nb_federation_job(db: AsyncSession, ref: str) -> dict:
    c = _Collect("federation_job", ref)
    job, kind = await _load_job(db, ref)
    if job is None:
        return c.as_raw()
    if kind == "distributed" and getattr(job, "hospital_id", None):
        h = await db.get(Hospital, job.hospital_id)
        if h is not None:
            c.inc("hospital", h.id, "hospital_job", h.name,
                  f"机构编码 {h.code}", h.created_at)
    node_ids = (await db.execute(
        select(distinct(DistributedUpdate.node_id))
        .where(DistributedUpdate.job_id == ref).limit(MAX_NODES_PER_TYPE))).scalars().all()
    if node_ids:
        nodes = (await db.execute(
            select(FederatedNode).where(FederatedNode.id.in_(node_ids))
            .limit(MAX_NODES_PER_TYPE))).scalars().all()
        for n in nodes:
            c.inc("federated_node", n.id, "node_job", n.name,
                  f"节点状态：{n.status}", n.last_seen_at or n.created_at)
    return c.as_raw()


async def _nb_federated_node(db: AsyncSession, ref: str) -> dict:
    c = _Collect("federated_node", ref)
    node = await db.get(FederatedNode, ref)
    if node is None:
        return c.as_raw()
    if node.hospital_id:
        h = await db.get(Hospital, node.hospital_id)
        if h is not None:
            c.inc("hospital", h.id, "hospital_node", h.name,
                  f"机构编码 {h.code}", h.created_at)
    job_ids = (await db.execute(
        select(distinct(DistributedUpdate.job_id))
        .where(DistributedUpdate.node_id == ref).limit(MAX_NODES_PER_TYPE))).scalars().all()
    for jid in job_ids:
        job, _kind = await _load_job(db, jid)
        if job is not None:
            c.out("federation_job", job.id, "node_job", _job_label(job),
                  _job_summary(job), job.created_at)
    return c.as_raw()


async def _nb_propagation_event(db: AsyncSession, ref: str) -> dict:
    c = _Collect("propagation_event", ref)
    ev = await db.get(PropagationEvent, ref)
    if ev is None:
        return c.as_raw()
    src = (ev.source_object or "").strip()
    if ":" in src:
        obj_key, target_ref = src.split(":", 1)
    else:
        obj_key, target_ref = src, ""
    if obj_key in CDM_OBJECTS and target_ref:
        c.out(obj_key, target_ref, "propagation_event_source",
              CDM_OBJECTS[obj_key].label, "传播事件源对象")
    else:
        c.notes.append("传播源对象未归一到 CDM 对象")
    return c.as_raw()


async def _nb_exchange_app(db: AsyncSession, ref: str) -> dict:
    c = _Collect("exchange_app", ref)
    app = await db.get(ExchangeApplication, ref)
    if app is None:
        return c.as_raw()
    if app.product_id:
        product = await db.get(DataProduct, app.product_id)
        if product is not None:
            c.inc("data_product", product.id, "product_exchange_app",
                  product.name, f"{product.provider} · {product.data_type}",
                  product.created_at)
        else:
            c.notes.append("应用关联的数据产品不存在")
    else:
        c.notes.append("应用未关联数据产品")
    return c.as_raw()


async def _nb_governed_record(db: AsyncSession, ref: str) -> dict:
    c = _Collect("governed_record", ref)
    row = await db.get(GovernedRecord, ref)
    if row is None:
        return c.as_raw()
    uid = _parse_patient_ref(row.user_id or "")
    u = await db.get(User, uid) if uid is not None else None
    if u is not None:
        c.inc("patient", u.id, "patient_governed_record",
              u.name or f"患者{u.id}", _patient_summary(u))
    else:
        c.notes.append("治理档案的 user_id 未匹配到患者")
    return c.as_raw()


async def _nb_terminology(db: AsyncSession, ref: str) -> dict:
    """术语概念：仅按 observation_term 返回被绑定的外部 observation 对象。"""
    c = _Collect("terminology", ref)
    code_to_features: dict[str, list[str]] = {}
    for feature, code in OBSERVATION_LOINC.items():
        code_to_features.setdefault(code, []).append(feature)
    features: list[str] = []
    if ref.isdigit():
        concept = await db.get(Concept, int(ref))
        if concept is not None and concept.system == "LOINC":
            features = code_to_features.get(concept.code, [])
    elif ":" in ref:
        system, _, code = ref.partition(":")
        if system.upper() == "LOINC":
            features = code_to_features.get(code, [])
    else:
        norm = _normalize_observation_name(ref)
        if norm in OBSERVATION_LOINC:
            features = [norm]
    if not features:
        c.notes.append("该术语未绑定观测特征（observation_term 仅覆盖 OBSERVATION_LOINC 6 项）")
    for feature in features:
        code = OBSERVATION_LOINC[feature]
        # terminology → observation：边方向为 observation → terminology（inc）
        c.inc("observation", feature, "observation_term", feature,
              f"外部观测特征（LOINC:{code} 绑定）")
    return c.as_raw()


# ---- HPCV-GV1.0 专病队列对象 resolver ----

_RESIDENT_SUMMARY = "队列居民（去标识）"


async def _nb_cohort_resident(db: AsyncSession, ref: str) -> dict:
    c = _Collect("cohort_resident", ref)
    row = await db.get(HpcvResident, ref)
    if row is None:
        return c.as_raw()
    screenings = (await db.execute(
        select(HpcvScreeningVisit).where(HpcvScreeningVisit.resident_id == ref)
        .order_by(HpcvScreeningVisit.created_at.desc())
        .limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in screenings:
        c.out("screening_visit", r.id, "cohort_resident_screening_visit",
              "筛查检测记录", "筛查检测记录", r.created_at)
    endos = (await db.execute(
        select(HpcvEndoscopy).where(HpcvEndoscopy.resident_id == ref)
        .order_by(HpcvEndoscopy.created_at.desc())
        .limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in endos:
        c.out("endoscopy_exam", r.id, "cohort_resident_endoscopy",
              "内镜检查记录", f"内镜分级：{r.endo_class or '未分级'}",
              r.visit_time or r.created_at)
    treatments = (await db.execute(
        select(HpcvTreatment).where(HpcvTreatment.resident_id == ref)
        .order_by(HpcvTreatment.created_at.desc())
        .limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in treatments:
        c.out("eradication_treatment", r.id, "cohort_resident_treatment",
              "根除治疗记录", "根除治疗记录", r.start_date or r.created_at)
    followups = (await db.execute(
        select(HpcvFollowUp).where(HpcvFollowUp.resident_id == ref)
        .order_by(HpcvFollowUp.created_at.desc())
        .limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in followups:
        c.out("referral_followup", r.id, "cohort_resident_followup",
              "随访转诊记录", f"随访状态：{r.visit_status or '未知'}", r.created_at)
    labels = (await db.execute(
        select(HpcvLabel).where(HpcvLabel.resident_id == ref)
        .order_by(HpcvLabel.created_at.desc())
        .limit(MAX_NODES_PER_TYPE))).scalars().all()
    for l in labels:
        c.out("cohort_label", l.id, "cohort_resident_label",
              f"队列标注：{l.label_type}", f"标注状态：{l.status}", l.created_at)
    cohort = await db.get(HpcvCohortRecord, ref)
    if cohort is not None:
        c.out("hpcv_cohort", cohort.id, "cohort_resident_cohort",
              "队列导出档案（ADS）", f"数据集版本：{cohort.dataset_version}",
              None)
    return c.as_raw()


async def _nb_screening_visit(db: AsyncSession, ref: str) -> dict:
    c = _Collect("screening_visit", ref)
    row = await db.get(HpcvScreeningVisit, ref)
    if row is None:
        return c.as_raw()
    resident = await db.get(HpcvResident, row.resident_id)
    if resident is not None:
        c.inc("cohort_resident", resident.id, "cohort_resident_screening_visit",
              resident.id, _RESIDENT_SUMMARY, resident.created_at)
    c.notes.append("筛查与内镜/随访无直接桥键（筛查表无 referral_no/就诊日期列）")
    return c.as_raw()


async def _nb_endoscopy_exam(db: AsyncSession, ref: str) -> dict:
    c = _Collect("endoscopy_exam", ref)
    row = await db.get(HpcvEndoscopy, ref)
    if row is None:
        return c.as_raw()
    resident = await db.get(HpcvResident, row.resident_id)
    if resident is not None:
        c.inc("cohort_resident", resident.id, "cohort_resident_endoscopy",
              resident.id, _RESIDENT_SUMMARY, resident.created_at)
    if row.referral_no:
        follows = (await db.execute(
            select(HpcvFollowUp).where(HpcvFollowUp.referral_no == row.referral_no)
            .limit(MAX_NODES_PER_TYPE))).scalars().all()
        for f in follows:
            c.inc("referral_followup", f.id, "followup_endoscopy",
                  "随访转诊记录", f"随访状态：{f.visit_status or '未知'}",
                  f.created_at)
    else:
        c.notes.append("无转诊单号（referral_no 为空），未关联随访记录")
    labels = (await db.execute(
        select(HpcvLabel).where(HpcvLabel.resident_id == row.resident_id,
                                 HpcvLabel.label_type == "内镜分级")
        .limit(MAX_NODES_PER_TYPE))).scalars().all()
    for l in labels:
        c.out("cohort_label", l.id, "endoscopy_label",
              f"队列标注：{l.label_type}", f"标注状态：{l.status}", l.created_at)
    return c.as_raw()


async def _nb_cohort_label(db: AsyncSession, ref: str) -> dict:
    c = _Collect("cohort_label", ref)
    row = await db.get(HpcvLabel, ref)
    if row is None:
        return c.as_raw()
    resident = await db.get(HpcvResident, row.resident_id)
    if resident is not None:
        c.inc("cohort_resident", resident.id, "cohort_resident_label",
              resident.id, _RESIDENT_SUMMARY, resident.created_at)
    if row.label_type == "内镜分级":
        endos = (await db.execute(
            select(HpcvEndoscopy).where(HpcvEndoscopy.resident_id == row.resident_id)
            .limit(MAX_NODES_PER_TYPE))).scalars().all()
        for e in endos:
            c.inc("endoscopy_exam", e.id, "endoscopy_label",
                  "内镜检查记录", f"内镜分级：{e.endo_class or '未分级'}",
                  e.visit_time or e.created_at)
    else:
        c.notes.append("该标注类型不适用内镜分级关联（endoscopy_label 仅限内镜分级）")
    cohort = await db.get(HpcvCohortRecord, row.resident_id)
    if cohort is not None:
        c.out("hpcv_cohort", cohort.id, "cohort_label_ads",
              "队列导出档案（ADS）", f"数据集版本：{cohort.dataset_version}",
              None)
    return c.as_raw()


async def _nb_eradication_treatment(db: AsyncSession, ref: str) -> dict:
    c = _Collect("eradication_treatment", ref)
    row = await db.get(HpcvTreatment, ref)
    if row is None:
        return c.as_raw()
    resident = await db.get(HpcvResident, row.resident_id)
    if resident is not None:
        c.inc("cohort_resident", resident.id, "cohort_resident_treatment",
              resident.id, _RESIDENT_SUMMARY, resident.created_at)
    c.notes.append("根除治疗复查与筛查记录间无可靠时间桥键，不建立关联")
    return c.as_raw()


async def _nb_referral_followup(db: AsyncSession, ref: str) -> dict:
    c = _Collect("referral_followup", ref)
    row = await db.get(HpcvFollowUp, ref)
    if row is None:
        return c.as_raw()
    resident = await db.get(HpcvResident, row.resident_id)
    if resident is not None:
        c.inc("cohort_resident", resident.id, "cohort_resident_followup",
              resident.id, _RESIDENT_SUMMARY, resident.created_at)
    if row.referral_no:
        endos = (await db.execute(
            select(HpcvEndoscopy).where(HpcvEndoscopy.referral_no == row.referral_no)
            .limit(MAX_NODES_PER_TYPE))).scalars().all()
        for e in endos:
            c.out("endoscopy_exam", e.id, "followup_endoscopy",
                  "内镜检查记录", f"内镜分级：{e.endo_class or '未分级'}",
                  e.visit_time or e.created_at)
    else:
        c.notes.append("无转诊单号（referral_no 为空），未关联内镜")
    return c.as_raw()


async def _nb_hpcv_cohort(db: AsyncSession, ref: str) -> dict:
    c = _Collect("hpcv_cohort", ref)
    row = await db.get(HpcvCohortRecord, ref)
    if row is None:
        return c.as_raw()
    resident = await db.get(HpcvResident, ref)
    if resident is not None:
        c.inc("cohort_resident", resident.id, "cohort_resident_cohort",
              resident.id, _RESIDENT_SUMMARY, resident.created_at)
    labels = (await db.execute(
        select(HpcvLabel).where(HpcvLabel.resident_id == ref)
        .limit(MAX_NODES_PER_TYPE))).scalars().all()
    for l in labels:
        c.inc("cohort_label", l.id, "cohort_label_ads",
              f"队列标注：{l.label_type}", f"标注状态：{l.status}", l.created_at)
    return c.as_raw()


# 邻接解析注册表（全部 31 个 CDM 对象；未注册对象走兜底 supported=false）
NEIGHBOR_RESOLVERS: dict[str, Any] = {
    "patient": _nb_patient,
    "hospital": _nb_hospital,
    "encounter": _nb_encounter,
    "condition": _nb_condition,
    "medication": _nb_medication,
    "observation": _nb_observation,
    "eeg_session": _nb_eeg_session,
    "imaging_study": _nb_imaging_study,
    "cancer_assessment": _nb_cancer_assessment,
    "archive_document": _nb_archive_document,
    "archive_record": _nb_archive_record,
    "archive_attachment": _nb_archive_attachment,
    "coverage": _nb_coverage,
    "authorization": _nb_authorization,
    "policy": _nb_policy,
    "data_product": _nb_data_product,
    "transaction": _nb_transaction,
    "payment_order": _nb_payment_order,
    "federation_job": _nb_federation_job,
    "federated_node": _nb_federated_node,
    "propagation_event": _nb_propagation_event,
    "exchange_app": _nb_exchange_app,
    "governed_record": _nb_governed_record,
    "cohort_resident": _nb_cohort_resident,
    "screening_visit": _nb_screening_visit,
    "endoscopy_exam": _nb_endoscopy_exam,
    "eradication_treatment": _nb_eradication_treatment,
    "referral_followup": _nb_referral_followup,
    "cohort_label": _nb_cohort_label,
    "hpcv_cohort": _nb_hpcv_cohort,
    "terminology": _nb_terminology,
}

# 已实现邻接解析的关系边（非动态边全集；用于 CI 覆盖门禁 T2.14）
NEIGHBOR_SUPPORTED_RELATIONS: frozenset[str] = frozenset({
    "patient_encounter", "patient_medication", "patient_coverage",
    "patient_authorization", "patient_eeg", "patient_imaging", "patient_cancer",
    "patient_archive_document", "patient_archive_record",
    "patient_archive_attachment",
    "encounter_condition", "archive_record_condition", "document_record",
    "encounter_observation",
    "hospital_encounter", "hospital_node", "hospital_job", "node_job",
    "product_transaction", "transaction_payment",
    "eeg_policy", "imaging_policy",
    "cohort_resident_screening_visit", "cohort_resident_endoscopy",
    "cohort_resident_treatment", "cohort_resident_followup",
    "cohort_resident_label", "cohort_resident_cohort",
    "followup_endoscopy", "endoscopy_label", "cohort_label_ads",
    "patient_governed_record", "product_exchange_app", "observation_term",
})


async def neighbors(db: AsyncSession, object_key: str, ref: str) -> dict:
    """任意对象的邻接查询：按 NEIGHBOR_RESOLVERS 注册表分派并统一组装。

    查询根节点若在解析结果中有邻居，则补入 nodes 头部（保证所有边的两端
    都在 nodes 内，满足 Spec §5.1 第 4 条）；实例不存在且无关联时仍返回空 nodes。
    """
    if object_key not in CDM_OBJECTS:
        return {}
    ref = str(ref)
    resolver = NEIGHBOR_RESOLVERS.get(object_key)
    if resolver is None:
        return _finalize(object_key, ref, [], [], [], supported=False,
                         reason="邻接解析尚未实现")
    raw = await resolver(db, ref)
    nodes = list(raw.get("nodes", []))
    edges = raw.get("edges", [])
    root_id = f"{object_key}:{ref}"
    if (nodes or edges) and not any(n.get("id") == root_id for n in nodes):
        nodes.insert(0, _node(object_key, ref, CDM_OBJECTS[object_key].label, ""))
    return _finalize(object_key, ref, nodes, edges, raw.get("notes"),
                     raw.get("extra"))


# ---------------------------------------------------------------------------
# WP2：HPCV 居民专病链图（授权校验/随访过滤/字段最小化；路由层写审计/限流）
# ---------------------------------------------------------------------------

class ResidentGraphForbidden(Exception):
    """居民未授权数据使用（路由层转 403 固定文案）。"""


async def _consent_granted(db: AsyncSession, resident_id: str,
                           consent_type: str) -> bool:
    rows = (await db.execute(
        select(HpcvConsent).where(HpcvConsent.resident_id == resident_id,
                                  HpcvConsent.consent_type == consent_type)
    )).scalars().all()
    return any(bool(r.granted) for r in rows)


def _date_only(value: datetime | None) -> str:
    """脱敏日期精度：仅保留 YYYY-MM-DD。"""
    return value.date().isoformat() if isinstance(value, datetime) else ""


def _min_node(object_key: str, obj_id: Any, label: str, summary: str,
              date: str = "") -> dict:
    """字段最小化节点：对象类型/ID/脱敏日期/固定通用文案，不含 PHI 自由文本。"""
    return {
        "id": f"{object_key}:{obj_id}",
        "object": object_key,
        "object_label": CDM_OBJECTS[object_key].label,
        "ref": str(obj_id),
        "label": label,
        "summary": summary,
        "date": date or "",
    }


async def resident_graph(db: AsyncSession, resident_id: str) -> dict | None:
    """HPCV 居民专病链图（只读，字段最小化）。

    - 居民不存在 → None（路由 404）；
    - datause 未授权 → 抛 ResidentGraphForbidden（路由 403 固定文案）；
    - followup 未授权 → 不返回 referral_followup 节点及 followup_endoscopy 边，
      notes 固定提示「居民未授权随访数据」；
    - 仅保留两端都在本次返回节点集内的边（根节点 cohort_resident 在内）。
    """
    rid = str(resident_id)
    resident = await db.get(HpcvResident, rid)
    if resident is None:
        return None
    if not await _consent_granted(db, rid, "datause"):
        raise ResidentGraphForbidden("居民未授权数据使用，禁止查询")
    followup_ok = await _consent_granted(db, rid, "followup")

    nodes: list[dict] = []
    edges: list[dict] = []
    notes: list[str] = []
    root_id = f"cohort_resident:{rid}"
    nodes.append(_min_node("cohort_resident", rid, rid, "队列居民（去标识）",
                           _date_only(resident.created_at)))

    def add_node(object_key: str, obj_id: Any, label: str, summary: str,
                 date: str = "") -> str:
        n = _min_node(object_key, obj_id, label, summary, date)
        nodes.append(n)
        return n["id"]

    screening_ids: list[str] = []
    screenings = (await db.execute(
        select(HpcvScreeningVisit).where(HpcvScreeningVisit.resident_id == rid)
        .order_by(HpcvScreeningVisit.created_at.desc())
        .limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in screenings:
        nid = add_node("screening_visit", r.id, "筛查检测记录", "筛查检测记录",
                       _date_only(r.created_at))
        screening_ids.append(nid)
        edges.append(_edge(root_id, nid, "cohort_resident_screening_visit"))

    endo_ids: list[str] = []
    endo_refs: dict[str, str] = {}
    endos = (await db.execute(
        select(HpcvEndoscopy).where(HpcvEndoscopy.resident_id == rid)
        .order_by(HpcvEndoscopy.created_at.desc())
        .limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in endos:
        nid = add_node("endoscopy_exam", r.id, "内镜检查记录",
                       f"内镜检查记录（分级：{r.endo_class or '未分级'}）",
                       str(r.visit_time or _date_only(r.created_at)))
        endo_ids.append(nid)
        if r.referral_no:
            endo_refs.setdefault(r.referral_no, []).append(nid)
        edges.append(_edge(root_id, nid, "cohort_resident_endoscopy"))

    treatments = (await db.execute(
        select(HpcvTreatment).where(HpcvTreatment.resident_id == rid)
        .order_by(HpcvTreatment.created_at.desc())
        .limit(MAX_NODES_PER_TYPE))).scalars().all()
    for r in treatments:
        nid = add_node("eradication_treatment", r.id, "根除治疗记录",
                       "根除治疗记录", str(r.start_date or _date_only(r.created_at)))
        edges.append(_edge(root_id, nid, "cohort_resident_treatment"))

    if followup_ok:
        follows = (await db.execute(
            select(HpcvFollowUp).where(HpcvFollowUp.resident_id == rid)
            .order_by(HpcvFollowUp.created_at.desc())
            .limit(MAX_NODES_PER_TYPE))).scalars().all()
        for r in follows:
            nid = add_node("referral_followup", r.id, "随访转诊记录",
                           "随访转诊记录", _date_only(r.created_at))
            edges.append(_edge(root_id, nid, "cohort_resident_followup"))
            # followup_endoscopy：referral_no 非空且两端均匹配
            if r.referral_no and r.referral_no in endo_refs:
                for eid in endo_refs[r.referral_no]:
                    edges.append(_edge(nid, eid, "followup_endoscopy"))
    else:
        notes.append("居民未授权随访数据")

    endoscopy_label_ids: list[str] = []
    labels = (await db.execute(
        select(HpcvLabel).where(HpcvLabel.resident_id == rid)
        .order_by(HpcvLabel.created_at.desc())
        .limit(MAX_NODES_PER_TYPE))).scalars().all()
    for l in labels:
        nid = add_node("cohort_label", l.id, f"队列标注：{l.label_type}",
                       f"队列标注（状态：{l.status}）", _date_only(l.created_at))
        edges.append(_edge(root_id, nid, "cohort_resident_label"))
        if l.label_type == "内镜分级":
            endoscopy_label_ids.append(nid)

    # endoscopy_label：同居民 + label_type=内镜分级
    for eid in endo_ids:
        for lid in endoscopy_label_ids:
            edges.append(_edge(eid, lid, "endoscopy_label"))

    cohort = await db.get(HpcvCohortRecord, rid)
    if cohort is not None:
        cid = add_node("hpcv_cohort", cohort.id, "队列导出档案（ADS）",
                       "队列导出档案（ADS）", "")
        edges.append(_edge(root_id, cid, "cohort_resident_cohort"))
        # cohort_label_ads：cohort_label.resident_id == hpcv_cohort.id
        for l in labels:
            edges.append(_edge(f"cohort_label:{l.id}", cid, "cohort_label_ads"))

    return _finalize("cohort_resident", rid, nodes, edges, notes)
