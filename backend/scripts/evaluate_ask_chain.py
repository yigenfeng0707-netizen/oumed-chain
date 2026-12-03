"""Ask-数链质量评估脚本（T3 验收：基线分数可复现）。

运行：cd backend && python scripts/evaluate_ask_chain.py [--semantic]
默认确定性基线（关键词匹配、语义层关闭）；--semantic 启用向量召回层。
结果写入 backend/ask_eval_result.json 并打印报告。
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
    from app.services import ask_eval

    use_semantic = "--semantic" in sys.argv

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        report = await ask_eval.run_eval(session, llm=None, use_semantic=use_semantic)

    s = report["summary"]
    print("=" * 72)
    print(f"Ask-数链质量评估（{s['items']} 条，语义层 {'开' if use_semantic else '关'}）")
    print("=" * 72)
    print(f"意图命中率:   {s['intent_accuracy']:.1%}")
    print(f"对象覆盖:     {s['object_coverage']:.1%}")
    print(f"回答命中率:   {s['answer_hit_rate']:.1%}")
    print(f"综合得分:     {s['overall']:.1%}")
    print("-" * 72)
    for key, agg in sorted(s["by_query"].items()):
        print(f"  {key:24s} 意图命中率 {agg['intent']:.0%}  (n={agg['n']})")
    fails = [d for d in report["details"] if d["intent"] < 1.0]
    if fails:
        print("-" * 72)
        print("未命中项：")
        for d in fails:
            print(f"  {d['id']}: expected={d['expected']} matched={d['matched']} mode={d['mode']}")
    await engine.dispose()

    out = ask_eval.save_result(report)
    print(f"\n结果已写入：{out}")


if __name__ == "__main__":
    asyncio.run(main())
