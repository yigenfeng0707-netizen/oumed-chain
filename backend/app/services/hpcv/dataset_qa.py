"""HPCV-GV1.0 数据集质量门禁（G0-G5）+ 月度六项指标 + 门禁证书（存证链）。

质量门禁是数据集的放行机制：每批数据依次通过六道门禁，任何一道不通过，
记录不流入下一环节、不计有效人份、不入集。阈值已经 M1
标准冻结会（2026-12-11）医院书面确认（P3 登记为可演化规则，走提案→金标回放→上线）：

- G0 源完整性：五源批次到齐、行数对账（实时源按日切片获得批次语义）
- G1 唯一性：主索引唯一率 ≥99.5%、待核池 ≤2%
- G2 完整性：核心字段空值率 <1%
- G3 授权合规：入集记录四项授权齐备率 100%（缺项剔出有效人份）
- G4 结果有效性：灰区复检闭环率 ≥90%、无效结果转 S5 不计
- G5 标注一致性：双标一致率 ≥95%、感染状态 κ≥0.85 / 内镜 κ≥0.75（分层，M1 裁决）、
  分歧仲裁闭环 100%

证书：全部通过时签发 sha256 证书并串联存证链（prev_hash/event_hash），
供数据产品上架时作为质保证书引用（对齐 Solution Exchange 质保门叙事）。
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import HpcvGateRun

# 门禁阈值（M1 标准冻结会 2026-12-11 医院书面确认，已写入 GV1.0 基线）
THRESHOLDS = {
    "unique_rate": 0.995,        # G1 主索引唯一率
    "pending_rate": 0.02,        # G1 待核池占比
    "core_missing": 0.01,        # G2 核心字段空值率
    "grey_closure": 0.90,        # G4 灰区复检闭环率
    "agree_rate": 0.95,          # G5 双人标注一致率
    "kappa_infection": 0.85,     # G5 感染状态 κ（分层，A 类口径）
    "kappa_endoscopy": 0.75,     # G5 内镜分级 κ（分层，B/C 类口径）
}

CORE_VISIT_FIELDS = ["resident_id", "test_method", "test_judge", "auth_complete"]
CORE_ADS_FIELDS = ["age_group", "community_code", "infection_state"]


def _gate(results: list[dict], gate: str, item: str, value, threshold, passed: bool) -> None:
    results.append({"gate": gate, "item": item, "value": value,
                    "threshold": threshold, "passed": bool(passed)})


# 阈值方向：越高越好的门禁（≥ 阈值通过）与其余（≤ 阈值通过）
_HIGHER_IS_BETTER = {"unique_rate", "grey_closure", "agree_rate",
                     "kappa_infection", "kappa_endoscopy"}


def gate_passes(gate: str, value: float, thresholds: dict) -> bool:
    """单门禁判定（生产同款代码：回放判卷与线上行为同一份实现）。"""
    t = thresholds[gate]
    return value >= t if gate in _HIGHER_IS_BETTER else value <= t


async def active_thresholds(db: AsyncSession) -> dict:
    """生效门禁阈值：dataset.gate_thresholds 规则 active 版本覆盖代码默认值。

    规则表故障/无 active 版本时回落代码默认值（与引入前行为逐字一致）。
    """
    try:
        from app.services import rule_evolution

        rules = await rule_evolution.active_params(db)
        p = rules.get("dataset.gate_thresholds")
        if p:
            return {**THRESHOLDS, **{k: float(p[k]) for k in THRESHOLDS if k in p}}
    except Exception:  # noqa: BLE001 — 规则表不可用时回落默认值（只告警不阻断）
        pass
    return dict(THRESHOLDS)


def _kappa(a: list, b: list) -> float:
    """Cohen's Kappa（零依赖实现，与 sklearn.cohen_kappa_score 对照测试）。"""
    n = len(a)
    if n == 0:
        return 1.0
    labels = sorted(set(a) | set(b))
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    pe = 0.0
    for k in labels:
        pe += (a.count(k) / n) * (b.count(k) / n)
    if pe == 1.0:
        return 1.0
    return (po - pe) / (1 - pe)


