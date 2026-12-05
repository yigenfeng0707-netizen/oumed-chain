"""Ask-数链判别式路由（P0-1 · 对标 AgentJev「状态进、概率分布出」判别范式）。

在关键词快路径之后插入一层**判别路由**：字符 n-gram TF-IDF + LogisticRegression
（sklearn，已在依赖）对「7 个本体查询 + 兜底」做 8 分类，输出概率分布：
- 高置信命中查询类（max_prob/margin 双门控）→ 直路由，跳过语义与 LLM
  （省一次 LLM 调用与并发槽位）；
- 高置信兜底类 → 只跳过 LLM（语义层仍保留机会——配置 API 嵌入时可能救回）；
- 低置信 → 落回既有 keyword→semantic→LLM→fallback 链路。

设计约束：
- 判别层是**加速层，不是正确性依赖**：训练数据缺失/加载失败/预测异常一律
  降级返回 None，ask_chain 继续走 keyword→semantic→LLM→fallback 原链路；
- 语料改写刻意避开目录关键词（关键词命中走 keyword 快路径，轮不到路由器），
  路由器只负责关键词未命中的表达变体（data/ask_router_data.json 的 note）；
- 训练固定 seed，一次训练进程内缓存（与语义索引同款懒加载模式）。
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

from app.services.ontology.ask import ONTOLOGY_QUERIES

logger = logging.getLogger(__name__)

FALLBACK_LABEL = "__fallback__"
_DATA_PATH = Path(__file__).resolve().parents[4] / "data" / "ask_router_data.json"

# 门控阈值（env 可调）：max_prob 与 margin 双门控，双高才直路由
PROB_THRESHOLD = float(os.environ.get("ASK_ROUTER_PROB_THRESHOLD", "0.80"))
MARGIN_THRESHOLD = float(os.environ.get("ASK_ROUTER_MARGIN", "0.30"))
# 兜底类跳过 LLM 的门槛更严（跳过 = 放弃 LLM 的补救能力，须近确定才跳）：
# 「帮我看看最近的情况」@0.92 仍留给 LLM，「今天天气怎么样」@0.99 才跳过
FALLBACK_SKIP_PROB = float(os.environ.get("ASK_ROUTER_FALLBACK_SKIP_PROB", "0.95"))
ENABLED = os.environ.get("ASK_ROUTER_ENABLED", "1") not in ("0", "false", "False")

# 训练超参（实验选定：char unigram TF-IDF + LR C=100）——现行语料留出集 24 条实测
# held-out Top-1 100%、门控覆盖 91.7%、门控精度 100%；验收线见 tests/test_ask_router.py
_TFIDF_NGRAM = (1, 1)
_LR_C = 100.0
_SEED = 2026


def _query_by_key(key: str):
    return next((q for q in ONTOLOGY_QUERIES if q.key == key), None)


class AskRouter:
    """判别路由器：train 一次，predict 毫秒级；任何失败都走向降级。"""

    def __init__(self) -> None:
        self._vectorizer = None
        self._clf = None
        self._classes: list[str] = []
        self._ready = False

    @property
    def ready(self) -> bool:
        return self._ready

    def train(self, data: dict) -> None:
        """从语料 dict（{train: [{text,label}...]}）训练；固定 seed 可复现。"""
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression

        train = data.get("train") or []
        if len(train) < 50:
            raise ValueError(f"判别路由训练语料不足：{len(train)} < 50")
        texts = [it["text"] for it in train]
        labels = [it["label"] for it in train]

        vec = TfidfVectorizer(analyzer="char", ngram_range=_TFIDF_NGRAM,
                              min_df=1, sublinear_tf=True)
        X = vec.fit_transform(texts)
        clf = LogisticRegression(max_iter=2000, C=_LR_C, random_state=_SEED)
        clf.fit(X, labels)

        self._vectorizer = vec
        self._clf = clf
        self._classes = [str(c) for c in clf.classes_]
        self._ready = True

    def predict(self, message: str) -> dict | None:
        """返回 {gated, label, prob, margin, probs}；未就绪/异常返回 None。

        gated=True 时 label 可信（双门控通过）；label 为 FALLBACK_LABEL 表示
        「高置信无关问题」——调用方可跳过语义/LLM 直接走兜底。
        """
        if not self._ready or not (message or "").strip():
            return None
        try:
            X = self._vectorizer.transform([message.strip()])
            probs = self._clf.predict_proba(X)[0]
        except Exception as e:  # noqa: BLE001
            logger.warning("判别路由预测失败: %s", e)
            return None
        order = sorted(range(len(probs)), key=lambda i: -probs[i])
        top_idx, second_idx = order[0], order[1]
        top_prob = float(probs[top_idx])
        margin = top_prob - float(probs[second_idx])
        label = self._classes[top_idx]
        return {
            "gated": top_prob >= PROB_THRESHOLD and margin >= MARGIN_THRESHOLD,
            "label": label,
            "prob": round(top_prob, 4),
            "margin": round(margin, 4),
            "probs": {self._classes[i]: round(float(probs[i]), 4)
                      for i in sorted(range(len(probs)), key=lambda i: -probs[i])[:3]},
        }


_ROUTER: AskRouter | None = None
_ROUTER_LOCK = threading.Lock()


def _get_router() -> AskRouter | None:
    """懒加载单例：首次调用时训练并缓存；失败返回 None（本进程不再重试语义层，
    但保留 _ROUTER=None 以便测试注入后重置）。"""
    global _ROUTER
    if not ENABLED:
        return None
    with _ROUTER_LOCK:
        if _ROUTER is not None:
            return _ROUTER
        try:
            data = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
            router = AskRouter()
            router.train(data)
            _ROUTER = router
            logger.info("判别路由就绪：train=%d holdout=%d 阈值 prob>=%.2f margin>=%.2f",
                        len(data.get("train") or []), len(data.get("holdout") or []),
                        PROB_THRESHOLD, MARGIN_THRESHOLD)
        except Exception as e:  # noqa: BLE001
            logger.warning("判别路由初始化失败（降级为原链路）: %s", e)
            _ROUTER = None
            # 置一个「已尝试」标记，避免每次请求重复加载失败——用空对象占位
            _ROUTER = _FailedRouter()
        return _ROUTER if _ROUTER.ready else None


class _FailedRouter:
    """初始化失败的占位：ready=False，get_router 返回 None 走降级。"""

    ready = False


def router_match(message: str) -> tuple[object, dict | None]:
    """判别路由匹配：返回 (OntologyQuery | None, info)。

    - 高置信命中查询类 → (query, info)；info["mode"]="router"
    - 高置信兜底类 → (None, info)；info["skip_llm"]=True（调用方跳过语义/LLM 直达兜底）
    - 低置信/未就绪/异常 → (None, None)——原链路继续
    """
    router = _get_router()
    if router is None or not router.ready:
        return None, None
    info = router.predict(message)
    if info is None:
        return None, None
    if info["gated"] and info["label"] != FALLBACK_LABEL:
        q = _query_by_key(info["label"])
        if q is not None:
            return q, {"mode": "router", "skip_llm": False, **info}
    if (info["label"] == FALLBACK_LABEL
            and info["prob"] >= FALLBACK_SKIP_PROB
            and info["margin"] >= MARGIN_THRESHOLD):
        return None, {"mode": "router", "skip_llm": True, **info}
    return None, None


def reset_router() -> None:
    """测试用：清空单例（下次调用重新训练）。"""
    global _ROUTER
    with _ROUTER_LOCK:
        _ROUTER = None


# 证据透明页测量缓存：None=未测，{}=测量失败（返回 None），dict=结果
_METRICS: dict | None = None


def holdout_metrics() -> dict | None:
    """固定 seed 重训并在 holdout 上测量（证据透明页口径）；数据缺失/异常返回 None。

    与 tests/test_ask_router.py 的验收测量同一算法：Top-1、门控覆盖率、门控精度。
    只读语料、不动线上单例；进程内只算一次。
    """
    global _METRICS
    if _METRICS is not None:
        return _METRICS or None
    try:
        data = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
        holdout = data.get("holdout") or []
        if not holdout:
            raise ValueError("语料缺 holdout")
        router = AskRouter()
        router.train(data)
        correct = gated = gated_correct = 0
        for it in holdout:
            info = router.predict(it["text"])
            if info is None:
                continue
            hit = info["label"] == it["label"]
            correct += hit
            if info["gated"]:
                gated += 1
                gated_correct += hit
        _METRICS = {
            "train": len(data.get("train") or []), "holdout": len(holdout),
            "top1": round(correct / len(holdout), 4),
            "gate_coverage": round(gated / len(holdout), 4),
            "gate_precision": round(gated_correct / gated, 4) if gated else None,
            "seed": _SEED, "prob_threshold": PROB_THRESHOLD, "margin_threshold": MARGIN_THRESHOLD,
        }
    except Exception as e:  # noqa: BLE001
        logger.warning("判别路由验收测量失败: %s", e)
        _METRICS = {}
    return _METRICS or None
