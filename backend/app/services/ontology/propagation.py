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
    HpcvEndoscopy,
    HpcvFollowUp,
    HpcvLabel,
    HpcvResident,
    HpcvScreeningVisit,
    HpcvTreatment,
    ImagingRecord,
    MedicalRecord,
    MedicationRecord,
    PaymentOrder,
    PropagationEvent,
    User,
)
from app.services.ontology.relations import CDM_RELATIONS, relation_keys
from app.services.ontology.schema import CDM_OBJECTS

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ActionSpec:
    """传播动作目录项（Spec §5.3）：key 为 affected[].action 的合法取值。"""

    key: str
    label: str
    description: str
    requires_review: bool


ACTIONS: list[ActionSpec] = [
    ActionSpec("update", "实际变更", "引擎直接落库（applied=true）", False),
    ActionSpec("flag_review", "标记复核", "记录受影响对象，由人工/下游流程处理", True),
    ActionSpec("notify", "通知留痕", "记录通知，不改业务数据", False),
]
ACTION_KEYS: frozenset[str] = frozenset(a.key for a in ACTIONS)


def actions_catalog() -> list[dict]:
    """动作目录 API 载荷（GET /api/ontology/actions）。"""
    return [{"key": a.key, "label": a.label,
             "description": a.description, "requires_review": a.requires_review}
            for a in ACTIONS]


# 目录规则事件 → 规范 CDM 源对象 key（Spec §5.2 / §5.3；10 条目录规则一一对应）。
# 说明：旧实现用 event_type.split(".")[0] 作为前缀，导致 product → product: 而
# CDM key 实为 data_product、cohort → cohort: 而 CDM key 实为 cohort_resident；
# 本表为目录规则事件生成规范的 `canonical_key:source_ref`。
# 动态注册 resolver 的事件（conflict.adjudicated / triage.reviewed / rule.* 等）
# 不在此表内，沿用既有 `prefix:source_ref` 逻辑，避免打断既有业务流程。
EVENT_SOURCE_OBJECT: dict[str, str] = {
    "encounter.cancelled": "encounter",
    "patient.transferred": "patient",
    "authorization.revoked": "authorization",
    "product.delisted": "data_product",
    "cohort.merged": "cohort_resident",
    "cohort.consent_withdrawn": "cohort_resident",
    "screening.positive": "screening_visit",
    "endoscopy.graded": "endoscopy_exam",
    "label.certified": "cohort_label",
    "treatment.completed": "eradication_treatment",
}


@dataclass(frozen=True)
class PropagationRule:
    event_type: str
    source_object: str
    label: str
    description: str
    relations: tuple[str, ...] = ()  # 传播所沿的 CDM 关系边 key（Spec §5.2）
    actions: tuple[str, ...] = ()    # 规则可产生的动作 key（⊆ ACTIONS）


PROPAGATION_RULES: list[PropagationRule] = [
    PropagationRule(
        "encounter.cancelled", "encounter", "就诊取消",
        "取消就诊 → 派生诊断复核 + 同日用药/检查复核 + 相关授权重确认",
        relations=("encounter_condition", "patient_medication", "patient_eeg",
                   "patient_imaging", "patient_authorization"),
        actions=("flag_review", "notify"),
    ),
    PropagationRule(
        "patient.transferred", "patient", "患者转院",
        "转院 → 归属医院更新 + 全部授权复核 + 目标医院节点提示",
        relations=("patient_authorization", "patient_encounter", "hospital_node"),
        actions=("update", "flag_review", "notify"),
    ),
    PropagationRule(
        "authorization.revoked", "authorization", "授权撤销",
        "撤销授权 → 同数据域其他授权连带复核 + 患者可见性通知",
        relations=("patient_authorization",),
        actions=("notify", "flag_review"),
    ),
    PropagationRule(
        "product.delisted", "data_product", "产品下架",
        "下架产品 → 状态更新 + 已成交交易复核 + 关联支付通知",
        relations=("product_transaction", "transaction_payment"),
        actions=("update", "flag_review", "notify"),
    ),
    PropagationRule(
        "cohort.merged", "cohort_resident", "队列主索引合并",
        "R1-R4 合并 → 队列居民主索引更新（合并日志留痕，检测记录全量保留）",
        relations=(),
        actions=("update",),
    ),
    PropagationRule(
        "cohort.consent_withdrawn", "cohort_resident", "队列授权撤回",
        "四项授权撤回 → 15 日内全链路生效，按版本化语义自下一版本起移除其记录",
        relations=("cohort_resident_cohort",),
        actions=("update", "notify", "flag_review"),
    ),
    # ------------------------------------------------------------------
    # WP3 新增 HPCV 专病传播规则（Spec §5.2 表格 7–10，均按真实桥键）
    # 约束：仅使用 flag_review/notify，不改临床核心值。
    # ------------------------------------------------------------------
    PropagationRule(
        "screening.positive", "screening_visit", "筛查阳性",
        "筛查阳性 → 标记复核并通知所属居民（筛查与内镜/随访无直接桥键）",
        relations=("cohort_resident_screening_visit",),
        actions=("flag_review", "notify"),
    ),
    PropagationRule(
        "endoscopy.graded", "endoscopy_exam", "内镜分级",
        "内镜分级 → 同居民内镜分级标注待复核 + 经 referral_no 关联的随访标记复核（存在则加）",
        relations=("endoscopy_label", "followup_endoscopy"),
        actions=("flag_review",),
    ),
    PropagationRule(
        "label.certified", "cohort_label", "标注认证",
        "标注认证 → ADS 导出标记复核 + 居民通知 + 关联内镜通知",
        relations=("cohort_label_ads", "cohort_resident_label", "endoscopy_label"),
        actions=("flag_review", "notify"),
    ),
    PropagationRule(
        "treatment.completed", "eradication_treatment", "根除治疗完成",
        "根除治疗完成 → 标记复核并通知所属居民（治疗复查与筛查无可靠桥键，不直接圈筛查记录）",
        relations=("cohort_resident_treatment",),
        actions=("flag_review", "notify"),
    ),
]


