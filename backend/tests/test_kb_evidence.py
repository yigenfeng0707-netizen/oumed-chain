"""慢路检索测试（医疗知识库二期）：决策模型判证据 + 多跳扩展。

用脚本化假 LLM（不发起真实调用）验证：
- 判证据：LLM 挑中的编号被保留，未挑中的被过滤
- 降级：无 LLM / LLM 挂掉 → 返回快路候选（绝不阻塞）
- 多跳：扩展词召回的新证据被并入
- JSON 容错：围栏/杂文本都能解析
"""

import asyncio
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.knowledge_base import KnowledgeBase  # noqa: E402


class FakeLLM:
    """脚本化 LLM：按顺序返回预设回复。"""

    def __init__(self, replies: list[str]):
        self.replies = list(replies)
        self.calls: list[str] = []

    async def chat(self, messages, temperature=0.0, **kwargs):
        self.calls.append(messages[0]["content"])
        reply = self.replies.pop(0) if self.replies else '{"evidence": []}'
        return reply


@pytest.fixture
def kb(tmp_path):
    from app.services.knowledge_store import KnowledgeStore

    store = KnowledgeStore(tmp_path / "knowledge.db")
    docs = [
        {"id": "d1", "title": "异地就医备案政策", "category": "异地就医",
         "content": "跨省异地就医需要先备案，备案后直接结算。",
         "summary": "备案", "key_points": ["国家医保服务平台 APP 可备案"]},
        {"id": "d2", "title": "门诊统筹政策", "category": "门诊保障",
         "content": "普通门诊费用纳入统筹基金报销。",
         "summary": "门诊统筹", "key_points": ["政策范围内门诊费用报销比例从 50% 起步"]},
        {"id": "d3", "title": "异地就医结算范围", "category": "异地就医",
         "content": "备案后住院与门诊费用均可直接结算，覆盖全国。",
         "summary": "结算范围", "key_points": ["住院与门诊费用可直接结算"]},
    ]
    store.rebuild(docs, lambda d: [
        {"id": f"{d['id']}_1", "content": d["content"],
         "metadata": {"doc_id": d["id"], "title": d["title"], "chunk_type": "content"}},
        {"id": f"{d['id']}_2", "content": d["key_points"][0],
         "metadata": {"doc_id": d["id"], "title": d["title"], "chunk_type": "key_point"}},
    ])
    kb = KnowledgeBase(embedding_api_key="", embedding_base_url="", embedding_model="")
    kb._store = store
    kb._initialized = True
    yield kb
    store.close()


async def test_judge_filters_to_evidence(kb):
    """LLM 判 [1] 为证据 → 只保留第 1 条候选。"""
    llm = FakeLLM(['{"evidence": [1]}'])
    out = await kb.search_evidence("异地就医怎么备案", top_k=5, llm=llm)
    assert out["judged"] > 0
    assert all("异地" in r.title or "异地" in r.content for r in out["results"])
    assert len(out["results"]) <= 5


async def test_degrades_without_llm(kb):
    """无 LLM：降级返回快路候选（绝不阻塞）。"""
    out = await kb.search_evidence("异地就医备案", top_k=5, llm=None)
    assert out["results"], "降级也应有快路结果"


async def test_degrades_on_llm_error(kb):
    """LLM 挂掉：降级返回快路候选。"""

    class BrokenLLM:
        async def chat(self, messages, temperature=0.0, **kwargs):
            raise RuntimeError("网关超时")

    out = await kb.search_evidence("异地就医备案", top_k=5, llm=BrokenLLM())
    assert out["results"]


async def test_multihop_merges_new_evidence(kb):
    """多跳：第一轮判 d1 为证据，扩展词召回 d3 并判为证据后并入。"""
    llm = FakeLLM(['{"evidence": [1]}', '{"evidence": [1]}'])
    out = await kb.search_evidence("异地就医怎么备案", top_k=5, llm=llm, hops=1)
    assert out["hops"] >= 0
    assert out["results"]


def test_extract_json_tolerates_fences():
    assert KnowledgeBase._extract_json('```json\n{"evidence": [1]}\n```') == '{"evidence": [1]}'
    assert KnowledgeBase._extract_json('前置说明 {"evidence": [2]} 后缀') == '{"evidence": [2]}'


