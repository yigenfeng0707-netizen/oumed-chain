#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HPCV-GV1.0 专病数据集种子脚本
=============================
五源 CSV（data/hpcv/raw）→ 管线加工（主索引 R1-R4 / 有效人份 / S1-S5 / E1-E5 /
双标一裁）→ 落库 → 从库读回 → G0-G5 门禁 → 门禁证书入存证链。

与 POST /api/hpcv/pipeline/run 同一编排（store.run_and_verify），结果可复现：
种子固定（42），数字与燎原课题演示数据逐项一致（跨项目可对账）。

用法：cd backend && python scripts/seed_hpcv.py
"""

import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


async def main() -> None:
    from app.database import init_db, async_session
    from app.services.hpcv import store

    await init_db()
    async with async_session() as db:
        summary = await store.run_and_verify(db)

    counts = summary["counts"]
    gate = summary["gate_run"]
    print("=== HPCV-GV1.0 种子完成 ===")
    print(f"落库: 居民 {counts['residents']} / 检测 {counts['visits']} / 内镜 {counts['endoscopies']} / "
          f"治疗 {counts['treatments']} / 随访 {counts['followups']} / 标注 {counts['labels']} / "
          f"授权 {counts['consents']} / 合并日志 {counts['merge_log']} / ADS {counts['ads']}")
    print(f"主索引: 合并前 {summary['persons_count']} → {counts['residents']} 人"
          f"（待核 {summary['pending_count']}）")
    print(f"感染状态: {summary['s_distribution']}")
    print(f"内镜分级: {summary['e_distribution']}")
    print(f"门禁: {gate['passed_count']}/{gate['total_count']} 通过"
          f"{'，证书 ' + gate['certificate_hash'][:16] + '…' if gate['all_passed'] else '（存在不通过项）'}")
    for k, v in summary["metrics"].items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    asyncio.run(main())