def rules_catalog() -> list[dict]:
    return [{"event_type": r.event_type, "source_object": r.source_object,
             "label": r.label, "description": r.description,
             "relations": list(r.relations), "actions": list(r.actions)}
            for r in PROPAGATION_RULES]


def _validate_rules() -> None:
    """导入期静态校验：规则引用的对象/关系/动作必须全部合法（防误改）。"""
    keys = set(relation_keys())
    rel_by_key = {r.key: r for r in CDM_RELATIONS}
    for r in PROPAGATION_RULES:
        if r.source_object not in CDM_OBJECTS:
            raise ValueError(f"传播规则 {r.event_type} 的源对象不存在：{r.source_object}")
        mapped = EVENT_SOURCE_OBJECT.get(r.event_type)
        if mapped != r.source_object:
            raise ValueError(
                f"传播规则 {r.event_type} 源对象 {r.source_object} 与 EVENT_SOURCE_OBJECT 不一致：{mapped}")
        bad_rel = [k for k in r.relations if k not in keys]
        if bad_rel:
            raise ValueError(f"传播规则 {r.event_type} 引用了未定义关系：{bad_rel}")
        if r.relations:
            touched = any(
                rel_by_key[k].source == r.source_object or rel_by_key[k].target == r.source_object
                for k in r.relations)
            if not touched:
                raise ValueError(
                    f"传播规则 {r.event_type} 的关系 {r.relations} 均不与源对象 {r.source_object} 直接相连")
        bad_act = [a for a in r.actions if a not in ACTION_KEYS]
        if bad_act:
            raise ValueError(f"传播规则 {r.event_type} 引用了未定义动作：{bad_act}")


for _k in EVENT_SOURCE_OBJECT.values():
    if _k not in CDM_OBJECTS:
        raise ValueError(f"EVENT_SOURCE_OBJECT 含未定义 CDM 对象：{_k}")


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


async def _resolve_screening_positive(db: AsyncSession, ref: str) -> list[dict]:
    """筛查阳性：回指所属队列居民标记复核并通知（无直接内镜/随访桥键）。"""
    visit = await db.get(HpcvScreeningVisit, ref)
    if visit is None:
        return []
    rid = visit.resident_id
    return [
        _affected("cohort_resident", rid, "flag_review",
                  f"筛查 #{visit.id} 阳性 → 所属居民需复核；"
                  "筛查与内镜/随访无直接桥键（不直接圈内镜/随访）"),
        _affected("cohort_resident", rid, "notify",
                  f"筛查 #{visit.id} 阳性 → 通知所属居民（无直接桥键）"),
    ]


