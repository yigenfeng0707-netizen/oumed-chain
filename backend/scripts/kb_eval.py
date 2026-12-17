#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""医疗知识库检索评测：快路（一期）与慢路（二期）R@3 / MRR / 分类型 / 延迟。

对齐 SAG-Wiki 实测口径：给一个问题，正确文档能否排进前 3（R@3）；
再算首个正确文档名次的倒数（MRR）。评测集 data/kb_eval_set.json。

用法：
    python scripts/kb_eval.py                          # 快路全量 50 题
    python scripts/kb_eval.py --evidence               # 慢路（决策模型判证据 + 多跳，需可用 LLM）
    python scripts/kb_eval.py --evidence --limit 10    # 小样本冒烟
    python scripts/kb_eval.py --evidence --out slow_path_result.json
    python scripts/kb_eval.py --min-r3 0.85            # 门禁模式（低于阈值 exit 1）

验收口径（docs/医疗知识库完整方案.md §7）：
- 一期快路：R@3 ≥ 0.85
- 二期慢路：难题（paraphrase）R@3 ≥ 0.90，慢路 P95 延迟 ≤ 10s

说明：
- 向量检索首次运行需下载 ONNX 嵌入模型（~83MB，平台镜像已预置）
- 本脚本只读（评测不影响索引）；知识库为空时先自动播种
- 慢路依赖真实 LLM 网关：若全部题目判别降级（网关余额/配额/网络异常），
  exit 2，不会把降级结果伪装成慢路指标