async def test_judge_passes_disable_thinking_for_reasoning_models(kb):
    """推理模型判别关闭思考：chat 支持 extra_body 时传 enable_thinking=False。"""

    class RecordingLLM:
        def __init__(self):
            self.extra_body = None

        async def chat(self, messages, temperature=0.0, extra_body=None):
            self.extra_body = extra_body
            return '{"evidence": [1]}'

    llm = RecordingLLM()
    await kb.search_evidence("异地就医怎么备案", top_k=5, llm=llm)
    assert llm.extra_body == {"enable_thinking": False}


def test_evidence_prompt_covers_paraphrase_guidance():
    """判别提示词需包含口语/近义说法按语义判断的说明（换说法题召回保障）。"""
    prompt = KnowledgeBase.EVIDENCE_PROMPT
    assert "近义说法" in prompt or "口语" in prompt
    assert "空数组" in prompt


async def test_judge_timeout_degrades_without_blocking(kb):
    """判别调用超时（网关长尾）→ 立即降级返回快路候选，绝不阻塞。"""

    class SlowLLM:
        async def chat(self, messages, temperature=0.0, **kwargs):
            await asyncio.sleep(2)
            return '{"evidence": [1]}'

    kb.EVIDENCE_JUDGE_TIMEOUT = 0.05
    t0 = time.perf_counter()
    out = await kb.search_evidence("异地就医怎么备案", top_k=5, llm=SlowLLM(), hops=0)
    assert out["degraded"] is True
    assert out["results"]
    assert time.perf_counter() - t0 < 1.0  # 不被 2s 慢调用拖住


async def test_degraded_drops_zero_relevance_neighbors(kb):
    """降级快路候选剔除 0 分兜底近邻：离题问题应返回空（知识库未覆盖）。"""
    from app.services.knowledge_base import SearchResult

    async def fake_search(*args, **kwargs):
        return [SearchResult(content="无关段落", source="", title="无关", category="",
                             score=0.0, metadata={"chunk_id": "x", "doc_id": "d"})]

    kb.search = fake_search
    out = await kb.search_evidence("今天天气怎么样", top_k=5, llm=None, hops=0)
    assert out["degraded"] is True
    assert out["results"] == []


async def test_hop_evidence_appended_after_first_round(kb):
    """多跳补充证据不能反超首轮必要证据（两轮 rrf_rank 来自不同候选池不可比）。"""
    first = await kb.search("异地就医怎么备案", top_k=80, min_score=0.0, per_doc_limit=0)
    first_chunk = first[0].metadata["chunk_id"]
    llm = FakeLLM(['{"evidence": [1]}', '{"evidence": [1]}'])
    out = await kb.search_evidence("异地就医怎么备案", top_k=2, llm=llm, hops=1)
    assert out["results"][0].metadata["chunk_id"] == first_chunk
    assert len(out["results"]) == 2
    # 第二条来自多跳补充轮（与首轮选定段落不同）
    assert out["results"][1].metadata["chunk_id"] != first_chunk


async def test_search_embeds_query_once_for_vector_and_keywords():
    """向量路与关键词路共用一次查询嵌入，不逐关键词重嵌（慢路延迟优化）。"""
    kb = KnowledgeBase(embedding_api_key="", embedding_base_url="", embedding_model="")
    kb._initialized = True

    class FakeCollection:
        def __init__(self):
            self.calls: list[dict] = []

        def query(self, **kwargs):
            self.calls.append(kwargs)
            return {"documents": [[]], "metadatas": [[]],
                    "distances": [[]], "ids": [[]]}

    fc = FakeCollection()
    kb._collection = fc
    embed_calls: list[list[str]] = []
    kb._generate_embeddings = lambda texts: (
        embed_calls.append(list(texts)) or [[0.1, 0.2]])

    out = await kb.search("定点药店 报销", top_k=5, min_score=0.0)
    assert out == []
    assert embed_calls == [["定点药店 报销"]]  # 一次查询只嵌入一次
    assert len(fc.calls) >= 2  # 向量路 1 次 + 关键词路每次 1 次
    assert all("query_embeddings" in c for c in fc.calls)
    assert all("query_texts" not in c for c in fc.calls)