async def _resolve_endoscopy_graded(db: AsyncSession, ref: str) -> list[dict]:
    """内镜分级：同居民内镜分级标注待复核；经 referral_no 关联的随访标记复核。"""
    endo = await db.get(HpcvEndoscopy, ref)
    if endo is None:
        return []
    out: list[dict] = []
    labels = (await db.execute(
        select(HpcvLabel).where(
            HpcvLabel.resident_id == endo.resident_id,
            HpcvLabel.label_type == "内镜分级"))).scalars().all()
    for lab in labels:
        out.append(_affected(
            "cohort_label", lab.id, "flag_review",
            f"内镜 #{endo.id} 分级（{endo.endo_class}）→ 同居民内镜分级标注待复核/待认证"))
    referral_no = (endo.referral_no or "").strip()
    if referral_no:
        followups = (await db.execute(
            select(HpcvFollowUp).where(
                HpcvFollowUp.referral_no == referral_no,
                HpcvFollowUp.resident_id == endo.resident_id))).scalars().all()
        for fu in followups:
            out.append(_affected(
                "referral_followup", fu.id, "flag_review",
                f"内镜 #{endo.id} 分级 → 经转诊单号 {referral_no} 关联的随访待复核"))
    return out


async def _resolve_label_certified(db: AsyncSession, ref: str) -> list[dict]:
    """标注认证：ADS 导出档案标记复核、居民通知、关联内镜通知（内镜分级）。"""
    label = await db.get(HpcvLabel, ref)
    if label is None:
        return []
    rid = label.resident_id
    out: list[dict] = []
    if await db.get(HpcvCohortRecord, rid) is not None:
        out.append(_affected(
            "hpcv_cohort", rid, "flag_review",
            f"标注 #{label.id}（{label.label_type}）已认证 → ADS 导出档案待复核"))
    if await db.get(HpcvResident, rid) is not None:
        out.append(_affected(
            "cohort_resident", rid, "notify",
            f"标注 #{label.id}（{label.label_type}）已认证 → 通知所属居民"))
    if label.label_type == "内镜分级":
        endos = (await db.execute(
            select(HpcvEndoscopy).where(
                HpcvEndoscopy.resident_id == rid))).scalars().all()
        for e in endos:
            out.append(_affected(
                "endoscopy_exam", e.id, "notify",
                f"内镜分级标注 #{label.id} 已认证 → 通知关联内镜"))
    return out


async def _resolve_treatment_completed(db: AsyncSession, ref: str) -> list[dict]:
    """根除治疗完成：所属居民标记复核并通知（治疗复查与筛查无可靠桥键）。"""
    treatment = await db.get(HpcvTreatment, ref)
    if treatment is None:
        return []
    rid = treatment.resident_id
    return [
        _affected("cohort_resident", rid, "flag_review",
                  f"根除治疗 #{treatment.id} 完成 → 所属居民需复核；"
                  "治疗复查与筛查无可靠桥键（不直接圈筛查记录）"),
        _affected("cohort_resident", rid, "notify",
                  f"根除治疗 #{treatment.id} 完成 → 通知所属居民（不直接圈筛查记录）"),
    ]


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
    # WP3 新增 4 条 HPCV 规则 resolver（均只读解析，不改临床核心字段）
    "screening.positive": lambda db, ref, payload, apply:
        _resolve_screening_positive(db, str(ref)),
    "endoscopy.graded": lambda db, ref, payload, apply:
        _resolve_endoscopy_graded(db, str(ref)),
    "label.certified": lambda db, ref, payload, apply:
        _resolve_label_certified(db, str(ref)),
    "treatment.completed": lambda db, ref, payload, apply:
        _resolve_treatment_completed(db, str(ref)),
}
# 导入期校验（关系/对象/动作/规范源对象全部合法，防配置漂移）
_validate_rules()


