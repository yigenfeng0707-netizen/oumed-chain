"""政策参谋 Agent 接知识库慢路测试（医疗知识库二期收口）：

- 慢路证据 + 引用溯源（《标题》（发布日期）· 来源）+ 免责声明固化
- 决策模型判无必要证据 → 明说「知识库未覆盖」，不给 mock 编造
- 慢路异常/超时 → 降级快路检索
- search_evidence 的 degraded 标记：无 LLM / LLM 报错为降级，空判选不算降级
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.orchestrator import Orchestrator  # noqa: E402
from app.services.knowledge_base import (  # noqa: E402
    KB_DISCLAIMER,
    KB_NOT_COVERED,
    KnowledgeBase,
    SearchResult,
    ensure_disclaimer,
    format_citation,
)

PROFILE = {
    "found": True, "name": "张阿姨", "age": 62,
    "insurance_type": "职工医保", "employee_status": "退休",
    "chronic_diseases": ["高血压"],
}

RESULT = SearchResult(
    content="高血压门诊用药纳入门诊统筹，政策范围内报销比例 70%。",
    source="温州市医保局",
    title="门诊慢特病保障政策",
    category="门诊慢病政策",
    score=0.88,
    metadata={"publish_date": "2026-02-01", "doc_id": "d1", "chunk_id": "d1_1"},
)


class StubKB:
    def __init__(self, evidence=None, search=None, slow_exc=None, originals=None):
        self.evidence = evidence
        self.fast = search or []
        self.slow_exc = slow_exc
        self.originals = originals or {}
        self.read_calls: list[str] = []

    async def search_evidence(self, query, top_k=5, llm=None, **kwargs):
        if self.slow_exc:
            raise self.slow_exc
        return self.evidence

    async def search(self, query, top_k=5, min_score=0.3, **kwargs):
        return self.fast

    async def read_original(self, doc_id):
        self.read_calls.append(doc_id)
        if doc_id in self.originals:
            return {"doc_id": doc_id, "content": self.originals[doc_id]}
        return None


class StubLLM:
    def __init__(self, reply="根据政策，高血压门诊用药可纳入统筹报销。"):
        self.reply = reply
        self.rag_calls: list[dict] = []

    async def chat_with_rag(self, system_prompt, user_message, context):
        self.rag_calls.append(
            {"system_prompt": system_prompt, "user_message": user_message,
             "context": list(context)})
        return self.reply


def _orch(kb, llm):
    o = Orchestrator()
    o._llm = llm
    o._kb = kb
    return o


async def test_policy_agent_slow_path_citation_and_disclaimer():
    kb = StubKB(evidence={"results": [RESULT], "hops": 1, "judged": 30, "degraded": False})
    llm = StubLLM(reply="高血压门诊用药可纳入统筹报销。")  # 模型漏写免责声明
    result = await _orch(kb, llm).route_to_agent("policy", "高血压门诊用药怎么报销", "1", PROFILE)

    assert result["response"].endswith(KB_DISCLAIMER)
    assert result["response"].count(KB_DISCLAIMER) == 1
    assert result["data"]["citations"] == ["《门诊慢特病保障政策》（2026-02-01） · 温州市医保局"]
    assert result["evidence"][0]["citation"].startswith("《门诊慢特病保障政策》")
    call = llm.rag_calls[0]
    assert KB_DISCLAIMER in call["system_prompt"]
    assert KB_NOT_COVERED in call["system_prompt"]
    assert "2026-02-01" in call["context"][0]


async def test_policy_agent_not_covered_when_no_evidence():
    kb = StubKB(evidence={"results": [], "hops": 0, "judged": 30, "degraded": False})
    llm = StubLLM()
    result = await _orch(kb, llm).route_to_agent("policy", "火星医保怎么报", "1", PROFILE)

    assert "知识库未覆盖" in result["response"]
    assert KB_DISCLAIMER in result["response"]
    assert result["data"]["not_covered"] is True
    assert result["data"]["matched_count"] == 0
    assert llm.rag_calls == []  # 无证据不得调用 LLM 编答案


async def test_policy_agent_slow_error_falls_back_to_fast():
    kb = StubKB(slow_exc=RuntimeError("慢路挂了"), search=[RESULT])
    llm = StubLLM()
    result = await _orch(kb, llm).route_to_agent("policy", "高血压门诊报销政策", "1", PROFILE)

    assert result["data"]["matched_count"] >= 1
    assert result["response"].endswith(KB_DISCLAIMER)
    assert llm.rag_calls  # 降级快路后仍可 RAG


async def test_policy_agent_fast_empty_falls_back_mock():
    """快路也无结果（_kb 仍在）→ 走原有 mock 兜底，不报错。"""
    kb = StubKB(slow_exc=RuntimeError("慢路挂了"), search=[])
    llm = StubLLM()
    result = await _orch(kb, llm).route_to_agent("policy", "随便问问", "1", None)
    assert result["response"]


async def test_policy_agent_reads_original_and_traces_steps():
    """三期 Agent 化：命中证据后回读原文整段进上下文，并输出 agent_trace 步骤。"""
    original = ("一、适用病种\n高血压、糖尿病等。\n二、申请流程\n携带病历资料到定点医院医保办申请。\n"
                "三、报销比例\n职工医保门诊慢病报销比例 70%-85%。")
    kb = StubKB(
        evidence={"results": [RESULT], "hops": 1, "judged": 30, "degraded": False},
        originals={"d1": original},
    )
    llm = StubLLM()
    result = await _orch(kb, llm).route_to_agent("policy", "高血压门诊怎么申请", "1", PROFILE)

    assert kb.read_calls == ["d1"]
    call = llm.rag_calls[0]
    assert "回读原文" in call["context"][0]
    assert "三、报销比例" in call["context"][0]  # 原文整段（chunk 里没有的条款）
    # 命中段落不在原文截取内容里时保留为【命中段落】，防止长文截断丢证据
    assert "【命中段落】" in call["context"][0]
    assert "报销比例 70%" in call["context"][0]
    trace = result["data"]["agent_trace"]
    assert trace["steps"][:2] == ["search_kb:slow", "read_original"]
    assert trace["hops"] == 1
    assert trace["originals_read"] == 1
    assert "回读原文" in call["system_prompt"]


def test_citation_and_disclaimer_helpers():
    assert format_citation(RESULT) == "《门诊慢特病保障政策》（2026-02-01） · 温州市医保局"
    assert ensure_disclaimer(KB_DISCLAIMER) == KB_DISCLAIMER
    assert ensure_disclaimer("答复").endswith(KB_DISCLAIMER)


async def _make_kb(tmp_path):
    from app.services.knowledge_store import KnowledgeStore

    store = KnowledgeStore(tmp_path / "knowledge.db")
    store.rebuild(
        [{"id": "d1", "title": "异地就医备案政策", "category": "异地就医",
          "content": "跨省异地就医需要先备案。", "key_points": []}],
        lambda d: [{"id": "d1_1", "content": d["content"],
                    "metadata": {"doc_id": d["id"], "title": d["title"],
                                 "chunk_type": "content"}}],
    )
    kb = KnowledgeBase(embedding_api_key="", embedding_base_url="", embedding_model="")
    kb._store = store
    kb._initialized = True
    return kb


class _BrokenLLM:
    async def chat(self, messages, temperature=0.0, **kwargs):
        raise RuntimeError("余额不足")


class _EmptyJudgeLLM:
    async def chat(self, messages, temperature=0.0, **kwargs):
        return '{"evidence": []}'


def test_parse_chroma_results_keeps_chunk_id():
    """向量/关键词路必须带 chunk_id（否则 RRF 去重与证据判别丢定位）。"""
    res = {
        "ids": [["policy_001_kp_1"]],
        "documents": [["【要点】门诊慢特病｜认定流程：携带病历资料申请"]],
        "metadatas": [[{"doc_id": "policy_001", "title": "门诊慢特病保障政策"}]],
        "distances": [[0.2]],
    }
    out = KnowledgeBase._parse_chroma_results(res)
    assert out[0].metadata["chunk_id"] == "policy_001_kp_1"
    assert out[0].metadata["doc_id"] == "policy_001"


async def test_search_per_doc_limit_zero_for_slow_candidates(tmp_path):
    """慢路候选池不设「同文档最多 2 chunk」分散约束（快路仍默认 2）。"""
    from app.services.knowledge_store import KnowledgeStore

    store = KnowledgeStore(tmp_path / "knowledge.db")
    doc = {"id": "d1", "title": "门诊慢特病保障政策", "category": "门诊慢病政策",
           "content": "ignored", "key_points": []}
    chunks = [
        {"id": f"d1_{i}", "content": f"门诊慢特病待遇申请流程第{i}步：提交申请材料",
         "metadata": {"doc_id": "d1", "title": doc["title"], "chunk_type": "key_point"}}
        for i in range(4)
    ]
    store.rebuild([doc], lambda d: chunks)
    kb = KnowledgeBase(embedding_api_key="", embedding_base_url="", embedding_model="")
    kb._store = store
    kb._initialized = True
    kb._vector_search = lambda *a, **k: []  # 只验 FTS 路 + 分散约束
    try:
        capped = await kb.search("门诊慢特病待遇申请", top_k=10, min_score=0.0)
        assert len(capped) == 2
        pool = await kb.search("门诊慢特病待遇申请", top_k=10, min_score=0.0,
                               per_doc_limit=0)
        assert len(pool) == 4
    finally:
        store.close()


async def test_search_evidence_degraded_flags(tmp_path):
    kb = await _make_kb(tmp_path)
    try:
        out_none = await kb.search_evidence("异地就医备案", top_k=5, llm=None, hops=0)
        assert out_none["degraded"] is True
        assert out_none["results"]

        out_err = await kb.search_evidence("异地就医备案", top_k=5, llm=_BrokenLLM(), hops=0)
        assert out_err["degraded"] is True
        assert out_err["results"]

        out_empty = await kb.search_evidence("异地就医备案", top_k=5,
                                             llm=_EmptyJudgeLLM(), hops=0)
        assert out_empty["degraded"] is False
        assert out_empty["results"] == []
    finally:
        kb._store.close()
