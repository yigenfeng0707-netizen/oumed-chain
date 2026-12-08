"""本体变更传播引擎（P0-3 · 对标 NHS Foundry Ontology 的变更实时传播）。

NHS 样例：手术室场次取消 → 等待名单条目、床位分配、顾问排班与利用率
仪表盘实时联动更新。本模块把同一机制做进本平台：一次业务变更沿 CDM
关系边传播到所有受影响对象，每个受影响对象带动作：

- update      实际变更（引擎直接落库，applied=True）
- flag_review 标记复核（记录，由人工/下游流程处理）
- notify      通知留痕

事件本身入存证链（sha256 串联），任何篡改都会导致链条断裂。
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    DataAuthorization,
    DataProduct,
    DataTransaction,
    EEGRecord,
    FederatedNode,
    HpcvCohortRecord,
    HpcvConsent,
    HpcvResident,
    ImagingRecord,
    MedicalRecord,
    MedicationRecord,
    PaymentOrder,
    PropagationEvent,
    User,
)

logger = logging.getLogger(__name__)

ACTIONS = ("update", "flag_review", "notify")


@dataclass(frozen=True)
class PropagationRule:
    event_type: str
    source_object: str
    label: str
    description: str


PROPAGATION_RULES: list[PropagationRule] = [
    PropagationRule("encounter.cancelled", "encounter", "就诊取消",
                    "取消就诊 → 派生诊断复核 + 同日用药/检查复核 + 相关授权重确认"),
    PropagationRule("patient.transferred", "patient", "患者转院",
                    "转院 → 归属医院更新 + 全部授权复核 + 目标医院节点提示"),
    PropagationRule("authorization.revoked", "authorization", "授权撤销",
                    "撤销授权 → 同数据域其他授权连带复核 + 患者可见性通知"),
    PropagationRule("product.delisted", "data_product", "产品下架",
                    "下架产品 → 状态更新 + 已成交交易复核 + 关联支付通知"),
    PropagationRule("cohort.merged", "cohort_resident", "队列主索引合并",
                    "R1-R4 合并 → 队列居民主索引更新（合并日志留痕，检测记录全量保留）"),
    PropagationRule("cohort.consent_withdrawn", "cohort_resident", "队列授权撤回",
                    "四项授权撤回 → 15 日内全链路生效，按版本化语义自下一版本起移除其记录"),
]


def rules_catalog() -> list[dict]:
    return [{"event_type": r.event_type, "source_object": r.source_object,
             "label": r.label, "description": r.description}
            for r in PROPAGATION_RULES]


def _affected(object_key: str, ref, action: str, note: str, applied: bool = False) -> dict:
    return {"object": object_key, "ref": str(ref), "action": action,
            "note": note, "applied": applied}


async def _resolve_encounter_cancelled(db: AsyncSession, encounter_id: int) -> list[dict]:
    enc = await db.get(MedicalRecord, encounter_id)
    if enc is None:
        return []
    out: list[dict] = [_affected("condition", f"e{enc.id}", "flag_review",
                                 f"派生自就诊 #{enc.id} 的诊断「{enc.diagnosis}」需复核")]
    # 同日同患者的用药/检查复核
    day = enc.date.date()
    meds = (await db.execute(
        select(MedicationRecord).where(
            MedicationRecord.user_id == enc.user_id))).scalars().all()
    for m in meds:
        if m.date.date() == day:
            out.append(_affected("medication", m.id, "flag_review",
                                 f"与取消就诊同日（{day}）的用药「{m.medication_name}」需复核"))
    for model, key in ((EEGRecord, "eeg_session"), (ImagingRecord, "imaging_study")):
        rows = (await db.execute(select(model).where(model.user_id == enc.user_id))).scalars().all()
        for r in rows:
            if r.recorded_at.date() == day:
                out.append(_affected(key, r.id, "flag_review",
                                     f"与取消就诊同日（{day}）的检查需复核"))
    # 相关授权重确认（数据域含"就诊/就医"字样）
    auths = (await db.execute(
        select(DataAuthorization).where(
            DataAuthorization.user_id == enc.user_id,
            DataAuthorization.is_active.is_(True)))).scalars().all()
    for a in auths:
        if "就诊" in a.data_type or "就医" in a.data_type:
            out.append(_affected("authorization", a.id, "notify",
                                 f"授权「{a.data_type}」依赖的就诊已取消，建议重确认"))
    return out


async def _resolve_patient_transferred(db: AsyncSession, patient_id: int,
                                       payload: dict, apply: bool) -> list[dict]:
    user = await db.get(User, patient_id)
    if user is None:
        return []
    to_hospital = payload.get("to_hospital_id")
    out: list[dict] = []
    if to_hospital is not None:
        if apply:
            user.hospital_id = int(to_hospital)
        out.append(_affected("patient", user.id, "update",
                             f"归属医院更新为医院 #{to_hospital}", applied=apply))
    auths = (await db.execute(
        select(DataAuthorization).where(
            DataAuthorization.user_id == user.id,
            DataAuthorization.is_active.is_(True)))).scalars().all()
    for a in auths:
        out.append(_affected("authorization", a.id, "flag_review",
                             f"跨院后授权「{a.data_type}」需重新确认"))
    if to_hospital is not None:
        nodes = (await db.execute(
            select(FederatedNode).where(
                FederatedNode.hospital_id == int(to_hospital)))).scalars().all()
        for n in nodes:
            out.append(_affected("federated_node", n.id, "notify",
                                 f"患者转入医院「{n.name}」，节点成员资格提示"))
    return out


async def _resolve_authorization_revoked(db: AsyncSession, auth_id: int) -> list[dict]:
    auth = await db.get(DataAuthorization, auth_id)
    if auth is None:
        return []
    out: list[dict] = [_affected("patient", auth.user_id, "notify",
                                 f"数据域「{auth.data_type}」授权已撤销，患者图谱可见性变化")]
    others = (await db.execute(
        select(DataAuthorization).where(
            DataAuthorization.user_id == auth.user_id,
            DataAuthorization.data_type == auth.data_type,
            DataAuthorization.is_active.is_(True),
            DataAuthorization.id != auth.id))).scalars().all()
    for o in others:
        out.append(_affected("authorization", o.id, "flag_review",
                             f"同数据域「{auth.data_type}」的其他授权需连带复核"))
    return out


async def _resolve_product_delisted(db: AsyncSession, product_id: str,
                                    apply: bool) -> list[dict]:
    product = await db.get(DataProduct, product_id)
    if product is None:
        return []
    if apply:
        product.status = "已下架"
    out: list[dict] = [_affected("data_product", product.id, "update",
                                 f"产品「{product.name}」状态更新为已下架", applied=apply)]
    txs = (await db.execute(
        select(DataTransaction).where(
            DataTransaction.product_id == product.id,
            DataTransaction.status == "已成交"))).scalars().all()
    for t in txs:
        out.append(_affected("transaction", t.id, "flag_review",
                             f"已成交交易（买方 {t.buyer}）因产品下架需复核"))
        pays = (await db.execute(
            select(PaymentOrder).where(PaymentOrder.ref_id == t.id))).scalars().all()
        for p in pays:
            out.append(_affected("payment_order", p.order_no, "notify",
                                 f"交易 {t.id} 的支付订单需通知买方"))
    return out


async def _resolve_cohort_merged(db: AsyncSession, ref: str, payload: dict,
                                 apply: bool) -> list[dict]:
    """队列主索引合并：队列居民记录更新（合并日志另表留痕可回滚）。"""
    resident = await db.get(HpcvResident, str(ref))
    if resident is None:
        return []
    return [_affected("cohort_resident", ref, "update",
                      f"主索引合并（{payload.get('rule')}，置信度 {payload.get('confidence')}）："
                      f"{payload.get('from_key')} 并入 {ref}，检测记录全量保留",
                      applied=apply)]


async def _resolve_cohort_consent_withdrawn(db: AsyncSession, ref: str, payload: dict,
                                            apply: bool) -> list[dict]:
    """队列授权撤回：授权台账置撤回 + 导出视图标记待下一版本移除（15 日生效语义）。"""
    consent = await db.get(HpcvConsent, int(ref))
    if consent is None:
        return []
    if apply:
        consent.granted = False
        consent.withdrawn_at = datetime.now(UTC)
    out = [_affected("cohort_resident", consent.resident_id, "notify",
                     f"四项授权之「{consent.consent_type}」已撤回，15 日内全链路生效，"
                     "按版本化语义自下一版本起移除其记录", applied=apply)]
    ads = await db.get(HpcvCohortRecord, consent.resident_id)
    if ads is not None:
        out.append(_affected("hpcv_cohort", consent.resident_id, "flag_review",
                             "导出视图记录待下一版本重跑管线时移除"))
    return out


_RESOLVERS = {
    "encounter.cancelled": lambda db, ref, payload, apply: _resolve_encounter_cancelled(db, int(ref)),
    "patient.transferred": lambda db, ref, payload, apply:
        _resolve_patient_transferred(db, int(ref), payload, apply),
    "authorization.revoked": lambda db, ref, payload, apply: _resolve_authorization_revoked(db, int(ref)),
    "product.delisted": lambda db, ref, payload, apply:
        _resolve_product_delisted(db, str(ref), apply),
    "cohort.merged": lambda db, ref, payload, apply:
        _resolve_cohort_merged(db, str(ref), payload, apply),
    "cohort.consent_withdrawn": lambda db, ref, payload, apply:
        _resolve_cohort_consent_withdrawn(db, str(ref), payload, apply),
}


async def resolve(db: AsyncSession, event_type: str, source_ref: str,
                  payload: dict | None = None) -> list[dict]:
    """解析事件 → 受影响对象清单（纯 dry-run：不落库、不应用任何变更）。"""
    return await _run_resolver(db, event_type, source_ref, payload, apply=False)


async def _run_resolver(db: AsyncSession, event_type: str, source_ref: str,
                        payload: dict | None, apply: bool) -> list[dict]:
    resolver = _RESOLVERS.get(event_type)
    if resolver is None:
        return []
    try:
        return await resolver(db, source_ref, payload or {}, apply)
    except (ValueError, TypeError):
        return []


async def execute_event(db: AsyncSession, event_type: str, source_ref: str,
                        payload: dict | None = None) -> dict | None:
    """执行传播：解析（dry-run 先行）→ 应用 update 动作 → 事件入存证链落库。

    事件类型未知或源对象不存在（空闭包）返回 None，不产生事件。
    """
    affected = await _run_resolver(db, event_type, source_ref, payload, apply=False)
    if not affected:
        return None
    affected = await _run_resolver(db, event_type, source_ref, payload, apply=True)

    event = PropagationEvent(
        id=str(uuid.uuid4()), event_type=event_type,
        source_object=f"{event_type.split('.')[0]}:{source_ref}",
        payload=json.dumps(payload or {}, ensure_ascii=False),
        affected=json.dumps(affected, ensure_ascii=False, default=str),
        affected_count=len(affected), status="executed",
    )
    # 存证链：sha256(prev_hash + 本事件摘要)
    last = (await db.execute(
        select(PropagationEvent)
        .where(PropagationEvent.event_hash.isnot(None))
        .order_by(PropagationEvent.created_at.desc())
        .limit(1))).scalar_one_or_none()
    event.prev_hash = last.event_hash if last else "0" * 64
    digest = json.dumps({
        "id": event.id, "event_type": event.event_type,
        "source_object": event.source_object, "payload": event.payload,
        "affected": event.affected, "affected_count": event.affected_count,
        "created_at": event.created_at.isoformat() if event.created_at else
        datetime.now(UTC).isoformat(),
    }, ensure_ascii=False, sort_keys=True)
    event.event_hash = hashlib.sha256(
        (event.prev_hash + hashlib.sha256(digest.encode()).hexdigest()).encode()
    ).hexdigest()

    db.add(event)
    await db.commit()
    return _event_dict(event)


def _event_dict(e: PropagationEvent) -> dict:
    return {
        "id": e.id, "event_type": e.event_type, "source_object": e.source_object,
        "payload": json.loads(e.payload or "{}"),
        "affected": json.loads(e.affected or "[]"),
        "affected_count": e.affected_count, "status": e.status,
        "prev_hash": e.prev_hash, "event_hash": e.event_hash,
        "created_at": e.created_at.isoformat() if e.created_at else None,
    }


def event_to_dict(e: PropagationEvent) -> dict:
    return _event_dict(e)


def verify_chain(events: list[PropagationEvent]) -> bool:
    """存证链连续性校验（测试与审计用）。"""
    prev = "0" * 64
    for e in sorted(events, key=lambda x: x.created_at):
        if e.prev_hash != prev:
            return False
        if not e.event_hash:
            return False
        prev = e.event_hash
    return True