def canonical_source_object(event_type: str, source_ref: str) -> str:
    """生成事件 source_object。

    - 目录规则事件（EVENT_SOURCE_OBJECT 命中）：`canonical_key:source_ref`，
      前缀严格为 CDM 对象 key（写入前调用方已断言 key ∈ CDM_OBJECTS）；
    - 动态注册 resolver 事件（conflict/triage/rule 等）：沿用既有
      `prefix:source_ref`，其前缀不是 CDM key，不以 CDM 约束拦截。
    """
    canonical = EVENT_SOURCE_OBJECT.get(event_type)
    if canonical is not None:
        if canonical not in CDM_OBJECTS:
            raise ValueError(f"目录规则 {event_type} 的规范源对象未定义：{canonical}")
        return f"{canonical}:{source_ref}"
    return f"{event_type.split('.')[0]}:{source_ref}"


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
    目录规则事件（EVENT_SOURCE_OBJECT）写入前断言规范 key ∈ CDM_OBJECTS；
    动态注册 resolver 的事件沿用旧 `prefix:ref` 前缀，不因 CDM 校验失败。
    """
    source_object = canonical_source_object(event_type, source_ref)
    affected = await _run_resolver(db, event_type, source_ref, payload, apply=False)
    if not affected:
        return None
    affected = await _run_resolver(db, event_type, source_ref, payload, apply=True)
    if not affected:
        return None

    event = PropagationEvent(
        id=str(uuid.uuid4()), event_type=event_type,
        source_object=source_object,
        payload=json.dumps(payload or {}, ensure_ascii=False),
        affected=json.dumps(affected, ensure_ascii=False, default=str),
        affected_count=len(affected), status="executed",
    )
    # 存证链：sha256(prev_hash + 本事件摘要)
    # 迭代二·C1：链序由 seq 单调序决定（hash_chain 统一取号，并发安全）
    from app.services import hash_chain

    digest = json.dumps({
        "id": event.id, "event_type": event.event_type,
        "source_object": event.source_object, "payload": event.payload,
        "affected": event.affected, "affected_count": event.affected_count,
        "created_at": event.created_at.isoformat() if event.created_at else
        datetime.now(UTC).isoformat(),
    }, ensure_ascii=False, sort_keys=True)
    await hash_chain.append_to_chain(
        db, event, hashlib.sha256(digest.encode()).hexdigest())

    db.add(event)
    await db.commit()
    return _event_dict(event)


def _source_cdm(e: PropagationEvent) -> bool:
    """事件源对象前缀是否为合法 CDM 对象 key（动态 resolver 事件为 False）。"""
    prefix = str(e.source_object or "").split(":", 1)[0]
    return prefix in CDM_OBJECTS


def _event_dict(e: PropagationEvent) -> dict:
    return {
        "id": e.id, "event_type": e.event_type, "source_object": e.source_object,
        "source_cdm": _source_cdm(e),
        "payload": json.loads(e.payload or "{}"),
        "affected": json.loads(e.affected or "[]"),
        "affected_count": e.affected_count, "status": e.status,
        "prev_hash": e.prev_hash, "event_hash": e.event_hash,
        "created_at": e.created_at.isoformat() if e.created_at else None,
    }


def event_to_dict(e: PropagationEvent) -> dict:
    return _event_dict(e)


def _chain_sort_key(e: PropagationEvent) -> tuple:
    """验链统一排序键：`(seq if seq is not None else -1, created_at, id)`。

    无 seq 的旧事件（None）排在最前（-1），避免把 seq=1 的旧事件排到无 seq
    事件之后而误报断链；created_at 统一按 UTC 去除时区后比较，避免
    naive/aware 混排抛 TypeError；同刻用 id 作稳定次序。
    """
    seq = getattr(e, "seq", None)
    seq_key = seq if seq is not None else -1
    ts = getattr(e, "created_at", None)
    if ts is not None and ts.tzinfo is not None:
        ts = ts.astimezone(UTC).replace(tzinfo=None)
    return (seq_key, ts or datetime.min, str(getattr(e, "id", "")))


def _is_sha256_hex(value: object) -> bool:
    if not isinstance(value, str) or len(value) != 64:
        return False
    return all(ch in "0123456789abcdef" for ch in value)


def verify_chain_report(events: list[PropagationEvent]) -> dict:
    """存证链连续性校验报告 `{valid, count, broken_at}`（Spec §4.6.4 / §5.2）。

    - 排序键统一为 `(seq if seq is not None else -1, created_at, id)`；
    - 首条 prev_hash 必须为创世前驱（64 个 0）；
    - 任一行 prev_hash 与前一行 event_hash 不一致、event_hash 缺失或非 64 位
      小写十六进制 → `valid=False`，`broken_at` 为该行事件 id
      （首条不匹配时即第一条 id）。
    """
    ordered = sorted(events, key=_chain_sort_key)
    prev = "0" * 64
    for e in ordered:
        prev_hash = getattr(e, "prev_hash", None)
        event_hash = getattr(e, "event_hash", None)
        if prev_hash != prev or not _is_sha256_hex(event_hash):
            return {"valid": False, "count": len(ordered),
                    "broken_at": getattr(e, "id", None)}
        prev = event_hash
    return {"valid": True, "count": len(ordered), "broken_at": None}


def verify_chain(events: list[PropagationEvent]) -> bool:
    """存证链连续性校验（保留原签名与 bool 返回；测试与审计用）。"""
    return verify_chain_report(events)["valid"]
