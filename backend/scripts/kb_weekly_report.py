#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""医疗知识库评估周报（三期评估闭环）：读取 kb_eval.py 结果 JSON → Markdown 周报。

用法（backend/ 目录下）：
    python scripts/kb_weekly_report.py
    python scripts/kb_weekly_report.py --results kb_eval_fast_result.json kb_eval_slow_result.json
    python scripts/kb_weekly_report.py --out ../docs/医疗知识库评测周报.md --gate

说明：
- 默认扫描 backend/kb_eval_*_result.json；
- --gate 时若有门禁未通过 exit 1（供 CI/定时任务用），默认只生成报告 exit 0。
"""

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.services.kb_report import evaluate_gates, render_weekly_report  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="医疗知识库评测周报生成")
    parser.add_argument("--results", nargs="*", default=None,
                        help="评测结果 JSON 路径（默认扫描 backend/kb_eval_*_result.json）")
    parser.add_argument("--out", default=str(PROJECT_ROOT.parent / "docs" / "医疗知识库评测周报.md"),
                        help="周报 Markdown 输出路径（- = 只打印不写文件）")
    parser.add_argument("--gate", action="store_true",
                        help="门禁模式：有门禁未通过时 exit 1")
    args = parser.parse_args()

    if args.results:
        paths = [Path(p) if Path(p).is_absolute() else PROJECT_ROOT / p for p in args.results]
    else:
        paths = sorted(PROJECT_ROOT.glob("kb_eval_*_result.json"))
    if not paths:
        print("❌ 没有找到评测结果 JSON（先跑 scripts/kb_eval.py --out ...）")
        return 1

    results: list[tuple[str, dict]] = []
    for p in paths:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            print(f"⚠️ 跳过无法解析的结果文件 {p}: {e}")
            continue
        results.append((p.name, data))

    report = render_weekly_report(results)
    print(report)
    if args.out and args.out != "-":
        out = Path(args.out)
        if not out.is_absolute():
            out = PROJECT_ROOT / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8")
        print(f"\n周报已写入 {out}")

    if args.gate:
        gates = evaluate_gates(results)
        failed = [g for g in gates if g["passed"] is False]
        if failed:
            print("❌ 门禁未通过：" + "、".join(g["name"] for g in failed))
            return 1
        print("✅ 已出结果的门禁全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