"""

import argparse
import asyncio
import json
import math
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.config import settings  # noqa: E402
from app.services.knowledge_base import KnowledgeBase, format_citation  # noqa: E402

EVAL_JSON = PROJECT_ROOT.parent / "data" / "kb_eval_set.json"


def _build_llm():
    """按平台配置构造 LLM 服务（主力 + 备选），不可用返回 None。"""
    from app.services.llm_service import LLMService

    llm = LLMService(
        settings.LLM_API_KEY, settings.LLM_BASE_URL, settings.LLM_MODEL,
        settings.DASHSCOPE_API_KEY, settings.DASHSCOPE_BASE_URL, settings.DASHSCOPE_MODEL,
    )
    return llm if llm.is_available else None


def _p95(latencies: list[float]) -> float:
    if not latencies:
        return 0.0
    ordered = sorted(latencies)
    idx = min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[idx]


async def run(top_k: int, min_r3: float | None, evidence: bool = False,
              limit: int | None = None, hops: int = 1, out: str | None = None,
              min_paraphrase_r3: float | None = None,
              max_p95: float | None = None) -> int:
    eval_data = json.loads(EVAL_JSON.read_text(encoding="utf-8"))
    questions = eval_data["questions"]
    if limit:
        questions = questions[:limit]
    mode_label = "慢路·判证据+多跳" if evidence else "快路·三路RRF"
    print(f"评测集：{len(questions)} 题（top_k={top_k}，{mode_label}）\n")

    llm = None
    if evidence:
        llm = _build_llm()
        if llm is None:
            print("❌ 慢路评测需要可用的 LLM 网关（LLM_API_KEY/DASHSCOPE_API_KEY 均为空）")
            return 2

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
    latencies: list[float] = []
    degraded_count = 0
    details: list[dict] = []
    # 评估闭环（三期）引用/幻觉指标：
    # - 引用正确率 = 引用指向标准答案文档的次数 / 全部引用文档次数
    # - 无来源回答占比（幻觉率代理）= 有检索结果却没有任何有效引用（缺标题）的题占比
    # - 未覆盖声明占比 = 检索为空（应答「知识库未覆盖」不计幻觉）的题占比
    cited_total = 0
    cited_correct = 0
    items_with_results = 0
    items_with_valid_citation = 0
    uncited_answer = 0
    t0 = time.time()

    for i, item in enumerate(questions):
        q = item["q"]
        expected = set(item["expected"])
        typ = item.get("type", "direct")
        degraded = False
        if evidence:
            t = time.perf_counter()
            ev = await kb.search_evidence(q, top_k=top_k, llm=llm, hops=hops)
            latencies.append(time.perf_counter() - t)
            results = ev["results"]
            degraded = bool(ev.get("degraded"))
            degraded_count += int(degraded)
        else:
            results = await kb.search(q, top_k=top_k, min_score=0.0)
        got_docs = [r.metadata.get("doc_id", "") for r in results]
        citations = [format_citation(r) for r in results]
        valid_citations = [
            c for r, c in zip(results, citations)
            if (r.title or "").strip() and c.startswith("《") and c != "《》"
        ]
        if results:
            items_with_results += 1
            cited_total += len(results)
            cited_correct += sum(1 for d in got_docs if d in expected)
            if valid_citations:
                items_with_valid_citation += 1
            else:
                uncited_answer += 1
        rank = next((j + 1 for j, d in enumerate(got_docs) if d in expected), None)
        r3 = 1 if rank is not None and rank <= top_k else 0
        mrr = (1.0 / rank) if rank else 0.0
        hits3 += r3
        mrr_total += mrr
        stat = by_type.setdefault(typ, {"n": 0, "hits3": 0, "mrr": 0.0})
        stat["n"] += 1
        stat["hits3"] += r3
        stat["mrr"] += mrr
        item_detail = {"q": q, "type": typ, "expected": item["expected"],
                       "got": got_docs, "hit": bool(r3), "mrr": mrr,
                       "degraded": degraded, "citations": citations,
                       "cited_docs": got_docs,
                       "uncited": bool(results) and not valid_citations}
        if evidence:
            item_detail["latency_s"] = round(latencies[-1], 2)
        details.append(item_detail)
        if not r3:
            misses.append({"q": q, "expected": item["expected"], "got": got_docs[:3]})
        if (i + 1) % 10 == 0:
            print(f"  进度 {i + 1}/{len(questions)}（累计 R@{top_k}={hits3 / (i + 1):.2f}）")

    elapsed = time.time() - t0
    n = len(questions)
    result = {
        "mode": "evidence" if evidence else "fast",
        "top_k": top_k,
        "hops": hops if evidence else 0,
        "n": n,
        "R@K": round(hits3 / n, 4) if n else 0.0,
        "MRR": round(mrr_total / n, 4) if n else 0.0,
        "by_type": {
            typ: {"n": st["n"], "R@K": round(st["hits3"] / st["n"], 4),
                  "MRR": round(st["mrr"] / st["n"], 4)}
            for typ, st in sorted(by_type.items())
        },
        "degraded_count": degraded_count,
        "elapsed_s": round(elapsed, 1),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        # 评估闭环（三期）：引用与幻觉指标
        "citation_coverage": round(items_with_valid_citation / items_with_results, 4)
        if items_with_results else 0.0,
        "citation_precision": round(cited_correct / cited_total, 4)
        if cited_total else None,
        "uncited_answer_rate": round(uncited_answer / n, 4) if n else 0.0,
        "not_covered_rate": round(
            sum(1 for d in details if not d.get("got") and not d.get("citations")) / n, 4)
        if n else 0.0,
    }
    if evidence:
        ordered_lat = sorted(latencies)
        result["latency_p50_s"] = round(ordered_lat[len(ordered_lat) // 2], 2) if ordered_lat else 0.0
        result["latency_p95_s"] = round(_p95(latencies), 2)
        result["latency_max_s"] = round(max(latencies), 2) if latencies else 0.0
        result["degraded_all"] = degraded_count == n
        result["items"] = details

    print(f"\n===== 评测结果（{mode_label}，耗时 {elapsed:.1f}s）=====")
    print(f"总体: R@{top_k} = {hits3 / n:.3f}  MRR = {mrr_total / n:.3f}")
    for typ, stat in sorted(by_type.items()):
        print(f"  {typ:<10} n={stat['n']:<3} R@{top_k}={stat['hits3'] / stat['n']:.3f} "
              f"MRR={stat['mrr'] / stat['n']:.3f}")
    prec = result["citation_precision"]
    print(f"引用: 覆盖率={result['citation_coverage']:.3f} "
          f"正确率={prec if prec is not None else '—'} "
          f"无来源回答占比={result['uncited_answer_rate']:.3f} "
          f"未覆盖占比={result['not_covered_rate']:.3f}")
    if evidence:
        print(f"慢路延迟: p50={result['latency_p50_s']:.2f}s  "
              f"p95={result['latency_p95_s']:.2f}s  max={result['latency_max_s']:.2f}s")
        if result["degraded_all"]:
            print(f"❌ 慢路全部降级（{degraded_count}/{n} 题判别调用失败）——"
                  "请检查 LLM 网关余额/配额/网络；本次结果等同快路，不可作慢路指标")
        elif degraded_count:
            print(f"⚠️ 慢路部分降级 {degraded_count}/{n} 题（降级题按快路候选计）")
    if misses:
        print(f"\n未命中 {len(misses)} 题：")
        for m in misses[:10]:
            print(f"  Q: {m['q']}\n     期望 {m['expected']}，实际 {m['got']}")

    if out:
        out_path = Path(out)
        if not out_path.is_absolute():
            out_path = PROJECT_ROOT / out_path
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n结果已写入 {out_path}")

    if evidence and degraded_count == n:
        return 2

    failed = False
    if min_r3 is not None:
        r3 = hits3 / n
        if r3 < min_r3:
            print(f"\n❌ R@{top_k}={r3:.3f} 低于门禁 {min_r3}")
            failed = True
        else:
            print(f"\n✅ R@{top_k}={r3:.3f} 达到门禁 {min_r3}")
    if evidence and min_paraphrase_r3 is not None:
        para = by_type.get("paraphrase")
        if para and para["n"]:
            pr3 = para["hits3"] / para["n"]
            if pr3 < min_paraphrase_r3:
                print(f"❌ paraphrase R@{top_k}={pr3:.3f} 低于门禁 {min_paraphrase_r3}")
                failed = True
            else:
                print(f"✅ paraphrase R@{top_k}={pr3:.3f} 达到门禁 {min_paraphrase_r3}")
        else:
            print("⚠️ 评测集中没有 paraphrase 题，跳过难题门禁")
    if evidence and max_p95 is not None:
        p95 = result["latency_p95_s"]
        if p95 > max_p95:
            print(f"❌ 慢路 P95={p95:.2f}s 超过预算 {max_p95}s")
            failed = True
        else:
            print(f"✅ 慢路 P95={p95:.2f}s 在预算 {max_p95}s 内")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="医疗知识库检索评测（快路 / 慢路）")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--min-r3", type=float, default=None, help="R@K 门禁（低于则 exit 1）")
    parser.add_argument("--evidence", action="store_true",
                        help="慢路评测（决策模型判证据 + 多跳，需要可用 LLM 网关）")
    parser.add_argument("--hops", type=int, default=1, help="慢路多跳轮数（默认 1）")
    parser.add_argument("--limit", type=int, default=None, help="只跑前 N 题（冒烟）")
    parser.add_argument("--out", type=str, default=None, help="结果 JSON 输出路径")
    parser.add_argument("--min-paraphrase-r3", type=float, default=None,
                        help="慢路难题（paraphrase）R@K 门禁（二期验收 ≥0.90）")
    parser.add_argument("--max-p95", type=float, default=None,
                        help="慢路 P95 延迟预算秒（二期验收 ≤10）")
    args = parser.parse_args()
    return asyncio.run(run(args.top_k, args.min_r3, evidence=args.evidence,
                           limit=args.limit, hops=args.hops, out=args.out,
                           min_paraphrase_r3=args.min_paraphrase_r3,
                           max_p95=args.max_p95))


if __name__ == "__main__":
    sys.exit(main())
