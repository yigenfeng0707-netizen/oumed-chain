"""标杆场景 KPI 测量脚本（P2-2 验收：每个指标有口径说明与可复现测量脚本）。

运行：cd backend && python scripts/measure_lighthouse.py
输出三场景四段式报告（谁在用/流程怎么变/回写什么/已验证效果 + 口径）。
"""

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("CHAIN_ANCHOR_INTERVAL_HOURS", "0")


async def main():
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.models import Base
    from app.services import lighthouse

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        report = await lighthouse.lighthouse_report(session)

    print("=" * 72)
    print("标杆场景 KPI 测量报告（对标 NHS 灯塔场景 · 四段式）")
    print("=" * 72)
    for s in report["scenarios"]:
        print(f"\n◆ {s['name']}  [{s['counterpart']}]")
        print(f"  谁在用：{s['who_uses']}")
        print(f"  流程怎么变：{s['process_change']}")
        print(f"  回写什么：{s['writeback']}")
        print("  已验证效果：")
        for k in s["kpis"]:
            print(f"    - {k['label']}: {k['value']}{k['unit']}")
            print(f"      口径：{k['caliber']}" + (f"（{k['caveat']}）" if k.get("caveat") else ""))
    print("\n" + report["caveat"])
    await engine.dispose()

    # 机器可读输出
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "lighthouse_report.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"\n机器可读报告已写入：{out}")


if __name__ == "__main__":
    asyncio.run(main())
