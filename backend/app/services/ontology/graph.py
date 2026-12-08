"""基于真实 DB 的 CDM 对象图谱查询（只读）。

提供：
- object_counts：对象目录行数统计（目录页）；
- patient_graph：一名患者的跨域关联视图（就诊/用药/脑电/影像/泛癌/档案/授权/参保）——
  「急诊医生能看到患者在另一机构的完整图景」的 API 形态；
- neighbors：任意对象的邻接查询（按关系边解析）。

实现约束：邻接表 + SQLAlchemy 查询，零新增依赖、零图数据库。
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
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
    DataAuthorization,
    DataProduct,
    DataTransaction,
    DistributedJob,
    DistributedUpdate,
    EEGRecord,
    FederatedNode,
    FederationJob,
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
    TenantUsageDaily,
    User,
    GovernedRecord,
    ExchangeApplication,
    PropagationEvent,
)
from app.services.ontology.schema import CDM_OBJECTS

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
          date: datetime | None = None) -> dict:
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


def _wrap(nodes: list[dict], edges: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for n in nodes:
        counts[n["object"]] = counts.get(n["object"], 0) + 1
    return {"nodes": nodes, "edges": edges, "counts": counts,
            "relations_used": sorted({e["relation"] for e in edges})}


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
                       f"{user.city or ''} {user.insurance_type or ''}".strip()))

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

    return _wrap(nodes, edges) | {
        "patient": {"id": pid, "name": user.name, "patient_id": user.id},
    }


async def neighbors(db: AsyncSession, object_key: str, ref: str) -> dict:
    """任意对象的邻接查询：返回按关系边连接的对象实例。"""
    if object_key not in CDM_OBJECTS:
        return {}

    nodes: list[dict] = []
    edges: list[dict] = []

    async def _link(n: dict, relation_key: str, direction: str):
        nodes.append(n)
        if direction == "out":
            edges.append(_edge(f"{object_key}:{ref}", n["id"], relation_key))
        else:
            edges.append(_edge(n["id"], f"{object_key}:{ref}", relation_key))

    # 患者：直接展开跨域图
    if object_key == "patient":
        g = await patient_graph(db, ref)
        return g or {"nodes": [], "edges": [], "counts": {}, "relations_used": []}

    # 就诊：患者 + 诊断
    if object_key == "encounter" and ref.isdigit():
        r = await db.get(MedicalRecord, int(ref))
        if r:
            u = await db.get(User, r.user_id)
            if u:
                await _link(_node("patient", u.id, u.name or f"患者{u.id}"),
                            "patient_encounter", "in")
            if r.diagnosis:
                await _link(_node("condition", f"e{r.id}", r.diagnosis, f"来源：就诊 #{r.id}"),
                            "encounter_condition", "out")
        return _wrap(nodes, edges)

    # 有患者归属的对象：回指患者
    owner_model = _OWNER_MODELS.get(object_key)
    if owner_model is not None and ref.isdigit():
        row = await db.get(owner_model, int(ref))
        if row and getattr(row, "user_id", None):
            u = await db.get(User, row.user_id)
            if u:
                await _link(_node("patient", u.id, u.name or f"患者{u.id}"),
                            _OWNER_RELATION[object_key], "in")
        return _wrap(nodes, edges)

    # 数据产品：交易 + 支付
    if object_key == "data_product":
        txs = (await db.execute(
            select(DataTransaction).where(DataTransaction.product_id == ref)
            .order_by(DataTransaction.created_at.desc()).limit(MAX_NODES_PER_TYPE))).scalars().all()
        for t in txs:
            await _link(_node("transaction", t.id, f"{t.buyer} ¥{t.amount}",
                              f"{t.status} · {t.purpose}", t.created_at),
                        "product_transaction", "out")
            pays = (await db.execute(
                select(PaymentOrder).where(PaymentOrder.ref_id == t.id))).scalars().all()
            for p in pays:
                await _link(_node("payment_order", p.order_no,
                                  f"{p.kind} ¥{p.amount_cents / 100:.0f}",
                                  p.status, p.created_at), "transaction_payment", "out")
        return _wrap(nodes, edges)

    return _wrap(nodes, edges)