def run_gates(data: dict, thresholds: dict | None = None,
              expected_sources: int = 5) -> tuple[list[dict], dict]:
    """对加工结果执行 G0-G5 六道门禁与月度六项指标。

    data 契约（run_pipeline 输出或 store.load_processed 读回）：
    {sources_present, visits, labels, ads, dim, device, persons_count, ods_count, pending_count}
    thresholds 缺省用代码默认值（dataset.gate_thresholds 规则 active 版本可覆盖）；
    expected_sources 按接入 profile 设定（演示五源 5 / 真实样例 S0-S6 七表 7）。
    返回 (gate_results, monthly_metrics)。
    """
    t = dict(THRESHOLDS if thresholds is None else thresholds)
    v: pd.DataFrame = data["visits"]
    labels: pd.DataFrame = data["labels"]
    ads: pd.DataFrame = data["ads"]
    dim: pd.DataFrame = data["dim"]
    results: list[dict] = []

    # ── G0 源完整性 ──
    n_src = int(data.get("sources_present", expected_sources))
    _gate(results, "G0 源完整性", "源批次到齐", f"{n_src}/{expected_sources}",
          f"{expected_sources}/{expected_sources}", n_src == expected_sources)
    ods_count = int(data.get("ods_count", len(v)))
    _gate(results, "G0 源完整性", "登记行数对账（ODS=DWD）",
          f"{ods_count}={len(v)}", "一致", ods_count == len(v))
    persons_count = int(data.get("persons_count", len(dim)))
    # 主数据对账：每条主数据记录要么是独立居民、要么被合并（合并日志可查）
    auto_merged = int(len(data.get("merge_log", pd.DataFrame(columns=["action"]))
                          [data["merge_log"]["action"] == "自动合并"]))
    recon_ok = persons_count == len(dim) + auto_merged
    _gate(results, "G0 源完整性", "居民主数据行数（主数据=居民+已合并）",
          f"{persons_count}={len(dim)}+{auto_merged}", "对账一致", recon_ok)

    # ── G1 唯一性 ──
    uniq_rate = dim["resident_id"].nunique() / len(dim) if len(dim) else 1.0
    raw_dup_rate = (persons_count - len(dim)) / persons_count if persons_count else 0.0
    _gate(results, "G1 唯一性", "合并前重复率", f"{raw_dup_rate:.2%}", "由 R1-R4 合并消除", True)
    _gate(results, "G1 唯一性", "合并后主索引唯一率", f"{uniq_rate:.2%}",
          f"≥ {t['unique_rate']:.1%}", gate_passes("unique_rate", uniq_rate, t))
    pending_n = int(data.get("pending_count", 0))
    pending_rate = pending_n / len(dim) if len(dim) else 0.0
    _gate(results, "G1 唯一性", "待核池占比", f"{pending_rate:.2%}",
          f"≤ {t['pending_rate']:.0%}", gate_passes("pending_rate", pending_rate, t))

    # ── G2 完整性 ──
    miss_v = v[CORE_VISIT_FIELDS].isna().mean().max() if len(v) else 0.0
    miss_r = ads[CORE_ADS_FIELDS].isna().mean().max() if len(ads) else 0.0
    _gate(results, "G2 完整性", "检测记录核心字段空值率", f"{miss_v:.2%}",
          f"< {t['core_missing']:.0%}", gate_passes("core_missing", miss_v, t))
    _gate(results, "G2 完整性", "导出视图核心字段空值率", f"{miss_r:.2%}",
          f"< {t['core_missing']:.0%}", gate_passes("core_missing", miss_r, t))

    # ── G3 授权合规 ──
    auth_rate = v["auth_complete"].mean() if len(v) else 1.0
    excluded_auth = int((~v["auth_complete"]).sum())
    # 入集口径：所有有效人份记录必须授权齐备（缺项已剔除）
    valid_auth_ok = bool((v.loc[v["valid_person"], "auth_complete"]).all()) if len(v) else True
    _gate(results, "G3 授权合规", "检测记录授权齐备率（全量披露）", f"{auth_rate:.2%}",
          "有效人份口径 100%", valid_auth_ok)
    _gate(results, "G3 授权合规", "授权缺项剔除记录数", str(excluded_auth),
          "全部剔除、不计有效人份", True)
    vp_rate = (ads["valid_person"] == "是").mean() if len(ads) else 0.0
    _gate(results, "G3 授权合规", "有效人份占比", f"{vp_rate:.2%}", "缺项已剔除", True)

    # ── G4 结果有效性 ──
    invalid_n = int((v["test_judge"] == "X").sum())
    _gate(results, "G4 结果有效性", "无效结果（试剂失效）记录", f"{invalid_n} 条",
          "不计有效人份、转 S5", True)
    grey = v[v["test_judge"] == "G"]
    grey_closed = int(grey["retest_result"].notna().sum()) if len(grey) else 0
    grey_rate = grey_closed / len(grey) if len(grey) else 1.0
    _gate(results, "G4 结果有效性", "灰区复检闭环率", f"{grey_rate:.2%}",
          f"≥ {t['grey_closure']:.0%}", gate_passes("grey_closure", grey_rate, t))

    # ── G5 标注一致性（分标注类型取最小作为门禁口径） ──
    dbl = labels[labels["annotator_2"] != ""] if len(labels) else pd.DataFrame()
    agree_by_type: dict[str, float] = {}
    kappa_by_type: dict[str, float] = {}
    if len(dbl):
        for lt in dbl["label_type"].unique():
            sub = dbl[dbl["label_type"] == lt]
            agree_by_type[lt] = float((sub["annotator_1"] == sub["annotator_2"]).mean())
            kappa_by_type[lt] = float(_kappa(sub["annotator_1"].tolist(),
                                             sub["annotator_2"].tolist()))
    if not len(dbl):
        # 空集≠满分：零双标数据下标签一致性「未认证」，G5 如实拦截（真实路径
        # simulate_double=False 的默认态；κ 由真实标注工作流回填后重新出证）。
        _gate(results, "G5 标注一致性", "双人标注一致率（分类型取最小）",
              "未认证：无双标样本", f"≥ {t['agree_rate']:.0%}", False)
        _gate(results, "G5 标注一致性", "Cohen's Kappa（感染状态/内镜分层）",
              "未认证：无双标样本", "感染状态 ≥0.85 / 内镜 ≥0.75", False)
        _gate(results, "G5 标注一致性", "分歧仲裁闭环率",
              "未认证：无双标样本", "100%", False)
    else:
        agree = min(agree_by_type.values())
        # 分层门槛：感染状态 κ≥0.85、内镜 κ≥0.75（M1 裁决）；一致率统一 ≥95%
        kappa_ok = all(
            gate_passes("kappa_infection" if lt == "感染状态" else "kappa_endoscopy", rate, t)
            for lt, rate in kappa_by_type.items())
        _gate(results, "G5 标注一致性", "双人标注一致率（分类型取最小）", f"{agree:.2%}",
              f"≥ {t['agree_rate']:.0%}", gate_passes("agree_rate", agree, t))
        _gate(results, "G5 标注一致性", "Cohen's Kappa（感染状态/内镜分层）",
              " / ".join(f"{lt}={kt:.3f}" for lt, kt in kappa_by_type.items()),
              "感染状态 ≥0.85 / 内镜 ≥0.75", kappa_ok)
        arb_closed = bool((dbl.loc[dbl["disagree"], "arbitrate_result"]
                           .astype(str).str.len() > 0).all())
        _gate(results, "G5 标注一致性", "分歧仲裁闭环率", "100%" if arb_closed else "未闭环",
              "100%", bool(arb_closed))

    # ── 月度六项指标（质量看板固定口径） ──
    metrics = {
        "授权齐备率（检测记录）": f"{auth_rate:.2%}",
        "主索引唯一率": f"{uniq_rate:.2%}",
        "结果回传率": f"{v['valid_cond_returned'].mean():.2%}" if "valid_cond_returned" in v else "—",
        "关键字段完整率": f"{1 - max(miss_v, miss_r):.2%}",
        "灰区复检闭环率": f"{grey_rate:.2%}",
        "标注一致率（分类型最小）": f"{agree:.2%}" if len(dbl) else "未认证",
        "标注 Kappa（分类型最小）": f"{min(kappa_by_type.values()):.3f}" if kappa_by_type else "—",
        "有效人份占比": f"{vp_rate:.2%}",
    }
    return results, metrics


