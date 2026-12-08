"""置信度分流服务（P1 · 对标 SAGEAgent 不确定性驱动的决策与人工在环）。

智能体结论不再「同等对待」：每条结论带 confidence（0-1），低于分流阈值
（可演化规则 triage.confidence_threshold，默认 0.60）进入人工复核队列，
不低于则自动通过但留痕。

置信度口径 =「补齐信息后结论不被改写」的估计。它是规则校准的启发式，
不是经临床验证的校准概率——对外引用须同步这句限定。依据类别：
- presence             结论基于在场证据（诊断/用药/就诊次数），补数据不会推翻；
- pattern              结论基于观测到的时序模式（购药间隔），他院记录可能弱化；
- absence              结论基于数据缺失（超期未购/近期无就诊）——他院就诊、
                       外购药补齐后即改写，置信低；
- model                模型自报（泛癌真模型：按就诊序列支撑度与年龄推断偏差折算）；
- population_baseline  人群基线（队列占比），不是个体结论，置信最低。

confidence / basis / confidence_reason 由各引擎在产出结论时标注
（health_engine 预警、cancer 引擎风险行）；本服务只做分流、留痕与复核：
- 幂等键 (source, subject_ref, conclusion_key)；人群级结论 subject_ref 为空；
- 状态只自动向「更需要人工关注」迁移（auto → pending），离开 pending 须经复核；
- 复核 approved / rejected 为终态：同一结论再次出现只累计次数，不重新入队；
- 复核动作经传播事件链留痕（triage.reviewed）+ 复核存证链，两链分别可验证。
分流只标注不拦截：低置信结论照常下发，接口回注 triage_status 供前端提示。
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import TriageItem
from app.services import rule_evolution
from app.services.ontology import propagation

logger = logging.getLogger(__name__)

SOURCES = ("cancer", "health_alert", "hpcv")
BASES = ("presence", "pattern", "absence", "model", "population_baseline")
BASE_LABELS = {
    "presence": "在场证据", "pattern": "时序模式", "absence": "数据缺失",
    "model": "模型自报", "population_baseline": "人群基线",
}
REVIEW_ACTIONS = ("approve", "reject")
# 复核动作 → 台账终态
REVIEW_OUTCOME = {"approve": "approved", "reject": "rejected"}

# 分流阈值规则（可演化；默认值见 rule_evolution.RULE_CATALOG）
_THRESHOLD_RULE = "triage.confidence_threshold"

# 结论列密文需落在 String(500) 内：明文上限 80 个字符
CONCLUSION_MAX_LEN = 80


def decide(confidence: float, threshold: float) -> str:
    """分流判定：confidence ≥ threshold → auto，否则 pending（边界取 ≥）。"""
    return "auto" if float(confidence) >= float(threshold) else "pending"


async def _threshold(db: AsyncSession, rules: dict | None) -> float:
    """生效分流阈值：rules 缺省时读规则表 active 版本（无则代码默认值）。"""
    if rules is None:
        rules = await rule_evolution.active_params(db)
    return rule_evolution.params(rules, _THRESHOLD_RULE)["threshold"]


# ---------------- 结论草稿（各引擎的标注 → 台账行） ----------------

def drafts_from_health_alerts(alerts: list[dict], *, subject_ref: str,
                              hospital_id: int | None = None) -> list[dict]:
    """health_engine 规则预警 → 分流草稿。

    只收带置信度标注的结论（triage_key + confidence）；EEG 预警、档案完整性
    提醒等未标注项不入台账。
    """
    out = []
    for a in alerts:
        key = a.get("triage_key")
        if not key or a.get("confidence") is None:
            continue
        out.append({
            "source": "health_alert", "subject_ref": subject_ref, "hospital_id": hospital_id,
            "conclusion_key": str(key)[:120],
            "conclusion": str(a.get("title", ""))[:CONCLUSION_MAX_LEN],
            "confidence": float(a["confidence"]),
            "basis": a.get("basis", ""),
            "reason": str(a.get("confidence_reason", ""))[:400],
        })
    return out


def drafts_from_cancer(report: dict, *, subject_ref: str,
                       hospital_id: int | None = None) -> list[dict]:
    """泛癌风险报告 → 分流草稿：每个时相（即时/未来）只取首位风险。

    队列回退形态（未加载真模型权重）给出的是人群占比基线而非个体结论：
    subject_ref 置空，同一癌种全平台共用一条，由平台侧复核。
    """
    out = []
    is_baseline = report.get("engine") == "cohort_fallback"
    for horizon, horizon_label in (("concurrent", "即时"), ("future", "未来")):
        rows = (report.get("risks") or {}).get(horizon) or []
        if not rows or rows[0].get("confidence") is None:
            continue
        top = rows[0]
        name = top.get("cancer_zh") or top.get("cancer")
        if is_baseline:
            key, subject = f"baseline:{top['cancer']}", ""
            conclusion = f"{name} 队列人群占比 {top.get('prob', 0):.1%}（人群基线，非个体风险）"
        else:
            key, subject = f"{top['cancer']}:{horizon}", subject_ref
            conclusion = f"{name}{horizon_label}风险 {top.get('prob', 0):.1%}（{top.get('level', '')}）"
        out.append({
            "source": "cancer", "subject_ref": subject,
            "hospital_id": None if is_baseline else hospital_id,
            "conclusion_key": key, "conclusion": conclusion[:CONCLUSION_MAX_LEN],
            "confidence": float(top["confidence"]),
            "basis": top.get("basis", ""), "reason": str(top.get("confidence_reason", ""))[:400],
        })
    return out


def drafts_from_hpcv(labels: list[dict]) -> list[dict]:
    """HPCV 队列标注 → 分流草稿（「双标一裁」的平台落地）。

    只收需人工关注项（C 类规则预标直通，不入队列）：
    - A 类（病理阳性 / 内镜 E5 / 规则冲突）与双标分歧 → confidence 0.50（pattern：
      多源结果不一致的模式），进人工复核队列，复核=仲裁；
    - S4 灰区待复检 → confidence 0.55（absence：复检缺失，补齐复检结果即改写），
      复检决策对象。
    """
    out = []
    for r in labels:
        if r.get("label_class") == "A" or r.get("disagree"):
            out.append({
                "source": "hpcv", "subject_ref": r.get("resident_id", ""),
                "conclusion_key": f"hpcv_{r.get('label_type', 'label')}:{r.get('label_id', '')}",
                "conclusion": f"{r.get('label_type', '')}标注 {r.get('label_value', '')}"
                              f"（{'分歧待仲裁' if r.get('disagree') else 'A 类高风险'}）",
                "confidence": 0.50, "basis": "pattern",
                "reason": "标注分层 A 类（病理阳性/E5/规则冲突）或双标分歧，按双标一裁交人工仲裁",
            })
        elif r.get("label_type") == "感染状态" and r.get("label_value") == "S4":
            out.append({
                "source": "hpcv", "subject_ref": r.get("resident_id", ""),
                "conclusion_key": f"hpcv_感染状态:{r.get('label_id', '')}",
                "conclusion": f"感染状态 S4（灰区待复检，复检时限 14 天）",
                "confidence": 0.55, "basis": "absence",
                "reason": "灰区复检未回：补齐复检结果即改写（数据缺失类，置信低）",
            })
    return out


# ---------------- 分流入台账 ----------------

async def record(db: AsyncSession, drafts: list[dict], rules: dict | None = None) -> dict[str, str]:
    """结论入台账（幂等）：返回 {conclusion_key: status} 供接口回注。"""
    thr = await _threshold(db, rules)
    now = datetime.now(UTC)
    out: dict[str, str] = {}
    for d in drafts:
        confidence = min(1.0, max(0.0, float(d["confidence"])))
        status_now = decide(confidence, thr)
        row = (await db.execute(
            select(TriageItem).where(
                TriageItem.source == d["source"],
                TriageItem.subject_ref == (d.get("subject_ref") or ""),
                TriageItem.conclusion_key == d["conclusion_key"],
            ).limit(1))).scalar_one_or_none()
        if row is None:
            row = TriageItem(
                id=str(uuid.uuid4()), source=d["source"],
                subject_ref=d.get("subject_ref") or "", hospital_id=d.get("hospital_id"),
                conclusion_key=d["conclusion_key"], conclusion=d.get("conclusion", ""),
                confidence=confidence, threshold=thr,
                basis=d.get("basis", ""), reason=d.get("reason", ""),
                status=status_now, occurrences=1, last_seen_at=now,
            )
            db.add(row)
            out[d["conclusion_key"]] = status_now
            continue

        row.occurrences = (row.occurrences or 1) + 1
        row.last_seen_at = now
        row.hospital_id = d.get("hospital_id")  # 患者转院后复核归属随之更新
        if row.status in ("auto", "pending"):
            # 未复核：反映最新一次出现的结论与置信度
            row.conclusion = d.get("conclusion", "")
            row.confidence, row.threshold = confidence, thr
            row.basis, row.reason = d.get("basis", ""), d.get("reason", "")
            if row.status == "auto" and status_now == "pending":
                row.status = "pending"  # 阈值上调或证据变弱 → 回到复核队列
        # approved / rejected：终态，复核决定对后续同名结论持续生效
        out[d["conclusion_key"]] = row.status
    await db.commit()
    return out


# ---------------- 人工复核 ----------------

async def _resolve_triage_reviewed(db: AsyncSession, ref: str, payload: dict,
                                   apply: bool) -> list[dict]:
    """传播事件解析器：triage.reviewed → 低置信结论状态更新（approved / rejected）。"""
    item = await db.get(TriageItem, ref)
    if item is None or item.status != "pending":
        return []
    action = payload.get("action")
    if action not in REVIEW_ACTIONS:
        return []
    if apply:
        item.status = REVIEW_OUTCOME[action]
    return [propagation._affected(
        "triage_item", ref, "update", f"低置信结论人工复核：{action}（→ {REVIEW_OUTCOME[action]}）",
        applied=apply)]


# 注册进传播事件注册表（propagation 不反向依赖本模块，避免循环导入）
propagation._RESOLVERS["triage.reviewed"] = _resolve_triage_reviewed


def _review_digest(item: TriageItem, action: str, note: str, reviewer_id: str,
                   reviewed_at: datetime) -> str:
    return json.dumps({
        "id": item.id, "source": item.source, "subject_ref": item.subject_ref,
        "conclusion_key": item.conclusion_key, "action": action, "note": note,
        "reviewer_id": reviewer_id, "reviewed_at": reviewed_at.isoformat(),
    }, ensure_ascii=False, sort_keys=True)


async def review(db: AsyncSession, item_id: str, action: str, note: str,
                 reviewer_id: str) -> dict:
    """人工复核：仅 pending 可复核；复核字段与传播事件同一事务落库（原子）。

    抛 ValueError：invalid_action / triage_not_found / triage_not_pending。
    """
    if action not in REVIEW_ACTIONS:
        raise ValueError("invalid_action")
    item = await db.get(TriageItem, item_id)
    if item is None:
        raise ValueError("triage_not_found")
    affected = await propagation._run_resolver(
        db, "triage.reviewed", item_id, {"action": action, "note": note}, apply=False)
    if not affected:
        raise ValueError("triage_not_pending")

    last = (await db.execute(
        select(TriageItem)
        .where(TriageItem.review_hash.isnot(None))
        .order_by(TriageItem.reviewed_at.desc()).limit(1))).scalar_one_or_none()
    reviewed_at = datetime.now(UTC)
    # 复核时间严格递增：链按复核时间串联，粗粒度时钟下连续两次复核不得同刻。
    # 库中读回的时间戳不带时区（存的是 UTC 墙钟），统一成 aware 再比较。
    if last is not None and last.reviewed_at is not None:
        last_reviewed = (last.reviewed_at if last.reviewed_at.tzinfo is not None
                         else last.reviewed_at.replace(tzinfo=UTC))
        if reviewed_at <= last_reviewed:
            reviewed_at = last_reviewed + timedelta(microseconds=1)
    prev = last.review_hash if last else "0" * 64
    # 先写复核字段（未提交），由 execute_event 的提交与状态更新一并落库
    item.reviewer_id = reviewer_id
    item.review_note = note or ""
    item.reviewed_at = reviewed_at
    item.review_prev_hash = prev
    item.review_hash = hashlib.sha256(
        (prev + hashlib.sha256(_review_digest(
            item, action, note or "", reviewer_id, reviewed_at).encode()).hexdigest()).encode()
    ).hexdigest()
    event = await propagation.execute_event(
        db, "triage.reviewed", item_id,
        {"action": action, "note": note, "reviewer": reviewer_id})
    if event is None:
        await db.rollback()
        raise ValueError("triage_not_pending")
    return item_to_dict(item) | {"event_id": event["id"]}


# ---------------- 查询与校验 ----------------

def item_to_dict(t: TriageItem) -> dict:
    return {
        "id": t.id, "source": t.source, "subject_ref": t.subject_ref,
        "hospital_id": t.hospital_id,
        "conclusion_key": t.conclusion_key, "conclusion": t.conclusion,
        "confidence": t.confidence, "threshold": t.threshold,
        "basis": t.basis, "basis_label": BASE_LABELS.get(t.basis, t.basis),
        "reason": t.reason, "status": t.status, "occurrences": t.occurrences,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "last_seen_at": t.last_seen_at.isoformat() if t.last_seen_at else None,
        "reviewer_id": t.reviewer_id, "review_note": t.review_note,
        "reviewed_at": t.reviewed_at.isoformat() if t.reviewed_at else None,
        "review_prev_hash": t.review_prev_hash, "review_hash": t.review_hash,
    }


def _utc(dt: datetime) -> datetime:
    """库中读回的时间戳不带时区（存的是 UTC 墙钟）：统一成 aware 再排序。"""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def verify_chain(items: list[TriageItem]) -> bool:
    """复核存证链连续性校验（测试与审计用）：按复核时间串联 review_prev_hash/review_hash。"""
    prev = "0" * 64
    for t in sorted((i for i in items if i.review_hash), key=lambda x: _utc(x.reviewed_at)):
        if t.review_prev_hash != prev:
            return False
        prev = t.review_hash
    return True


async def stats(db: AsyncSession, rows: list[TriageItem] | None = None) -> dict:
    """分流统计。rows 缺省为全量台账；路由层按租户 scope 预筛后传入。"""
    if rows is None:
        rows = (await db.execute(select(TriageItem))).scalars().all()
    by_status: dict[str, int] = {}
    by_source: dict[str, int] = {}
    by_basis: dict[str, int] = {}
    for t in rows:
        by_status[t.status] = by_status.get(t.status, 0) + 1
        by_source[t.source] = by_source.get(t.source, 0) + 1
        by_basis[t.basis] = by_basis.get(t.basis, 0) + 1
    # 自动通过率 = 未经人工复核即放行的结论占全部已分流结论的比例
    # （分母含已复核条目：队列被处理掉不会让该比率虚高）
    review_events = int((await db.execute(
        select(func.count()).select_from(propagation.PropagationEvent).where(
            propagation.PropagationEvent.event_type == "triage.reviewed"))).scalar() or 0)
    return {
        "total": len(rows),
        "by_status": by_status, "by_source": by_source, "by_basis": by_basis,
        "auto_rate": round(by_status.get("auto", 0) / len(rows), 4) if rows else None,
        "threshold": await _threshold(db, None),
        "review_events": review_events,
        "chain_valid": verify_chain(rows),
        "caliber": "置信度为规则校准的启发式估计（补齐信息后结论不被改写），非临床验证的校准概率",
    }
