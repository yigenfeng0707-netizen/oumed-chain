#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""医疗知识库检索评测（医疗知识库一期）：R@3 / MRR / 分类型统计。

对齐 SAG-Wiki 实测口径：给一个问题，正确文档能否排进前 3（R@3）；
再算首个正确文档名次的倒数（MRR）。评测集 data/kb_eval_set.json。

用法：
    python scripts/kb_eval.py                 # 全量 50 题
    python scripts/kb_eval.py --top-k 5      # 改 R@K
    python scripts/kb_eval.py --min-r3 0.85  # 门禁模式（低于阈值 exit 1）

说明：
- 向量检索首次运行需下载 ONNX 嵌入模型（~83MB，平台镜像已预置）
- 本脚本只读（评测不影响索引）；知识库为空时先自动播种
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.config import settings  # noqa: E402
from app.services.knowledge_base import KnowledgeBase  # noqa: E402

EVAL_JSON = PROJECT_ROOT.parent / "data" / "kb_eval_set.json"


async def run(top_k: int, min_r3: float | None) -> int:
    eval_data = json.loads(EVAL_JSON.read_text(encoding="utf-8"))
    questions = eval_data["questions"]
    print(f"评测集：{len(questions)} 题（top_k={top_k}）\n")

    kb = KnowledgeBase(embedding_api_key="", embedding_base_url="", embedding_model="")
    await kb.initialize(persist_dir=settings.CHROMA_PERSIST_DIR)
    stats = await kb.get_stats()
    if stats.get("total_chunks", 0) == 0:
        print("Chroma 为空，从 data/policy_knowledge.json 播种（双索引）...")
        await kb.load_from_json(str(PROJECT_ROOT.parent / "data" / "policy_knowledge.json"))

    hits3 = 0
    mrr_total = 0.0
    by_type: dict[str, dict] = {}
    misses: list[dict] = []
    t0 = time.time()

    for i, item in enumerate(questions):
        q = item["q"]
        expected = set(item["expected"])
        typ = item.get("type", "direct")
        results = await kb.search(q, top_k=top_k, min_score=0.0)
        got_docs = [r.metadata.get("doc_id", "") for r in results]
        rank = next((j + 1 for j, d in enumerate(got_docs) if d in expected), None)
        r3 = 1 if rank is not None and rank <= top_k else 0
        mrr = (1.0 / rank) if rank else 0.0
        hits3 += r3
        mrr_total += mrr
        stat = by_type.setdefault(typ, {"n": 0, "hits3": 0, "mrr": 0.0})
        stat["n"] += 1
        stat["hits3"] += r3
        stat["mrr"] += mrr
        if not r3:
            misses.append({"q": q, "expected": item["expected"], "got": got_docs[:3]})
        if (i + 1) % 10 == 0:
            print(f"  进度 {i + 1}/{len(questions)}（累计 R@{top_k}={hits3 / (i + 1):.2f}）")

    elapsed = time.time() - t0
    n = len(questions)
    print(f"\n===== 评测结果（耗时 {elapsed:.1f}s）=====")
    print(f"总体: R@{top_k} = {hits3 / n:.3f}  MRR = {mrr_total / n:.3f}")
    for typ, stat in sorted(by_type.items()):
        print(f"  {typ:<10} n={stat['n']:<3} R@{top_k}={stat['hits3'] / stat['n']:.3f} "
              f"MRR={stat['mrr'] / stat['n']:.3f}")
    if misses:
        print(f"\n未命中 {len(misses)} 题：")
        for m in misses[:10]:
            print(f"  Q: {m['q']}\n     期望 {m['expected']}，实际 {m['got']}")

    if min_r3 is not None:
        r3 = hits3 / n
        if r3 < min_r3:
            print(f"\n❌ R@{top_k}={r3:.3f} 低于门禁 {min_r3}")
            return 1
        print(f"\n✅ R@{top_k}={r3:.3f} 达到门禁 {min_r3}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="医疗知识库检索评测")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--min-r3", type=float, default=None, help="R@K 门禁（低于则 exit 1）")
    args = parser.parse_args()
    return asyncio.run(run(args.top_k, args.min_r3))


if __name__ == "__main__":
    sys.exit(main())