def certificate_payload(batch_id: str, results: list[dict], metrics: dict,
                        created_at: datetime) -> str:
    return json.dumps({
        "batch_id": batch_id, "results": results, "metrics": metrics,
        "created_at": created_at.isoformat(),
    }, ensure_ascii=False, sort_keys=True)


def certificate_hash(batch_id: str, results: list[dict], metrics: dict,
                     created_at: datetime) -> str:
    return hashlib.sha256(
        certificate_payload(batch_id, results, metrics, created_at).encode()).hexdigest()


async def persist_gate_run(db: AsyncSession, batch_id: str, results: list[dict],
                           metrics: dict) -> HpcvGateRun:
    """门禁结果入库并签发证书（sha256 串联存证链）。"""
    now = datetime.now(UTC)
    passed = sum(1 for r in results if r["passed"])
    last = (await db.execute(
        select(HpcvGateRun).where(HpcvGateRun.event_hash.isnot(None))
        .order_by(HpcvGateRun.created_at.desc()).limit(1))).scalar_one_or_none()
    cert = certificate_hash(batch_id, results, metrics, now)
    run = HpcvGateRun(
        id=str(uuid.uuid4()), batch_id=batch_id,
        results=json.dumps(results, ensure_ascii=False),
        passed_count=passed, total_count=len(results),
        metrics=json.dumps(metrics, ensure_ascii=False),
        certificate_hash=cert,
        prev_hash=last.event_hash if last else "0" * 64,
    )
    run.event_hash = hashlib.sha256(
        (run.prev_hash + cert).encode()).hexdigest()
    db.add(run)
    await db.commit()
    return run


def run_to_dict(run: HpcvGateRun) -> dict:
    return {
        "id": run.id, "batch_id": run.batch_id,
        "results": run.results_json, "passed_count": run.passed_count,
        "total_count": run.total_count, "metrics": run.metrics_json,
        "certificate_hash": run.certificate_hash,
        "prev_hash": run.prev_hash, "event_hash": run.event_hash,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "all_passed": run.passed_count == run.total_count,
    }
