"""可演化治理规则（P2 · 对标 SAGEAgent 语义记忆：规则「提出-检查-淘汰」）。

治理规则不再是写死在代码里的一次性人工决定，而是带版本的状态行：
提案 → 金标集回放验证（指标不劣化才准上线）→ 上线 / 被新版本替换 / 淘汰。

设计要点：
- **默认值回落**：规则表没有 active 版本时，各模块用代码默认值（RULE_CATALOG）
  ——与规则表引入前行为逐字一致（存量回归保护）；
- **显式传入、无全局缓存**：调用方 `active_params(db)` 读一次库，把结果传给
  规则逻辑（如 `exchange_qa.run_qa(manifest, rules)`）。阈值因此「热生效」且
  多进程口径一致，不存在缓存过期各进程不一致的问题；
- **金标集独立判卷**：只标注「任何可容许规则下结论都应一致」的样本（明显
  达标/不达标、结构性缺失、台账判定为 4 级的数据域），不用现行规则给自己
  判卷；金标文件缺失或损坏 → 回放失败即拒（fail-closed）；
- **回放报告双段**：golden（金标指标，放行门）+ history（存量数据按新规则
  重跑的翻转预览，供提案人评估影响——历史决定不是真值，不作放行门）；
- **上线/淘汰走传播事件链**（rule.activated / rule.retired / rule.rejected）：
  动作留痕谁/何时，并解析存量对象的受影响闭包（如分流阈值上调后，已自动
  通过的低置信结论回到复核队列）。

回放门口径：accuracy_new ≥ accuracy_base 且 false_accept_new ≤ false_accept_base。
false_accept = 不该放行却放行（坏应用过质保门 / 4 级域免隐私声明 / 合理的
属性差异被判矛盾 / 低置信结论被自动通过）。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.data_classification import get_field_level, registry
from app.models import ExchangeApplication, GovernanceRule, TriageItem
from app.services.ontology import propagation
from app.services.ontology.schema import CDM_OBJECTS

logger = logging.getLogger(__name__)

_GOLDEN_PATH = Path(__file__).resolve().parents[3] / "data" / "governance_rule_golden.json"

# 提案来源：manual=人工提出；reflection=从复核/运行经验中反思得出（预留）
SOURCES = ("manual", "reflection")
STATUSES = ("proposed", "active", "retired", "rejected")

# 传播闭包里逐对象列出的上限（超出只在规则更新说明里给总数）
MAX_AFFECTED = 20


class RuleError(Exception):
    """规则生命周期错误：code 供路由映射状态码，report 附带回放报告（劣化时）。"""

    def __init__(self, code: str, detail: str, report: dict | None = None):
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.report = report


# ---------------------------------------------------------------------------
# 规则目录：代码默认值的唯一事实源（模块 / 适用阶段 / 行动方向对齐 SAGEAgent）
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RuleSpec:
    key: str
    label: str
    module: str   # 适用模块：exchange_qa / conflict / triage
    stage: str    # 适用阶段：apply / detect / triage
    action: str   # 行动方向：reject / detect / review
    default: dict
    description: str


RULE_CATALOG: dict[str, RuleSpec] = {s.key: s for s in (
    RuleSpec("exchange.eval_threshold", "质保门评估分线", "exchange_qa", "apply", "reject",
             {"threshold": 0.70, "min_threshold": 0.60},
             "应用上架须评估证据 ≥ threshold；manifest 自带阈值低于 min_threshold 时按下限抬升"),
    RuleSpec("exchange.level4_domains", "质保门 4 级数据域清单", "exchange_qa", "apply", "reject",
             {"objects": ["encounter", "condition", "medication", "eeg_session", "imaging_study",
                          "cancer_assessment", "archive_document", "archive_record",
                          "archive_attachment", "screening_visit", "endoscopy_exam",
                          "eradication_treatment", "cohort_label"]},
             "触及清单内 CDM 对象的应用必须声明隐私技术与同意依据"
             "（清单由分类台账推导，与 data_classification 4 级字段对象保持一致）"),
    RuleSpec("conflict.contradiction_attributes", "冲突裁定·矛盾检测属性", "conflict", "detect", "detect",
             {"attributes": ["sex"]},
             "同一患者跨院治理结果中需比对矛盾的稳定属性（随时间变化的属性如年龄不应入列）"),
    RuleSpec("triage.confidence_threshold", "置信度分流阈值", "triage", "triage", "review",
             {"threshold": 0.60},
             "智能体结论 confidence ≥ threshold 自动通过，低于则进入人工复核队列"),
    RuleSpec("dataset.gate_thresholds", "HPCV 数据集门禁阈值", "dataset_qa", "apply", "reject",
             {"unique_rate": 0.995, "pending_rate": 0.02, "core_missing": 0.01,
              "grey_closure": 0.90, "agree_rate": 0.95,
              "kappa_infection": 0.85, "kappa_endoscopy": 0.75},
             "G1 唯一率/待核率、G2 完整率、G4 灰区闭环、G5 一致率与 Kappa 分层门槛"
             "（已经 M1 标准冻结会 2026-12-11 医院书面确认；下一批管线运行起生效，证书按批留痕）"),
    RuleSpec("dataset.anonymity_k", "HPCV 导出最小匿名单元", "dataset_qa", "apply", "reject",
             {"min_k": 10},
             "导出视图 k≥10 匿名 + 最小单元格抑制（社区代码分组；医院标准 V1.1 口径，"
             "M1 裁决建议值）"),
)}

# 金标标注的「放行方向」标签（fired=True 的含义）
_POSITIVE_LABEL = {
    "exchange.eval_threshold": "pass",
    "exchange.level4_domains": "pass",
    "conflict.contradiction_attributes": "detect",
    "triage.confidence_threshold": "auto",
    "dataset.gate_thresholds": "pass",
    "dataset.anonymity_k": "suppress",
}


def default_params(rule_key: str) -> dict:
    return dict(RULE_CATALOG[rule_key].default)


def params(rules: dict | None, rule_key: str) -> dict:
    """生效参数：传入的 active 版本参数覆盖代码默认值（上线前已校验，键齐全）。"""
    merged = dict(RULE_CATALOG[rule_key].default)
    override = (rules or {}).get(rule_key)
    if override:
        merged.update(override)
    return merged


async def active_params(db: AsyncSession) -> dict[str, dict]:
    """各规则当前 active 版本的参数；无 active 版本的规则不在返回值里（→ 回落默认值）。

    规则表是治理增强层而非正确性依赖：库中缺表等 schema 问题只告警并回落默认值，
    不让质保门/冲突检测/分流因规则层故障而中断。
    """
    try:
        rows = (await db.execute(
            select(GovernanceRule)
            .where(GovernanceRule.status == "active")
            .order_by(GovernanceRule.version.desc()))).scalars().all()
    except SQLAlchemyError as e:
        logger.warning("规则表不可读，回落代码默认值：%s", e)
        return {}
    return {r.rule_key: r.params_json for r in rows}


async def active_row(db: AsyncSession, rule_key: str) -> GovernanceRule | None:
    return (await db.execute(
        select(GovernanceRule)
        .where(GovernanceRule.rule_key == rule_key, GovernanceRule.status == "active")
        .order_by(GovernanceRule.version.desc()).limit(1))).scalar_one_or_none()


# ---------------------------------------------------------------------------
# 参数校验（结构校验；语义是否成立交给金标回放）
# ---------------------------------------------------------------------------

def _validate(rule_key: str, raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise RuleError("invalid_params", "params 须为 JSON 对象")
    if rule_key == "exchange.eval_threshold":
        try:
            threshold = float(raw["threshold"])
            min_threshold = float(raw["min_threshold"])
        except (KeyError, TypeError, ValueError):
            raise RuleError("invalid_params", "threshold 与 min_threshold 须为数值") from None
        if not 0.0 < min_threshold <= threshold <= 1.0:
            raise RuleError("invalid_params", "须满足 0 < min_threshold ≤ threshold ≤ 1")
        return {"threshold": threshold, "min_threshold": min_threshold}
    if rule_key == "exchange.level4_domains":
        objects = raw.get("objects")
        if not isinstance(objects, list) or not objects:
            raise RuleError("invalid_params", "objects 须为非空数组")
        out: list[str] = []
        for o in objects:
            if o not in CDM_OBJECTS:
                raise RuleError("invalid_params", f"未知 CDM 对象：{o}")
            if o not in out:
                out.append(o)
        return {"objects": out}
    if rule_key == "conflict.contradiction_attributes":
        attrs = raw.get("attributes")
        if not isinstance(attrs, list):
            raise RuleError("invalid_params", "attributes 须为数组")
        out = []
        for a in attrs:
            if not isinstance(a, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,29}", a or ""):
                raise RuleError("invalid_params", f"属性名须为小写标识符：{a!r}")
            if a not in out:
                out.append(a)
        return {"attributes": out}
    if rule_key == "dataset.gate_thresholds":
        out: dict[str, float] = {}
        for k in ("unique_rate", "pending_rate", "core_missing", "grey_closure",
                  "agree_rate", "kappa_infection", "kappa_endoscopy"):
            try:
                v = float(raw[k])
            except (KeyError, TypeError, ValueError):
                raise RuleError("invalid_params", f"{k} 须为数值") from None
            if not 0 < v <= 1:
                raise RuleError("invalid_params", f"{k} 须在 (0, 1] 内")
            out[k] = v
        return out
    if rule_key == "dataset.anonymity_k":
        try:
            min_k = int(raw["min_k"])
        except (KeyError, TypeError, ValueError):
            raise RuleError("invalid_params", "min_k 须为整数") from None
        if not 2 <= min_k <= 1000:
            raise RuleError("invalid_params", "min_k 须在 [2, 1000] 内")
        return {"min_k": min_k}
    # triage.confidence_threshold
    try:
        threshold = float(raw["threshold"])
    except (KeyError, TypeError, ValueError):
        raise RuleError("invalid_params", "threshold 须为数值") from None
    if not 0.0 < threshold <= 1.0:
        raise RuleError("invalid_params", "threshold 须在 (0, 1] 内")
    return {"threshold": threshold}


# ---------------------------------------------------------------------------
# 金标集
# ---------------------------------------------------------------------------

def load_golden() -> dict:
    """加载金标集并做结构校验；缺失/损坏抛 ValueError（调用方按 fail-closed 处理）。"""
    data = json.loads(_GOLDEN_PATH.read_text(encoding="utf-8"))
    if not isinstance(data.get("version"), int) or not isinstance(data.get("rules"), dict):
        raise ValueError("金标集缺 version / rules")
    for key in ("exchange.eval_threshold", "conflict.contradiction_attributes",
                "triage.confidence_threshold", "dataset.gate_thresholds",
                "dataset.anonymity_k"):
        cases = (data["rules"].get(key) or {}).get("cases")
        if not cases:
            raise ValueError(f"金标集缺 {key} 用例")
        for c in cases:
            if not c.get("id") or not c.get("label"):
                raise ValueError(f"{key} 存在缺 id/label 的用例")
    return data


def ledger_level(object_key: str) -> int | None:
    """CDM 对象的数据分级 = 分类台账中该对象相关字段的最高级别。

    权威源表取**全部字段**（含未声明为 CDM 属性的字段，如附件二进制 content）；
    派生对象无源表，沿属性的 source 说明追溯到物理字段；外部源对象无台账级别。
    """
    obj = CDM_OBJECTS[object_key]
    levels = []
    for table in obj.primary_tables:
        levels += [lv for f, lv in ((f, get_field_level(table, f))
                                    for f in registry().get(table, {})) if lv]
    for attr in obj.attributes:
        for table, field in re.findall(r"([a-z_]+)\.([a-z_]+)", attr.source):
            level = get_field_level(table, field)
            if level:
                levels.append(level)
    return max(levels) if levels else None


def _golden_cases(rule_key: str, golden: dict) -> list[dict]:
    if rule_key == "exchange.level4_domains":
        # 金标由分类台账（规范性来源）推导：台账判定为 4 级的对象必须要求隐私声明
        return [{"id": f"domain_{key}", "label": "pass" if ledger_level(key) != 4 else "reject",
                 "data_domains": [key]} for key in CDM_OBJECTS]
    return golden["rules"][rule_key]["cases"]


def _decide(rule_key: str, case: dict, p: dict) -> bool:
    """用**生产同款规则逻辑**对金标用例下结论（回放判卷与线上行为同一份代码）。"""
    if rule_key in ("exchange.eval_threshold", "exchange.level4_domains"):
        from app.services import exchange_qa
        if rule_key == "exchange.eval_threshold":
            manifest = {"eval_evidence": case.get("eval_evidence")}
            return exchange_qa._rule_eval(manifest, {rule_key: p})["passed"]
        return exchange_qa._rule_classification(
            {"data_domains": case["data_domains"]}, {rule_key: p})["passed"]
    if rule_key == "conflict.contradiction_attributes":
        from app.models import GovernedRecord
        from app.services import conflict
        rows = [GovernedRecord(id=f"{case['id']}-{i}", user_id=str(case["user_id"]),
                               structured=json.dumps({"patient": r}, ensure_ascii=False))
                for i, r in enumerate(case["records"])]
        found = {(c["user_id"], c["attribute"])
                 for c in conflict.contradictions_in_rows(rows, p["attributes"])}
        return (str(case["user_id"]), case["attribute"]) in found
    if rule_key == "dataset.gate_thresholds":
        from app.services.hpcv import dataset_qa
        return dataset_qa.gate_passes(case["gate"], float(case["value"]), p)
    if rule_key == "dataset.anonymity_k":
        return int(case["group_size"]) < int(p["min_k"])
    from app.services import triage
    return triage.decide(case["confidence"], p["threshold"]) == "auto"


def _score(rule_key: str, cases: list[dict], p: dict) -> dict:
    positive = _POSITIVE_LABEL[rule_key]
    correct = false_accept = 0
    false_accept_cases, missed_cases = [], []
    for case in cases:
        fired = _decide(rule_key, case, p)
        if fired == (case["label"] == positive):
            correct += 1
        elif fired:
            false_accept += 1
            false_accept_cases.append(case["id"])
        else:
            missed_cases.append(case["id"])
    return {"cases": len(cases), "correct": correct,
            "accuracy": round(correct / len(cases), 4) if cases else 0.0,
            "false_accept": false_accept,
            "false_accept_cases": false_accept_cases,
            "missed_cases": missed_cases}


# ---------------------------------------------------------------------------
# 存量数据回放（翻转预览，不作放行门）
# ---------------------------------------------------------------------------

async def _history(db: AsyncSession, rule_key: str, proposed: dict, baseline: dict) -> dict:
    try:
        if rule_key in ("exchange.eval_threshold", "exchange.level4_domains"):
            from app.services import exchange_qa
            rule_fn = (exchange_qa._rule_eval if rule_key == "exchange.eval_threshold"
                       else exchange_qa._rule_classification)
            rows = (await db.execute(select(ExchangeApplication))).scalars().all()
            reject_now, pass_now = [], []
            for a in rows:
                before = rule_fn(a.manifest_json, {rule_key: baseline})["passed"]
                after = rule_fn(a.manifest_json, {rule_key: proposed})["passed"]
                if before and not after:
                    reject_now.append(a.app_name)
                elif after and not before:
                    pass_now.append(a.app_name)
            return {"replayed": len(rows), "would_reject_now": len(reject_now),
                    "would_pass_now": len(pass_now),
                    "apps_would_reject_now": reject_now[:10],
                    "apps_would_pass_now": pass_now[:10]}
        if rule_key == "conflict.contradiction_attributes":
            from app.services import conflict
            before = {d["subject_key"] for d in await conflict.dry_run(db, baseline["attributes"])
                      if d["subject_type"] == "patient_attribute"}
            after = {d["subject_key"] for d in await conflict.dry_run(db, proposed["attributes"])
                     if d["subject_type"] == "patient_attribute"}
            return {"replayed_records": await conflict.count_governed_records(db),
                    "new_conflicts": len(after - before), "cleared_conflicts": len(before - after),
                    "new_conflict_keys": sorted(after - before)[:10],
                    "cleared_conflict_keys": sorted(before - after)[:10]}
        if rule_key.startswith("dataset."):
            from app.models import HpcvGateRun

            runs = (await db.execute(select(HpcvGateRun))).scalars().all()
            return {"replayed_gate_runs": len(runs),
                    "note": "门禁阈值/匿名 k 变更自下一批管线运行与导出请求起生效"
                            "（门禁证书按批留痕，不追溯改写历史证书）"}
        # triage.confidence_threshold
        rows = (await db.execute(select(TriageItem))).scalars().all()
        would_requeue = [r for r in rows if r.status == "auto" and r.confidence < proposed["threshold"]]
        pending_above = [r for r in rows if r.status == "pending"
                         and r.confidence >= proposed["threshold"]]
        return {"replayed": len(rows), "would_requeue": len(would_requeue),
                "pending_above_threshold": len(pending_above),
                "note": "pending 条目即使高于新阈值也不自动放行——离开队列须经人工复核"}
    except (SQLAlchemyError, ValueError, TypeError, KeyError, AttributeError) as e:
        # 存量回放只是影响预览：失败写进报告，不替金标门做判断
        logger.warning("存量回放失败（不影响金标门）：%s", e)
        return {"error": "history_replay_failed"}


async def replay(db: AsyncSession, rule_key: str, proposed: dict,
                 baseline: dict | None = None) -> dict:
    """回放验证：金标集指标（放行门）+ 存量数据翻转预览。baseline 缺省为当前生效参数。"""
    spec = RULE_CATALOG.get(rule_key)
    if spec is None:
        raise RuleError("unknown_rule", f"未知规则：{rule_key}")
    proposed = _validate(rule_key, proposed)
    if baseline is None:
        baseline = params(await active_params(db), rule_key)
    report: dict = {
        "rule_key": rule_key,
        "replayed_at": datetime.now(UTC).isoformat(),
        "baseline_params": baseline,
        "proposed_params": proposed,
        "history": {},
        "checks": [],
        "degraded": True,
    }
    try:
        golden = load_golden()
        cases = _golden_cases(rule_key, golden)
    except (OSError, ValueError, KeyError, TypeError) as e:
        # fail-closed：金标不可用 = 无法证明不劣化 = 不准上线
        report["golden"] = {"error": "golden_set_unavailable", "detail": str(e)[:200]}
        report["checks"] = [{"name": "golden_available", "ok": False}]
        return report

    base = _score(rule_key, cases, baseline)
    new = _score(rule_key, cases, proposed)
    report["golden"] = {"version": golden["version"], "baseline": base, "proposed": new}
    report["history"] = await _history(db, rule_key, proposed, baseline)
    report["checks"] = [
        {"name": "golden_accuracy", "ok": new["accuracy"] >= base["accuracy"],
         "baseline": base["accuracy"], "proposed": new["accuracy"]},
        {"name": "false_accept", "ok": new["false_accept"] <= base["false_accept"],
         "baseline": base["false_accept"], "proposed": new["false_accept"]},
    ]
    report["degraded"] = not all(c["ok"] for c in report["checks"])
    return report


# ---------------------------------------------------------------------------
# 生命周期：提案 → 上线 / 淘汰（状态迁移由传播解析器应用，动作入传播事件链）
# ---------------------------------------------------------------------------

def _rule_digest(r: GovernanceRule) -> str:
    return json.dumps({
        "id": r.id, "rule_key": r.rule_key, "version": r.version,
        "params": r.params, "status": r.status, "note": r.note,
        "source": r.source, "proposed_by": r.proposed_by,
        "created_at": r.created_at.isoformat() if r.created_at else
        datetime.now(UTC).isoformat(),
    }, ensure_ascii=False, sort_keys=True)


async def _append_chain(db: AsyncSession, row: GovernanceRule) -> None:
    """版本行入存证链：event_hash = sha256(prev_hash + 本版本行摘要)。

    created_at 显式赋值并保证严格递增：链按时间取前驱，而 Windows 时钟粒度粗，
    同一时刻的两条提案否则可能取错前驱。
    """
    last = (await db.execute(
        select(GovernanceRule)
        .where(GovernanceRule.event_hash.isnot(None))
        .order_by(GovernanceRule.created_at.desc()).limit(1))).scalar_one_or_none()
    row.created_at = datetime.now(UTC)
    if last is not None and last.created_at is not None:
        # 库中读回的时间戳不带时区（存的是 UTC 墙钟），统一成 aware 再比较
        last_created = (last.created_at if last.created_at.tzinfo is not None
                        else last.created_at.replace(tzinfo=UTC))
        if row.created_at <= last_created:
            row.created_at = last_created + timedelta(microseconds=1)
    row.prev_hash = last.event_hash if last else "0" * 64
    row.event_hash = hashlib.sha256(
        (row.prev_hash + hashlib.sha256(_rule_digest(row).encode()).hexdigest()).encode()
    ).hexdigest()


async def propose(db: AsyncSession, *, rule_key: str, raw_params: dict, note: str,
                  proposed_by: str, source: str = "manual") -> GovernanceRule:
    """提出规则变更：结构校验 → 金标回放 → 版本行入链。

    回放劣化的提案同样留痕（status=rejected，附报告）——「想改但被拒」也是规则历史。
    抛 RuleError：unknown_rule / note_required / invalid_source / invalid_params。
    """
    spec = RULE_CATALOG.get(rule_key)
    if spec is None:
        raise RuleError("unknown_rule", f"未知规则：{rule_key}")
    if not (note or "").strip():
        raise RuleError("note_required", "规则变更必须说明理由（谁/何时/为什么改）")
    if source not in SOURCES:
        raise RuleError("invalid_source", f"source 须为 {'/'.join(SOURCES)}")
    validated = _validate(rule_key, raw_params)
    report = await replay(db, rule_key, validated)

    existing = (await db.execute(
        select(GovernanceRule.version).where(GovernanceRule.rule_key == rule_key)
    )).scalars().all()
    row = GovernanceRule(
        id=str(uuid.uuid4()), rule_key=rule_key, module=spec.module, stage=spec.stage,
        action=spec.action, params=json.dumps(validated, ensure_ascii=False),
        version=(max(existing) if existing else 0) + 1,
        status="rejected" if report["degraded"] else "proposed",
        note=note.strip()[:500], source=source,
        replay_report=json.dumps(report, ensure_ascii=False), proposed_by=proposed_by,
    )
    await _append_chain(db, row)
    db.add(row)
    await db.commit()
    return row


async def activate(db: AsyncSession, rule_id: str, actor: str) -> GovernanceRule:
    """提案上线：上线复验（金标回放重跑）→ 替换当前生效版本 → 存量对象受影响闭包。

    抛 RuleError：rule_not_found / rule_not_proposed / replay_degraded（复验劣化，
    提案转 rejected 并经 rule.rejected 事件留痕）。
    """
    row = await db.get(GovernanceRule, rule_id)
    if row is None:
        raise RuleError("rule_not_found", f"规则版本 {rule_id} 不存在")
    if row.status != "proposed":
        raise RuleError("rule_not_proposed", f"仅 proposed 状态可上线，当前 {row.status}")
    # 上线复验：提案到上线之间金标集与存量数据都可能变化，以当前证据为准
    report = await replay(db, row.rule_key, row.params_json)
    row.replay_report = json.dumps(report, ensure_ascii=False)
    if report["degraded"]:
        await propagation.execute_event(
            db, "rule.rejected", row.id, {"kind": "rejected", "actor": actor})
        await db.commit()
        raise RuleError("replay_degraded", "上线复验回放劣化，提案已拒绝", report)
    event = await propagation.execute_event(
        db, "rule.activated", row.id, {"kind": "activated", "actor": actor})
    await db.commit()
    if event is None:
        raise RuleError("rule_not_proposed", "规则状态已变化，未上线")
    return row


async def retire(db: AsyncSession, rule_id: str, actor: str) -> GovernanceRule:
    """淘汰生效中的规则版本 → 回落代码默认值。

    回落默认值同样是一次生效参数变更，须过同一道回放门：默认值若劣于现行版本
    （说明现行版本修正过默认值的缺陷）则拒绝淘汰，应改为提案新版本。
    抛 RuleError：rule_not_found / rule_not_active / retire_degrades。
    """
    row = await db.get(GovernanceRule, rule_id)
    if row is None:
        raise RuleError("rule_not_found", f"规则版本 {rule_id} 不存在")
    if row.status != "active":
        raise RuleError("rule_not_active", f"仅 active 状态可淘汰，当前 {row.status}")
    report = await replay(db, row.rule_key, default_params(row.rule_key),
                          baseline=row.params_json)
    if report["degraded"]:
        raise RuleError(
            "retire_degrades",
            "回落代码默认值将使金标指标劣化——现行版本修正了默认值的缺陷，请改为提案新版本",
            report)
    event = await propagation.execute_event(
        db, "rule.retired", row.id, {"kind": "retired", "actor": actor})
    await db.commit()
    if event is None:
        raise RuleError("rule_not_active", "规则状态已变化，未淘汰")
    return row


async def _downstream(db: AsyncSession, rule_key: str, p: dict, apply: bool) -> list[dict]:
    """规则生效参数变更对存量对象的影响闭包（上线取新参数，淘汰取默认值）。"""
    out: list[dict] = []
    if rule_key == "triage.confidence_threshold":
        # 已自动通过但低于现行阈值的结论回到复核队列（实际的 update 动作）
        rows = (await db.execute(
            select(TriageItem).where(TriageItem.status == "auto",
                                     TriageItem.confidence < p["threshold"]))).scalars().all()
        for r in rows[:MAX_AFFECTED]:
            if apply:
                r.status = "pending"
            out.append(propagation._affected(
                "triage_item", r.id, "update",
                f"置信度 {r.confidence:.2f} 低于现行阈值 {p['threshold']:.2f}，回到复核队列",
                applied=apply))
        if len(rows) > MAX_AFFECTED:
            out.append(propagation._affected(
                "triage_item", f"{len(rows) - MAX_AFFECTED} more", "update",
                "其余同类结论同样回到复核队列", applied=apply))
    elif rule_key.startswith("exchange."):
        from app.services import exchange_qa
        rule_fn = (exchange_qa._rule_eval if rule_key == "exchange.eval_threshold"
                   else exchange_qa._rule_classification)
        apps = (await db.execute(
            select(ExchangeApplication)
            .where(ExchangeApplication.status == "certified"))).scalars().all()
        flagged = [a for a in apps if not rule_fn(a.manifest_json, {rule_key: p})["passed"]]
        for a in flagged[:MAX_AFFECTED]:
            out.append(propagation._affected(
                "exchange_app", a.id, "flag_review",
                f"已上架应用「{a.app_name}」在新规则下不再达标，需人工复核", applied=False))
        if len(flagged) > MAX_AFFECTED:
            out.append(propagation._affected(
                "exchange_app", f"{len(flagged) - MAX_AFFECTED} more", "flag_review",
                "其余同类应用同样需复核", applied=False))
    elif rule_key == "conflict.contradiction_attributes":
        from app.models import GovernanceConflict
        from app.services import conflict
        registered = set((await db.execute(
            select(GovernanceConflict.subject_key).where(
                GovernanceConflict.subject_type == "patient_attribute"))).scalars().all())
        drafts = [d for d in await conflict.dry_run(db, p["attributes"])
                  if d["subject_type"] == "patient_attribute" and d["subject_key"] not in registered]
        for d in drafts[:MAX_AFFECTED]:
            out.append(propagation._affected(
                "patient_attribute", d["subject_key"], "flag_review", d["detail"], applied=False))
        if len(drafts) > MAX_AFFECTED:
            out.append(propagation._affected(
                "patient_attribute", f"{len(drafts) - MAX_AFFECTED} more", "flag_review",
                "其余新检出的属性矛盾待下次冲突检测登记", applied=False))
    elif rule_key.startswith("dataset."):
        out.append(propagation._affected(
            "hpcv_cohort", "dataset", "flag_review",
            "数据集门禁阈值/匿名 k 变更：下一批管线重跑与导出请求按新参数放行"
            "（当前门禁证书不追溯）", applied=False))
    return out


async def _resolve_rule_event(db: AsyncSession, rule_id: str, payload: dict,
                              apply: bool) -> list[dict]:
    """传播事件解析器：rule.activated / rule.retired / rule.rejected → 规则行更新 + 存量闭包。"""
    row = await db.get(GovernanceRule, rule_id)
    kind = payload.get("kind")
    if row is None or kind not in ("activated", "retired", "rejected"):
        return []
    spec = RULE_CATALOG[row.rule_key]
    now = datetime.now(UTC)

    if kind == "rejected":
        if row.status != "proposed":
            return []
        if apply:
            row.status = "rejected"
        return [propagation._affected(
            "governance_rule", row.id, "update", "上线复验回放劣化，提案被拒", applied=apply)]

    if kind == "activated":
        if row.status != "proposed":
            return []
        current = await active_row(db, row.rule_key)
        replaced = (f"替换 v{current.version}" if current and current.id != row.id
                    else "替换代码默认值")
        affected = [propagation._affected(
            "governance_rule", row.id, "update",
            f"规则「{spec.label}」v{row.version} 上线（{replaced}），生效参数 {row.params_json}",
            applied=apply)]
        affected += await _downstream(db, row.rule_key, row.params_json, apply)
        if apply:
            if current is not None and current.id != row.id:
                current.status = "retired"
                current.retired_at = now
            row.status = "active"
            row.activated_at = now
        return affected

    # retired
    if row.status != "active":
        return []
    affected = [propagation._affected(
        "governance_rule", row.id, "update",
        f"规则「{spec.label}」v{row.version} 淘汰，回落代码默认值 {spec.default}",
        applied=apply)]
    affected += await _downstream(db, row.rule_key, dict(spec.default), apply)
    if apply:
        row.status = "retired"
        row.retired_at = now
    return affected


# 注册进传播事件注册表（propagation 不反向依赖本模块，避免循环导入）
propagation._RESOLVERS["rule.activated"] = _resolve_rule_event
propagation._RESOLVERS["rule.retired"] = _resolve_rule_event
propagation._RESOLVERS["rule.rejected"] = _resolve_rule_event


# ---------------------------------------------------------------------------
# 查询与校验
# ---------------------------------------------------------------------------

def rule_to_dict(r: GovernanceRule) -> dict:
    return {
        "id": r.id, "rule_key": r.rule_key,
        "label": RULE_CATALOG[r.rule_key].label if r.rule_key in RULE_CATALOG else r.rule_key,
        "module": r.module, "stage": r.stage, "action": r.action,
        "params": r.params_json, "version": r.version, "status": r.status,
        "note": r.note, "source": r.source,
        "replay_report": r.replay_report_json, "proposed_by": r.proposed_by,
        "prev_hash": r.prev_hash, "event_hash": r.event_hash,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "activated_at": r.activated_at.isoformat() if r.activated_at else None,
        "retired_at": r.retired_at.isoformat() if r.retired_at else None,
    }


async def history(db: AsyncSession, rule_key: str | None = None) -> list[dict]:
    """规则版本历史（含被拒提案）：谁/何时/为什么改，逐版本可追溯。"""
    stmt = select(GovernanceRule).order_by(GovernanceRule.created_at, GovernanceRule.version)
    if rule_key:
        stmt = stmt.where(GovernanceRule.rule_key == rule_key)
    return [rule_to_dict(r) for r in (await db.execute(stmt)).scalars().all()]


def _utc(dt: datetime) -> datetime:
    """库中读回的时间戳不带时区（存的是 UTC 墙钟）：统一成 aware 再比较/排序。"""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def verify_chain(rows: list[GovernanceRule]) -> bool:
    """版本行存证链连续性校验（测试与审计用，与 propagation.verify_chain 同款）。"""
    prev = "0" * 64
    for r in sorted(rows, key=lambda x: (_utc(x.created_at), x.version)):
        if r.prev_hash != prev or not r.event_hash:
            return False
        prev = r.event_hash
    return True


async def catalog(db: AsyncSession) -> dict:
    """规则目录：每条规则的代码默认值与当前生效参数/来源/版本。"""
    active = await active_params(db)
    rows = {r.rule_key: r for r in
            (await db.execute(select(GovernanceRule).where(
                GovernanceRule.status == "active"))).scalars().all()}
    rules = []
    for spec in RULE_CATALOG.values():
        row = rows.get(spec.key)
        rules.append({
            "key": spec.key, "label": spec.label, "module": spec.module,
            "stage": spec.stage, "action": spec.action, "description": spec.description,
            "default": spec.default,
            "effective": active.get(spec.key) or dict(spec.default),
            "source": "rule" if row else "default",
            "version": row.version if row else None,
            "rule_id": row.id if row else None,
            "active_since": row.activated_at.isoformat() if row and row.activated_at else None,
        })
    return {"rules": rules, "golden_version": _golden_version(),
            "note": "effective=当前生效参数；source=default 表示规则表无 active 版本、回落代码默认值"}


def _golden_version() -> int | None:
    try:
        return int(load_golden()["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


async def rule_stats(db: AsyncSession) -> dict:
    """规则演化台账统计（证据透明页口径）。"""
    rows = (await db.execute(select(GovernanceRule))).scalars().all()
    by_status: dict[str, int] = {}
    for r in rows:
        by_status[r.status] = by_status.get(r.status, 0) + 1
    events = int((await db.execute(
        select(func.count()).select_from(propagation.PropagationEvent).where(
            propagation.PropagationEvent.event_type.in_(
                ("rule.activated", "rule.retired", "rule.rejected"))))).scalar() or 0)
    return {
        "rules": len(RULE_CATALOG),
        "overrides_active": sum(1 for r in rows if r.status == "active"),
        "versions": len(rows),
        "by_status": by_status,
        "lifecycle_events": events,
        "chain_valid": verify_chain(rows) if rows else True,
        "golden_version": _golden_version(),
    }
