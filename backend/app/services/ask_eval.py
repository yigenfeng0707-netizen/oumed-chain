"""Ask-数链质量评估（T3 · 对标 structure_eval 的评估集做法）。

评估集：data/ask_eval_set.json（60+ 条标注问答对，7 个本体语义查询 + 兜底）。
三项评分：意图命中率（matched == expected）/ 对象覆盖（traversed CDM 对象齐全）/
回答命中（must_contain 关键词出现在摘要或结果表）。总分为加权平均。

用途：每次改动 Ask-数链（目录/匹配/SQL）后跑 scripts/evaluate_ask_chain.py，
基线分数写入证据透明页——「结果如何验证和治理」的落地。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.data_lake import engine as dl_engine
from app.services.ontology import ask as ask_module
from app.services.ontology.schema import CDM_OBJECTS

logger = logging.getLogger(__name__)

# 评估集与结果文件（项目根 data/ 与 backend/）
_EVAL_SET_PATH = Path(__file__).resolve().parents[3] / "data" / "ask_eval_set.json"
_RESULT_PATH = Path(__file__).resolve().parents[2] / "ask_eval_result.json"

# 与评估集 scoring 字段一致的权重（P0-2 起四项：意图/参数/对象/回答）
WEIGHTS = {"intent": 0.4, "params": 0.3, "objects": 0.15, "answer": 0.15}


def load_eval_set() -> dict:
    """加载评估集（含完整性校验）。"""
    data = json.loads(_EVAL_SET_PATH.read_text(encoding="utf-8"))
    items = data.get("items") or []
    if len(items) < 60:
        raise ValueError(f"评估集条目不足：{len(items)} < 60")
    valid_keys = {q.key for q in ask_module.ONTOLOGY_QUERIES} | {"fallback"}
    bad = [i["id"] for i in items if i.get("expected_query") not in valid_keys]
    if bad:
        raise ValueError(f"评估集含非法 expected_query：{bad}")
    return data


def score_item(item: dict, result: dict) -> dict:
    """对单条评估项打分（intent / objects / answer / total，均 0-1）。"""
    trace = result.get("ontology_trace") or {}
    matched = trace.get("matched")
    expected = item["expected_query"]

    if expected == "fallback":
        intent = 1.0 if matched is None else 0.0
        objects_score = 1.0 if matched is None else 0.0
    else:
        intent = 1.0 if matched == expected else 0.0
        if matched == expected:
            expected_objects = set(
                q.objects for q in ask_module.ONTOLOGY_QUERIES if q.key == expected)
            expected_objects = next(iter(expected_objects)) if expected_objects else set()
            hit = sum(1 for o in expected_objects if o in (trace.get("objects") or []))
            objects_score = hit / len(expected_objects) if expected_objects else 1.0
        else:
            objects_score = 0.0

    must = item.get("must_contain") or []
    if must:
        haystack = result.get("answer_summary") or ""
        rows = (result.get("result_table") or {}).get("rows") or []
        haystack += json.dumps(rows, ensure_ascii=False, default=str)
        answer = 1.0 if any(k in haystack for k in must) else 0.0
    else:
        answer = 1.0

    # 参数分（P0-2）：无 expected_params 的条目记 1.0（不涉参数，不计罚）；
    # 有则按「字段并集逐字段比对」打分（抽取与期望的键值全对=1.0）
    expected_params = item.get("expected_params")
    if expected_params is None:
        params_score = 1.0
    else:
        extracted = trace.get("params") or {}
        keys = set(str(k) for k in expected_params) | set(str(k) for k in extracted)
        if keys:
            hit = sum(1 for k in keys
                      if str(extracted.get(k, "")).strip() == str(expected_params.get(k, "")).strip())
            params_score = hit / len(keys)
        else:
            params_score = 1.0

    total = (WEIGHTS["intent"] * intent + WEIGHTS["params"] * params_score
             + WEIGHTS["objects"] * objects_score + WEIGHTS["answer"] * answer)
    return {"id": item["id"], "expected": expected, "matched": matched,
            "mode": trace.get("mode"), "intent": round(intent, 2),
            "params": round(params_score, 2),
            "objects": round(objects_score, 2), "answer": round(answer, 2),
            "total": round(total, 2)}


async def run_eval(session: AsyncSession, llm=None, use_semantic: bool = True,
                   user_id: str | None = None, elevated: bool = True) -> dict:
    """跑完整评估集（默认禁用语义层以获得确定性基线；LLM 可选）。"""
    data = load_eval_set()
    items = data["items"]

    if not use_semantic:
        original = ask_module.match_ontology_query_semantic
        ask_module.match_ontology_query_semantic = lambda message, embed_fn=None: (None, 0.0)
    else:
        original = None

    try:
        details = []
        for item in items:
            try:
                result = await ask_module.ask_chain(
                    session, item["question"], llm=llm, user_id=user_id,
                    elevated=elevated, fallback=dl_engine._smart_query_impl)
                details.append(score_item(item, result))
            except Exception as e:  # noqa: BLE001
                logger.error("评估项执行失败 %s: %s", item["id"], e)
                details.append({"id": item["id"], "expected": item["expected_query"],
                                "matched": "error", "mode": "error",
                                "intent": 0.0, "objects": 0.0, "answer": 0.0, "total": 0.0})
    finally:
        if original is not None:
            ask_module.match_ontology_query_semantic = original

    n = len(details) or 1
    param_items = [d for d in details if d.get("params") is not None]
    summary = {
        "items": n,
        "intent_accuracy": round(sum(d["intent"] for d in details) / n, 4),
        "param_accuracy": round(sum(d["params"] for d in param_items) / len(param_items), 4)
        if param_items else None,
        "object_coverage": round(sum(d["objects"] for d in details) / n, 4),
        "answer_hit_rate": round(sum(d["answer"] for d in details) / n, 4),
        "overall": round(sum(d["total"] for d in details) / n, 4),
        "by_query": {},
    }
    for d in details:
        key = d["expected"]
        agg = summary["by_query"].setdefault(key, {"n": 0, "intent": 0.0})
        agg["n"] += 1
        agg["intent"] = round((agg["intent"] * (agg["n"] - 1) + d["intent"]) / agg["n"], 4)

    return {
        "version": data.get("version"),
        "summary": summary,
        "details": details,
        "note": "确定性基线（关键词匹配、语义层可关）；语义层机制见 tests/test_ask_semantic.py",
    }


def save_result(report: dict) -> Path:
    _RESULT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                            encoding="utf-8")
    return _RESULT_PATH
