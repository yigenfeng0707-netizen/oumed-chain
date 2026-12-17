"""医疗知识库评估闭环（三期）：评测结果 JSON → 周报 Markdown + 验收门禁对照。

对齐 docs/医疗知识库完整方案.md §7 验收口径：
- 一期快路：R@3 ≥ 0.85
- 二期慢路：难题（paraphrase）R@3 ≥ 0.90；P95 延迟 ≤ 10s
- 三期：无来源回答占比（幻觉率代理）< 5%

周报只读评测结果文件（kb_eval.py --out 产出），不触发任何检索/LLM 调用。
"""

from __future__ import annotations

from datetime import date


def _pct(value) -> str:
    if value is None:
        return "—"
    return f"{value:.3f}" if isinstance(value, (int, float)) else str(value)


def _latest_by_mode(results: list[tuple[str, dict]]) -> dict[str, dict]:
    """按模式取最新一份结果（有 generated_at 用时间，否则以列表靠后者为准）。"""
    latest: dict[str, dict] = {}
    for name, r in results:
        if not isinstance(r, dict) or not r.get("mode"):
            continue
        mode = r["mode"]
        if mode not in latest:
            latest[mode] = r
            continue
        prev_ts = str(latest[mode].get("generated_at") or "")
        cur_ts = str(r.get("generated_at") or "")
        if cur_ts >= prev_ts:
            latest[mode] = r
    return latest


def _slow_all_degraded(r: dict) -> bool:
    n = int(r.get("n") or 0)
    return bool(r.get("degraded_all")) or (n > 0 and int(r.get("degraded_count") or 0) >= n)


def evaluate_gates(results: list[tuple[str, dict]]) -> list[dict]:
    """对照验收口径逐项判定。passed=None 表示该门禁当前不生效（如慢路全部降级）。"""
    latest = _latest_by_mode(results)
    fast = latest.get("fast")
    slow = latest.get("evidence")
    gates: list[dict] = []

    # 一期：快路 R@3
    if fast:
        r3 = fast.get("R@K")
        gates.append({
            "name": "一期·快路 R@3",
            "actual": r3, "threshold": 0.85, "op": ">=",
            "passed": bool(r3 is not None and r3 >= 0.85),
            "note": f"n={fast.get('n')}（慢路/快路最新结果）",
        })
    else:
        gates.append({"name": "一期·快路 R@3", "actual": None, "threshold": 0.85,
                      "op": ">=", "passed": None, "note": "尚无快路评测结果"})

    # 二期：慢路难题 R@3 与 P95
    if slow and not _slow_all_degraded(slow):
        para = (slow.get("by_type") or {}).get("paraphrase") or {}
        pr3 = para.get("R@K")
        gates.append({
            "name": "二期·慢路难题(paraphrase) R@3",
            "actual": pr3, "threshold": 0.90, "op": ">=",
            "passed": bool(pr3 is not None and pr3 >= 0.90),
            "note": f"n={para.get('n')}，降级 {slow.get('degraded_count', 0)}/{slow.get('n')}",
        })
        p95 = slow.get("latency_p95_s")
        gates.append({
            "name": "二期·慢路 P95 延迟(s)",
            "actual": p95, "threshold": 10.0, "op": "<=",
            "passed": bool(p95 is not None and p95 <= 10.0),
            "note": f"p50={slow.get('latency_p50_s', '—')}s",
        })
    else:
        note = ("慢路全部降级（LLM 网关不可用），结果等同快路，不作慢路指标"
                if slow else "尚无慢路评测结果（需可用 LLM 网关）")
        gates.append({"name": "二期·慢路难题(paraphrase) R@3", "actual": None,
                      "threshold": 0.90, "op": ">=", "passed": None, "note": note})
        gates.append({"name": "二期·慢路 P95 延迟(s)", "actual": None,
                      "threshold": 10.0, "op": "<=", "passed": None, "note": note})

    # 三期：无来源回答占比（幻觉率代理）——取快路与慢路中较差的一份
    rates = [r.get("uncited_answer_rate") for _, r in results
             if isinstance(r, dict) and r.get("uncited_answer_rate") is not None]
    if rates:
        worst = max(rates)
        gates.append({
            "name": "三期·无来源回答占比（幻觉率代理）",
            "actual": worst, "threshold": 0.05, "op": "<",
            "passed": bool(worst < 0.05),
            "note": f"共 {len(rates)} 份评测结果取最差",
        })
    else:
        gates.append({"name": "三期·无来源回答占比（幻觉率代理）", "actual": None,
                      "threshold": 0.05, "op": "<", "passed": None,
                      "note": "评测结果未包含引用指标（旧版脚本产出）"})
    return gates


