"""医疗知识库评估闭环（三期）周报与门禁测试（app/services/kb_report.py）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.kb_report import evaluate_gates, render_weekly_report  # noqa: E402

FAST = {
    "mode": "fast", "n": 50, "R@K": 0.9, "MRR": 0.82,
    "by_type": {"direct": {"n": 24, "R@K": 0.96, "MRR": 0.9},
                "paraphrase": {"n": 26, "R@K": 0.85, "MRR": 0.74}},
    "degraded_count": 0, "citation_coverage": 1.0, "citation_precision": 0.45,
    "uncited_answer_rate": 0.0, "not_covered_rate": 0.0,
    "generated_at": "2026-12-18 10:00:00",
}

SLOW_OK = {
    "mode": "evidence", "n": 50, "R@K": 0.92, "MRR": 0.88,
    "by_type": {"direct": {"n": 24, "R@K": 0.96, "MRR": 0.92},
                "paraphrase": {"n": 26, "R@K": 0.91, "MRR": 0.85}},
    "degraded_count": 0, "degraded_all": False,
    "latency_p50_s": 4.2, "latency_p95_s": 8.5,
    "citation_coverage": 1.0, "citation_precision": 0.6,
    "uncited_answer_rate": 0.0, "not_covered_rate": 0.0,
    "generated_at": "2026-12-18 11:00:00",
}

SLOW_DEGRADED = {
    "mode": "evidence", "n": 2, "R@K": 1.0, "MRR": 1.0,
    "by_type": {"direct": {"n": 2, "R@K": 1.0, "MRR": 1.0}},
    "degraded_count": 2, "degraded_all": True,
    "latency_p50_s": 18.6, "latency_p95_s": 18.6,
    "uncited_answer_rate": 0.0,
    "generated_at": "2026-12-18 09:00:00",
}


def test_gates_fast_pass_slow_valid():
    gates = evaluate_gates([("fast.json", FAST), ("slow.json", SLOW_OK)])
    by_name = {g["name"]: g for g in gates}
    assert by_name["一期·快路 R@3"]["passed"] is True
    assert by_name["二期·慢路难题(paraphrase) R@3"]["passed"] is True
    assert by_name["二期·慢路 P95 延迟(s)"]["passed"] is True
    assert by_name["三期·无来源回答占比（幻觉率代理）"]["passed"] is True


def test_gates_slow_all_degraded_not_effective():
    gates = evaluate_gates([("fast.json", FAST), ("slow.json", SLOW_DEGRADED)])
    slow_gates = [g for g in gates if g["name"].startswith("二期")]
    assert all(g["passed"] is None for g in slow_gates)
    assert all("降级" in g["note"] for g in slow_gates)


def test_gates_slow_failing_paraphrase_and_p95():
    bad = dict(SLOW_OK)
    bad["by_type"] = {"direct": {"n": 24, "R@K": 0.95, "MRR": 0.9},
                      "paraphrase": {"n": 26, "R@K": 0.80, "MRR": 0.7}}
    bad["latency_p95_s"] = 12.0
    gates = {g["name"]: g for g in evaluate_gates([("fast.json", FAST), ("slow.json", bad)])}
    assert gates["二期·慢路难题(paraphrase) R@3"]["passed"] is False
    assert gates["二期·慢路 P95 延迟(s)"]["passed"] is False


def test_gates_uncited_rate_gate():
    bad = dict(FAST, generated_at="2026-12-18 12:00:00", uncited_answer_rate=0.1)
    gates = {g["name"]: g for g in evaluate_gates([("fast.json", bad)])}
    assert gates["三期·无来源回答占比（幻觉率代理）"]["passed"] is False


def test_gates_missing_slow_shows_pending():
    gates = evaluate_gates([("fast.json", FAST)])
    slow_gates = [g for g in gates if g["name"].startswith("二期")]
    assert all(g["passed"] is None for g in slow_gates)


def test_render_weekly_report_markdown():
    report = render_weekly_report(
        [("kb_eval_fast_result.json", FAST), ("kb_eval_slow_result.json", SLOW_OK)],
        date_str="2026-12-18")
    assert "# 医疗知识库评测周报（2026-12-18）" in report
    assert "| kb_eval_fast_result.json | 快路 | 50 | 0.900 |" in report
    assert "| kb_eval_slow_result.json | 慢路 | 50 | 0.920 |" in report
    assert "✅ 通过" in report
    assert "已出结果的门禁全部通过" in report


def test_render_report_with_degraded_slow_mentions_pending():
    report = render_weekly_report(
        [("fast.json", FAST), ("slow.json", SLOW_DEGRADED)], date_str="2026-12-18")
    assert "⏸ 不生效" in report
    assert "慢路全部降级" in report
