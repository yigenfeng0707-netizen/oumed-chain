"""P0-1 判别式路由测试（对标 AgentJev 判别范式）：

验收标准（Agent分层决策升级计划 P0-1）：
- 语料完整性：≥300 条、8 类、train/holdout 不相交、holdout 每类 3 条；
- held-out Top-1 ≥ 90%（验收线；现行语料留出集实测 100%）；
- 门控精度 ≥ 95%（双阈值 max_prob/margin 内的预测正确率）；
- router_match：改写问题命中正确查询（mode=router）；无关问题 skip_llm；
- 降级：语料缺失/未就绪返回 (None, None)，原链路继续；
- 复现性：同 seed 两次训练预测一致；
- 延迟：单次预测 < 10ms（纯 CPU）。
"""

import json
import os
import sys
import time
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models import Base  # noqa: E402
from app.services.ontology import ask as ask_module  # noqa: E402
from app.services.ontology import router as router_module  # noqa: E402
from app.services.ontology.ask import ONTOLOGY_QUERIES, ask_chain  # noqa: E402
from app.services.ontology.router import (  # noqa: E402
    FALLBACK_LABEL,
    AskRouter,
    router_match,
)

_DATA_PATH = Path(__file__).resolve().parents[2] / "data" / "ask_router_data.json"


@pytest.fixture(autouse=True)
def reset_singleton():
    """每个测试重置路由器单例（训练一次缓存的模块级模式）。"""
    router_module.reset_router()
    yield
    router_module.reset_router()


def _load_data() -> dict:
    return json.loads(_DATA_PATH.read_text(encoding="utf-8"))


def _train_router() -> AskRouter:
    router = AskRouter()
    router.train(_load_data())
    return router


# ---------------------------------------------------------------------------
# 语料完整性
# ---------------------------------------------------------------------------

def test_router_data_integrity():
    data = _load_data()
    train, holdout = data["train"], data["holdout"]
    total = len(train) + len(holdout)
    assert total >= 300, f"语料总量不足：{total} < 300"
    classes = set(data["classes"])
    expected = {q.key for q in ONTOLOGY_QUERIES} | {FALLBACK_LABEL}
    assert classes == expected, f"类别不符：{classes ^ expected}"
    train_texts = {it["text"] for it in train}
    holdout_texts = {it["text"] for it in holdout}
    assert not (train_texts & holdout_texts), "train/holdout 相交（泄漏）"
    by_class: dict[str, int] = {}
    for it in holdout:
        by_class[it["label"]] = by_class.get(it["label"], 0) + 1
    assert all(v == 3 for v in by_class.values()), f"holdout 每类应 3 条：{by_class}"


# ---------------------------------------------------------------------------
# 验收测量（held-out）
# ---------------------------------------------------------------------------

def test_holdout_top1_above_acceptance():
    """验收：held-out Top-1 ≥ 90%（现行语料留出集 24 条实测 100%）。"""
    router = _train_router()
    data = _load_data()
    holdout = data["holdout"]
    correct = sum(1 for it in holdout
                  if router.predict(it["text"])["label"] == it["label"])
    acc = correct / len(holdout)
    assert acc >= 0.90, f"held-out Top-1 {acc:.3f} < 0.90"


def test_gate_precision_and_coverage():
    """验收：门控内精度 ≥ 95%；门控覆盖率 ≥ 60%（改写场景）。"""
    router = _train_router()
    data = _load_data()
    holdout = data["holdout"]
    gated = correct = 0
    for it in holdout:
        info = router.predict(it["text"])
        if info and info["gated"]:
            gated += 1
            if info["label"] == it["label"]:
                correct += 1
    assert gated > 0
    precision = correct / gated
    assert precision >= 0.95, f"门控精度 {precision:.3f} < 0.95"
    coverage = gated / len(holdout)
    assert coverage >= 0.60, f"门控覆盖率 {coverage:.3f} < 0.60"


# ---------------------------------------------------------------------------
# router_match 行为
# ---------------------------------------------------------------------------

def test_router_match_paraphrase_hits_query():
    """关键词未命中的改写问题 → 判别直路由（mode=router）。"""
    q, info = router_match("三家医院的表结构一样吗")  # 无任何目录关键词
    assert q is not None and q.key == "source_schema_mapping"
    assert info["mode"] == "router" and info["gated"]
    assert info["prob"] >= router_module.PROB_THRESHOLD


def test_router_match_fallback_skips_llm():
    """高置信无关问题 → 返回 skip_llm，跳过语义/LLM 直达兜底。"""
    q, info = router_match("附近哪里有加油站")
    assert q is None
    assert info is not None and info["skip_llm"] is True
    assert info["label"] == FALLBACK_LABEL


def test_router_match_low_confidence_returns_none():
    """无意义短文本（不在语料分布内）低置信 → (None, None)，原链路继续。"""
    q, info = router_match("asdfgh")
    assert q is None and info is None


def test_keyword_path_unaffected_by_router():
    """关键词可命中的问题仍走 keyword 快路径（路由器不抢词）。"""
    q, score = ask_module.match_ontology_query("三家医院的纳入标准有什么差异？")
    assert q is not None and score > 0


# ---------------------------------------------------------------------------
# ask_chain 集成
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(engine, class_=AsyncSession,
                                 expire_on_commit=False)()
    yield session
    await session.close()
    await engine.dispose()


@pytest.mark.asyncio
async def test_ask_chain_router_mode(db):
    """ask_chain 集成：改写问题经判别路由执行，trace.mode == router 且带概率。"""
    result = await ask_chain(db, "三家医院的表结构一样吗", llm=None)
    trace = result["ontology_trace"]
    assert trace["mode"] == "router"
    assert trace["matched"] == "source_schema_mapping"
    assert trace["router"]["prob"] >= router_module.PROB_THRESHOLD
    assert trace["router"]["probs"]  # Top3 候选概率可见（可解释面板）


@pytest.mark.asyncio
async def test_ask_chain_fallback_with_router_skip(db):
    """无关问题：判别兜底直通 NL2SQL，trace 带 router 信息且 matched 为 None。"""
    result = await ask_chain(db, "帮我查一下附近加油站", llm=None,
                             fallback=None)
    trace = result["ontology_trace"]
    assert trace["matched"] is None
    assert trace["router"]["skip_llm"] is True


# ---------------------------------------------------------------------------
# 降级与复现
# ---------------------------------------------------------------------------

def test_router_degrades_on_missing_data(monkeypatch):
    """语料缺失 → 初始化失败降级，router_match 返回 (None, None)。"""
    monkeypatch.setattr(router_module, "_DATA_PATH", Path("Z:/nonexistent.json"))
    router_module.reset_router()
    q, info = router_match("三家医院的表结构一样吗")
    assert q is None and info is None


def test_training_reproducibility():
    """同 seed 两次训练，holdout 预测完全一致（固定 seed 可复现）。"""
    data = _load_data()
    r1, r2 = AskRouter(), AskRouter()
    r1.train(data)
    r2.train(data)
    for it in data["holdout"][:10]:
        assert r1.predict(it["text"])["label"] == r2.predict(it["text"])["label"]


def test_predict_latency():
    """单次预测 < 10ms（纯 CPU，验收口径）。"""
    router = _train_router()
    texts = ["三家医院的表结构一样吗"] * 100
    start = time.perf_counter()
    for t in texts:
        router.predict(t)
    elapsed_ms = (time.perf_counter() - start) * 1000 / len(texts)
    assert elapsed_ms < 10, f"单次预测 {elapsed_ms:.2f}ms ≥ 10ms"