def render_weekly_report(results: list[tuple[str, dict]],
                         date_str: str | None = None) -> str:
    """生成周报 Markdown 文本。results: [(文件名或标签, 评测结果 dict), ...]"""
    today = date_str or date.today().isoformat()
    lines: list[str] = [
        f"# 医疗知识库评测周报（{today}）",
        "",
        "> 口径：R@3 / MRR 为文档级检索指标（评测集 `data/kb_eval_set.json`）；"
        "引用覆盖率 = 有结果且有有效引用的题占比；引用正确率 = 引用命中标准答案文档"
        "次数 / 全部引用次数；无来源回答占比（幻觉率代理）= 有检索结果却无有效引用的"
        "题占比；未覆盖占比 = 检索为空（应答「知识库未覆盖」）。",
        "",
        "## 指标总览",
        "",
        "| 来源 | 模式 | 题数 | R@K | MRR | direct R@K | paraphrase R@K "
        "| P50(s) | P95(s) | 降级题 | 引用覆盖率 | 引用正确率 | 无来源回答占比 | 生成时间 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for name, r in results:
        if not isinstance(r, dict):
            continue
        by_type = r.get("by_type") or {}
        direct = (by_type.get("direct") or {}).get("R@K")
        para = (by_type.get("paraphrase") or {}).get("R@K")
        mode = "慢路" if r.get("mode") == "evidence" else "快路"
        lines.append(
            f"| {name} | {mode} | {r.get('n', '—')} | {_pct(r.get('R@K'))} "
            f"| {_pct(r.get('MRR'))} | {_pct(direct)} | {_pct(para)} "
            f"| {_pct(r.get('latency_p50_s'))} | {_pct(r.get('latency_p95_s'))} "
            f"| {r.get('degraded_count', 0)} | {_pct(r.get('citation_coverage'))} "
            f"| {_pct(r.get('citation_precision'))} "
            f"| {_pct(r.get('uncited_answer_rate'))} "
            f"| {r.get('generated_at', '—')} |"
        )

    lines += ["", "## 验收门禁对照（docs/医疗知识库完整方案.md §7）", "",
              "| 门禁 | 实际 | 阈值 | 结论 | 说明 |", "|---|---:|---|:---:|---|"]
    gates = evaluate_gates(results)
    for g in gates:
        if g["passed"] is True:
            verdict = "✅ 通过"
        elif g["passed"] is False:
            verdict = "❌ 未通过"
        else:
            verdict = "⏸ 不生效"
        lines.append(
            f"| {g['name']} | {_pct(g['actual'])} | {g['op']} {g['threshold']} "
            f"| {verdict} | {g.get('note', '')} |")

    failed = [g["name"] for g in gates if g["passed"] is False]
    pending = [g["name"] for g in gates if g["passed"] is None]
    lines += ["", "## 结论", ""]
    if failed:
        lines.append(f"- 未通过门禁 {len(failed)} 项：" + "、".join(failed))
    else:
        lines.append("- 已出结果的门禁全部通过。")
    if pending:
        lines.append("- 暂不生效门禁：" + "、".join(pending))
    lines.append("")
    return "\n".join(lines)
