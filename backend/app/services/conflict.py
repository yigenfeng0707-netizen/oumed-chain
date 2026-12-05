"""治理冲突裁定服务（P3-4 · 对标 FDP 数据治理：重复/矛盾检测 + 监管仲裁工作流）。

冲突来源（确定性规则，无 LLM，检测只读）：
- duplicate：同一原文指纹（source_note_hash）被重复治理登记 → 重复资产；
- contradiction：同一患者跨院治理结果的稳定属性矛盾（如性别 男/女）。
  比对哪些属性由可演化规则 conflict.contradiction_attributes 决定（P2）：
  规则表无 active 版本时用代码默认值 ["sex"]，与规则表引入前行为一致。

仲裁工作流（监管角色）：
- open → keep_a / keep_b（落选治理产物 status=withdrawn）或 dismiss（仅结案）；
- 仲裁动作经传播事件链留痕（propagation_events，事件类型 conflict.adjudicated，
  affected 闭包 = 被撤下的治理产物），冲突台账行只更新状态不改登记哈希——
  台账链（登记）与传播链（仲裁）双链分别可验证。
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import GovernanceConflict, GovernedRecord
from app.services import rule_evolution
from app.services.ontology import propagation

logger = logging.getLogger(__name__)

# 仲裁动作（与路由层 AdjudicateRequest 校验同口径）
ADJUDICATION_ACTIONS = ("keep_a", "keep_b", "dismiss")

# 检测只看有效治理产物（withdrawn = 已被仲裁撤下，不再参与冲突）
_ACTIVE_STATUSES = ("ready", "referenced")

# 矛盾检测属性规则（可演化；默认值见 rule_evolution.RULE_CATALOG）
_CONTRADICTION_RULE = "conflict.contradiction_attributes"

# 属性中文名（人读描述用）
ATTRIBUTE_LABELS = {"sex": "性别", "age": "年龄", "blood_type": "血型"}


def _snapshot(rec: GovernedRecord) -> dict:
    """治理产物冲突快照（不含原文/PHI，与 governed_records 同口径）。"""
    s = rec.structured_json
    patient = s.get("patient") or {}
    return {
        "record_id": rec.id,
        "user_id": rec.user_id,
        "engine": rec.engine,
        "entity_count": rec.entity_count,
        "sex": patient.get("sex"),
        "age": patient.get("age"),
        "diagnoses": (s.get("diagnoses") or [])[:5],
        "created_at": rec.created_at.isoformat() if rec.created_at else None,
    }


# ---------------- 冲突检测（只读，返回未落库的冲突草稿） ----------------

async def _active_records(db: AsyncSession) -> list[GovernedRecord]:
    return (await db.execute(
        select(GovernedRecord)
        .where(GovernedRecord.status.in_(_ACTIVE_STATUSES))
        .order_by(GovernedRecord.created_at.asc()))).scalars().all()


async def detect_duplicates(db: AsyncSession) -> list[dict]:
    """同一原文指纹被登记 ≥2 次 → 重复资产冲突（一组一条）。"""
    rows = await _active_records(db)
    groups: dict[str, list[GovernedRecord]] = {}
    for r in rows:
        groups.setdefault(r.source_note_hash, []).append(r)

    drafts = []
    for note_hash, recs in groups.items():
        if len(recs) < 2:
            continue
        drafts.append({
            "conflict_type": "duplicate",
            "subject_type": "governed_record",
            "subject_key": note_hash,
            "payload_a": _snapshot(recs[0]),
            "payload_b": _snapshot(recs[1]),
            "detail": f"同一原文指纹被登记 {len(recs)} 次（保留最早一条为宜）",
        })
    return drafts


def contradictions_in_rows(rows: list[GovernedRecord], attributes: list[str]) -> list[dict]:
    """同一患者治理结果的稳定属性矛盾（纯函数：检测、回放判卷、传播闭包共用）。

    每个发现 = 一对（患者, 属性）：该患者有效治理结果里该属性出现 ≥2 个不同取值。
    rows 需按登记时间升序（冲突双方取最早两条）。
    """
    by_user: dict[str, list[GovernedRecord]] = {}
    for r in rows:
        if r.user_id:
            by_user.setdefault(r.user_id, []).append(r)

    found = []
    for user_id, recs in by_user.items():
        for attr in attributes:
            seen: dict[str, GovernedRecord] = {}
            for r in recs:
                value = (r.structured_json.get("patient") or {}).get(attr)
                if value and str(value) not in seen:
                    seen[str(value)] = r
            if len(seen) < 2:
                continue
            value_a, value_b = list(seen)[:2]
            found.append({
                "user_id": user_id, "attribute": attr, "values": [value_a, value_b],
                "conflict_type": "contradiction",
                "subject_type": "patient_attribute",
                "subject_key": f"user:{user_id}:{attr}",
                "payload_a": _snapshot(seen[value_a]),
                "payload_b": _snapshot(seen[value_b]),
                "detail": (f"用户 {user_id} 的{ATTRIBUTE_LABELS.get(attr, attr)}"
                           f"在不同治理结果中矛盾：{value_a} vs {value_b}"),
            })
    return found


async def detect_contradictions(db: AsyncSession, attributes: list[str] | None = None) -> list[dict]:
    """同一患者跨院治理结果的稳定属性矛盾 → 每（患者, 属性）一条。

    attributes 缺省取规则目录默认值；调用方传规则表 active 参数即热生效。
    """
    if attributes is None:
        attributes = rule_evolution.default_params(_CONTRADICTION_RULE)["attributes"]
    return contradictions_in_rows(await _active_records(db), list(attributes))


async def dry_run(db: AsyncSession, attributes: list[str] | None = None) -> list[dict]:
    """全部检测规则的只读预演（不登记）——规则回放与传播闭包用。"""
    return await detect_duplicates(db) + await detect_contradictions(db, attributes)


async def count_governed_records(db: AsyncSession) -> int:
    return int((await db.execute(
        select(func.count()).select_from(GovernedRecord)
        .where(GovernedRecord.status.in_(_ACTIVE_STATUSES)))).scalar() or 0)


def _conflict_digest(c: GovernanceConflict) -> str:
    return json.dumps({
        "id": c.id, "conflict_type": c.conflict_type,
        "subject_type": c.subject_type, "subject_key": c.subject_key,
        "payload_a": c.payload_a, "payload_b": c.payload_b,
        "detail": c.detail,
        "created_at": c.created_at.isoformat() if c.created_at else
        datetime.now(UTC).isoformat(),
    }, ensure_ascii=False, sort_keys=True)


async def run_detection(db: AsyncSession) -> dict:
    """跑全部检测规则 → 去重（同 type+subject_key 不重复登记）→ 入台账存证链。

    矛盾检测属性取规则表 active 版本（无则代码默认值）——规则演化上线后
    下一次检测即按新属性比对（热生效）。
    """
    attributes = rule_evolution.params(
        await rule_evolution.active_params(db), _CONTRADICTION_RULE)["attributes"]
    drafts = await detect_duplicates(db) + await detect_contradictions(db, attributes)

    existing = (await db.execute(select(GovernanceConflict))).scalars().all()
    seen_keys = {(c.conflict_type, c.subject_key) for c in existing}

    last = (await db.execute(
        select(GovernanceConflict)
        .where(GovernanceConflict.event_hash.isnot(None))
        .order_by(GovernanceConflict.created_at.desc())
        .limit(1))).scalar_one_or_none()
    prev = last.event_hash if last else "0" * 64

    created = 0
    for d in drafts:
        key = (d["conflict_type"], d["subject_key"])
        if key in seen_keys:
            continue
        seen_keys.add(key)
        c = GovernanceConflict(
            id=str(uuid.uuid4()), conflict_type=d["conflict_type"],
            subject_type=d["subject_type"], subject_key=d["subject_key"],
            payload_a=json.dumps(d["payload_a"], ensure_ascii=False),
            payload_b=json.dumps(d["payload_b"], ensure_ascii=False),
            detail=d["detail"], status="open",
            prev_hash=prev,
        )
        c.event_hash = hashlib.sha256(
            (c.prev_hash + hashlib.sha256(
                _conflict_digest(c).encode()).hexdigest()).encode()).hexdigest()
        prev = c.event_hash
        db.add(c)
        created += 1
    await db.commit()

    return {
        "rules": ["duplicate", "contradiction"],
        "existing_conflicts": len(existing),
        "duplicates": sum(1 for d in drafts if d["conflict_type"] == "duplicate"),
        "contradictions": sum(1 for d in drafts if d["conflict_type"] == "contradiction"),
        "new_conflicts": created,
    }


# ---------------- 仲裁工作流 ----------------

async def _resolve_conflict_adjudicated(db: AsyncSession, ref: str,
                                        payload: dict, apply: bool) -> list[dict]:
    """传播事件解析器：conflict.adjudicated → 受影响对象闭包（落选治理产物撤下）。"""
    conflict = await db.get(GovernanceConflict, ref)
    if conflict is None:
        return []
    action = payload.get("action")
    if action not in ADJUDICATION_ACTIONS:
        return []
    if action == "dismiss":
        return [{"object": "governance_conflict", "id": ref, "action": "dismiss"}]

    loser = conflict.payload_b_json if action == "keep_a" else conflict.payload_a_json
    loser_id = loser.get("record_id")
    if not loser_id:
        return []
    rec = await db.get(GovernedRecord, loser_id)
    if rec is None or rec.status == "withdrawn":
        return []
    affected = [{"object": "governed_record", "id": loser_id, "action": "withdraw",
                 "reason": f"conflict:{ref}", "prev_status": rec.status}]
    if apply:
        rec.status = "withdrawn"
    return affected


# 注册进传播事件注册表（propagation 不反向依赖本模块，避免循环导入）
propagation._RESOLVERS["conflict.adjudicated"] = _resolve_conflict_adjudicated


async def adjudicate(db: AsyncSession, conflict_id: str, action: str,
                     note: str, adjudicator_id: str) -> dict:
    """监管仲裁：dry-run 闭包先行 → 应用 → 传播事件入链 → 台账结案。

    抛 ValueError：conflict_not_found / conflict_not_open / invalid_action /
    empty_closure（无受影响对象，如落选产物已被撤下）。
    """
    if action not in ADJUDICATION_ACTIONS:
        raise ValueError("invalid_action")
    conflict = await db.get(GovernanceConflict, conflict_id)
    if conflict is None:
        raise ValueError("conflict_not_found")
    if conflict.status != "open":
        raise ValueError("conflict_not_open")

    affected = await propagation._run_resolver(
        db, "conflict.adjudicated", conflict_id,
        {"action": action, "note": note}, apply=False)
    if not affected:
        raise ValueError("empty_closure")

    event = await propagation.execute_event(
        db, "conflict.adjudicated", conflict_id,
        {"action": action, "note": note, "adjudicator": adjudicator_id})

    conflict.status = "adjudicated" if action in ("keep_a", "keep_b") else "dismissed"
    conflict.resolution = json.dumps({
        "action": action, "note": note,
        "adjudication_event_id": event["id"] if event else None,
        "affected": affected,
    }, ensure_ascii=False)
    conflict.adjudicator_id = adjudicator_id
    conflict.adjudicated_at = datetime.now(UTC)
    await db.commit()
    return conflict_to_dict(conflict)


# ---------------- 查询与校验 ----------------

def conflict_to_dict(c: GovernanceConflict) -> dict:
    return {
        "id": c.id, "conflict_type": c.conflict_type,
        "subject_type": c.subject_type, "subject_key": c.subject_key,
        "payload_a": c.payload_a_json, "payload_b": c.payload_b_json,
        "detail": c.detail, "status": c.status,
        "resolution": json.loads(c.resolution or "{}"),
        "adjudicator_id": c.adjudicator_id,
        "adjudicated_at": c.adjudicated_at.isoformat() if c.adjudicated_at else None,
        "prev_hash": c.prev_hash, "event_hash": c.event_hash,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


def verify_chain(conflicts: list[GovernanceConflict]) -> bool:
    """台账登记链连续性校验（测试与审计用，与 propagation.verify_chain 同款）。"""
    prev = "0" * 64
    for c in sorted(conflicts, key=lambda x: x.created_at):
        if c.prev_hash != prev:
            return False
        if not c.event_hash:
            return False
        prev = c.event_hash
    return True


async def conflict_stats(db: AsyncSession) -> dict:
    conflicts = (await db.execute(select(GovernanceConflict))).scalars().all()
    by_status: dict[str, int] = {}
    by_type: dict[str, int] = {}
    for c in conflicts:
        by_status[c.status] = by_status.get(c.status, 0) + 1
        by_type[c.conflict_type] = by_type.get(c.conflict_type, 0) + 1
    adjudications = (await db.execute(
        select(func.count()).select_from(propagation.PropagationEvent)
        .where(propagation.PropagationEvent.event_type == "conflict.adjudicated"))).scalar()
    return {
        "total": len(conflicts),
        "by_status": by_status,
        "by_type": by_type,
        "adjudication_events": int(adjudications or 0),
        "chain_valid": verify_chain(conflicts),
    }
