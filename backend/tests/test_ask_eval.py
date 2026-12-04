"""T3 Ask-数链质量评估测试（app/services/ask_eval.py + 评估集 + 证据透明接线）：

验收标准（下一步提升计划 #5）：
- 评估集完整性：≥60 条、expected_query 全法、兜底项存在；
- 评分模块：完美结果满分 / 错配零分 / 权重合计 1.0；
- 确定性基线：关键词模式全量跑通，意图命中率 ≥95%（验收线）；
- 证据透明页接线：ask_eval 项可读基线结果。
"""

import json
import os
import sys

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models import Base, User  # noqa: E402
from app.services import ask_eval  # noqa: E402

# 演示患者（P0-2 参数抽取的姓名值域；与 scripts/evaluate_ask_chain.py 种子一致）
DEMO_PATIENTS = ["张阿姨", "李大爷", "王先生", "赵女士", "陈同学",
                 "刘阿姨", "周先生", "吴女士", "孙大爷", "郑先生"]


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(engine, class_=AsyncSession,
                                 expire_on_commit=False)()
    for i, name in enumerate(DEMO_PATIENTS, start=1):
        session.add(User(id=i, name=name, age=60,
                         gender="女" if ("阿姨" in name or "女士" in name) else "男",
                         city="温州", insurance_type="职工医保", employee_status="退休"))
    await session.commit()
    yield session
    await session.close()
    await engine.dispose()


def test_eval_set_integrity():
    """评估集 ≥60 条、expected_query 全法、含兜底项、must_contain 为列表。"""
    data = ask_eval.load_eval_set()
    items = data["items"]
    assert len(items) >= 60
    valid = {q.key for q in ask_eval.ask_module.ONTOLOGY_QUERIES} | {"fallback"}
    assert all(i["expected_query"] in valid for i in items)
    assert any(i["expected_query"] == "fallback" for i in items), "必须含兜底项"
    assert all(i.get("must_contain") is None or isinstance(i.get("must_contain"), list)
               for i in items)
    assert all(i.get("expected_params") is None or isinstance(i.get("expected_params"), dict)
               for i in items), "expected_params 须为 dict 或缺省"
    assert sum(data["scoring"].values()) == pytest.approx(1.0)


def test_score_item_perfect_and_wrong():
    q = next(q for q in ask_eval.ask_module.ONTOLOGY_QUERIES if q.key == "market_flow")
    item = {"id": "x", "expected_query": "market_flow", "must_contain": ["交易"]}
    perfect = {"ontology_trace": {"matched": "market_flow", "mode": "keyword",
                                  "objects": list(q.objects)},
               "answer_summary": "数据产品交易统计…", "result_table": {"rows": []}}
    s = ask_eval.score_item(item, perfect)
    assert s["total"] == 1.0 and s["intent"] == 1.0

    wrong = {"ontology_trace": {"matched": "condition_sources", "mode": "semantic",
                                "objects": []},
             "answer_summary": "诊断来源…", "result_table": {"rows": []}}
    s2 = ask_eval.score_item(item, wrong)
    assert s2["intent"] == 0.0 and s2["objects"] == 0.0
    assert s2["params"] == 1.0  # 无 expected_params → 参数分空缺记满分（不计罚）
    assert s2["total"] <= 0.3

    # 参数分：带 expected_params 的条目，抽取全对=1.0 / 全错=0.0（多字段按并集比例）
    pitem = {"id": "p", "expected_query": "patient_journey",
             "expected_params": {"patient": "张阿姨"}}
    ptrace = {"matched": "patient_journey", "mode": "router",
              "objects": [], "params": {"patient": "张阿姨"}}
    assert ask_eval.score_item(pitem, {"ontology_trace": ptrace})["params"] == 1.0
    ptrace_half = dict(ptrace, params={"patient": "李大爷"})
    assert ask_eval.score_item(pitem, {"ontology_trace": ptrace_half})["params"] == 0.0
    ptrace_empty = dict(ptrace, params={})
    assert ask_eval.score_item(pitem, {"ontology_trace": ptrace_empty})["params"] == 0.0

    fallback_item = {"id": "y", "expected_query": "fallback", "must_contain": []}
    s3 = ask_eval.score_item(fallback_item, {"ontology_trace": {"matched": None}})
    assert s3["total"] == 1.0


@pytest.mark.asyncio
async def test_run_eval_deterministic_baseline(db):
    """确定性基线（关键词模式）：全量跑通且意图命中率 ≥95%（验收线）。"""
    report = await ask_eval.run_eval(db, llm=None, use_semantic=False)
    s = report["summary"]
    assert s["items"] >= 60
    assert s["intent_accuracy"] >= 0.95, f"基线意图命中率不足：{s}"
    assert s["overall"] >= 0.9
    # 逐项明细齐全
    assert len(report["details"]) == s["items"]


@pytest.mark.asyncio
async def test_eval_result_wired_into_evidence():
    """证据透明页读取基线结果文件（存在→数值，缺失→待评估指引）。"""
    from app.services import evidence

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            report = await evidence.evidence_report(session)
    finally:
        await engine.dispose()
    keys = {i["key"] for i in report["items"]}
    assert "ask_eval" in keys
    item = next(i for i in report["items"] if i["key"] == "ask_eval")
    assert item["reproducible"] is True
    assert "evaluate_ask_chain" in item["source"]
