"""医疗知识库统一路由（/api/kb/*）测试——前端 /knowledge 页面的后端契约：

- GET  /api/kb/stats：统计可读 / 未初始化优雅降级
- POST /api/kb/search：快路（三路 RRF）与慢路（判证据+多跳）返回证据 + 引用 + 免责声明
- POST /api/kb/ask：慢路 Agent 问答带引用/参考资料/agent_trace；无证据明说未覆盖；
  orchestrator mock 兜底（无引用）不得伪装成知识库答案（幻觉红线兜底）；超时返回 504
"""

import asyncio
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.routers import kb as kb_router  # noqa: E402
from app.services.knowledge_base import (  # noqa: E402
    KB_DISCLAIMER,
    KB_NOT_COVERED,
    SearchResult,
)

RESULT = SearchResult(
    content="定点零售药店纳入门诊统筹管理，凭处方在药店购药可按规定报销。",
    source="国家医疗保障局（演示知识库整理）",
    title="职工医保门诊共济保障改革政策",
    category="基本医保政策",
    score=0.91,
    metadata={"publish_date": "2021-04-22", "doc_id": "policy_009",
              "chunk_id": "policy_009_kp_4"},
)


class StubKB:
    def __init__(self, evidence=None, search=None, slow_exc=None, originals=None):
        self.evidence = evidence if evidence is not None else {
            "results": [RESULT], "hops": 1, "judged": 80, "degraded": False}
        self.fast = search if search is not None else [RESULT]
        self.slow_exc = slow_exc
        self.originals = originals or {}
        self.read_calls: list[str] = []
        self.stats = {
            "status": "已初始化", "total_chunks": 137, "total_documents": 12,
            "categories": ["基本医保政策", "大病保险政策"], "category_count": 2,
        }

    async def get_stats(self):
        return dict(self.stats)

    async def search_evidence(self, query, top_k=5, llm=None, category=None, **kwargs):
        if self.slow_exc:
            raise self.slow_exc
        return self.evidence

    async def search(self, query, top_k=5, min_score=0.2, category=None, **kwargs):
        return self.fast

    async def read_original(self, doc_id):
        self.read_calls.append(doc_id)
        if doc_id in self.originals:
            return {"doc_id": doc_id, "title": RESULT.title, "content": self.originals[doc_id]}
        return None


class StubLLM:
    def __init__(self, reply="凭处方在定点药店购药可按规定报销。"):
        self.reply = reply
        self.rag_calls = 0

    async def chat_with_rag(self, system_prompt, user_message, context):
        self.rag_calls += 1
        return self.reply


async def test_kb_stats_available(monkeypatch):
    monkeypatch.setattr(kb_router.orchestrator, "_kb", StubKB())
    out = await kb_router.kb_stats()
    assert out["available"] is True
    assert out["total_chunks"] == 137
    assert out["total_documents"] == 12
    assert out["category_count"] == 2
    assert out["disclaimer"] == KB_DISCLAIMER


async def test_kb_stats_unavailable(monkeypatch):
    monkeypatch.setattr(kb_router.orchestrator, "_kb", None)
    out = await kb_router.kb_stats()
    assert out["available"] is False
    assert out["total_chunks"] == 0
    assert out["categories"] == []


async def test_kb_search_fast_returns_citation(monkeypatch):
    monkeypatch.setattr(kb_router.orchestrator, "_kb", StubKB())
    out = await kb_router.kb_search(kb_router.KbSearchRequest(query="定点药店买药能报销吗？"))
    assert out["mode"] == "fast"
    assert out["total"] == 1
    assert out["not_covered"] is False
    assert out["disclaimer"] == KB_DISCLAIMER
    item = out["results"][0]
    assert item["citation"] == fmt_expected()
    assert item["doc_id"] == "policy_009"
    assert item["chunk_id"] == "policy_009_kp_4"


def fmt_expected() -> str:
    return f"《{RESULT.title}》（2021-04-22） · {RESULT.source}"


async def test_kb_search_slow_returns_hops_and_degraded(monkeypatch):
    kb = StubKB(evidence={"results": [RESULT], "hops": 1, "judged": 80, "degraded": True})
    monkeypatch.setattr(kb_router.orchestrator, "_kb", kb)
    out = await kb_router.kb_search(
        kb_router.KbSearchRequest(query="定点药店买药能报销吗？", mode="slow", top_k=3))
    assert out["mode"] == "slow"
    assert out["hops"] == 1
    assert out["judged"] == 80
    assert out["degraded"] is True
    assert out["total"] == 1


async def test_kb_search_slow_exception_falls_back_to_fast(monkeypatch):
    """慢路异常不得阻塞：降级快路候选并标注 degraded。"""
    kb = StubKB(slow_exc=RuntimeError("判别网关异常"), search=[RESULT])
    monkeypatch.setattr(kb_router.orchestrator, "_kb", kb)
    out = await kb_router.kb_search(
        kb_router.KbSearchRequest(query="定点药店买药能报销吗？", mode="slow"))
    assert out["mode"] == "slow"
    assert out["degraded"] is True
    assert out["total"] == 1
    assert out["results"][0]["doc_id"] == "policy_009"


async def test_kb_search_slow_timeout_falls_back_to_fast(monkeypatch):
    """慢路超过外层超时：降级快路候选，不返回 504/503。"""
    class SlowKB(StubKB):
        async def search_evidence(self, query, **kwargs):
            await asyncio.sleep(0.2)
            return {"results": [], "hops": 0, "judged": 0, "degraded": False}

    monkeypatch.setattr(kb_router.orchestrator, "_kb", SlowKB(search=[RESULT]))
    monkeypatch.setattr(kb_router, "KB_SLOW_TIMEOUT", 0.01)
    out = await kb_router.kb_search(
        kb_router.KbSearchRequest(query="慢路超时", mode="slow"))
    assert out["degraded"] is True
    assert out["total"] == 1


async def test_kb_search_empty_marks_not_covered(monkeypatch):
    monkeypatch.setattr(kb_router.orchestrator, "_kb", StubKB(search=[]))
    out = await kb_router.kb_search(kb_router.KbSearchRequest(query="今天天气怎么样"))
    assert out["total"] == 0
    assert out["not_covered"] is True
    assert out["results"] == []


async def test_kb_search_unavailable_raises_503(monkeypatch):
    monkeypatch.setattr(kb_router.orchestrator, "_kb", None)
    with pytest.raises(HTTPException) as exc:
        await kb_router.kb_search(kb_router.KbSearchRequest(query="门诊慢病"))
    assert exc.value.status_code == 503


async def test_kb_ask_returns_answer_citations_and_references(monkeypatch):
    kb = StubKB(originals={"policy_009": "三、个人账户家庭共济\n定点药店购药可报销。"})
    llm = StubLLM(reply="凭处方在定点零售药店购药可按规定报销。")  # 漏写免责声明
    monkeypatch.setattr(kb_router.orchestrator, "_kb", kb)
    monkeypatch.setattr(kb_router.orchestrator, "_llm", llm)

    out = await kb_router.kb_ask(kb_router.KbAskRequest(query="定点药店买药能报销吗？"))
    assert out["response"].endswith(KB_DISCLAIMER)
    assert out["response"].count(KB_DISCLAIMER) == 1
    assert out["data"]["citations"] == [fmt_expected()]
    assert out["data"]["references"][0]["doc_id"] == "policy_009"
    assert out["data"]["references"][0]["content"].startswith("定点零售药店")
    trace = out["data"]["agent_trace"]
    assert trace["steps"][:2] == ["search_kb:slow", "read_original"]
    assert trace["hops"] == 1
    assert kb.read_calls == ["policy_009"]
    assert llm.rag_calls == 1
    assert out["disclaimer"] == KB_DISCLAIMER


async def test_kb_ask_not_covered_when_no_evidence(monkeypatch):
    kb = StubKB(evidence={"results": [], "hops": 0, "judged": 80, "degraded": False})
    llm = StubLLM()
    monkeypatch.setattr(kb_router.orchestrator, "_kb", kb)
    monkeypatch.setattr(kb_router.orchestrator, "_llm", llm)

    out = await kb_router.kb_ask(kb_router.KbAskRequest(query="火星医保怎么报"))
    assert KB_NOT_COVERED in out["response"]
    assert KB_DISCLAIMER in out["response"]
    assert out["data"]["not_covered"] is True
    assert out["data"]["references"] == []
    assert llm.rag_calls == 0  # 无证据不调用 LLM


async def test_kb_ask_never_returns_mock_fabrication(monkeypatch):
    """慢路与快路均失败时 orchestrator 会退回 mock；知识库端点必须拦下改为未覆盖。"""
    kb = StubKB(slow_exc=RuntimeError("慢路挂了"), search=[])
    llm = StubLLM()
    monkeypatch.setattr(kb_router.orchestrator, "_kb", kb)
    monkeypatch.setattr(kb_router.orchestrator, "_llm", llm)

    out = await kb_router.kb_ask(kb_router.KbAskRequest(query="随便问问"))
    assert KB_NOT_COVERED in out["response"]
    assert KB_DISCLAIMER in out["response"]
    assert out["data"]["not_covered"] is True
    assert out["data"]["degraded"] is True
    assert "70%" not in out["response"]  # mock 编造的报销比例不得出现
    assert out["data"]["references"] == []


async def test_kb_read_original_found(monkeypatch):
    kb = StubKB(originals={"policy_009": "三、个人账户家庭共济\n定点药店购药可报销。"})
    monkeypatch.setattr(kb_router.orchestrator, "_kb", kb)
    out = await kb_router.kb_read_original("policy_009")
    assert kb.read_calls == ["policy_009"]
    assert out["doc_id"] == "policy_009"
    assert "定点药店购药可报销" in out["content"]
    assert out["disclaimer"] == KB_DISCLAIMER


async def test_kb_read_original_missing_raises_404(monkeypatch):
    monkeypatch.setattr(kb_router.orchestrator, "_kb", StubKB())
    with pytest.raises(HTTPException) as exc:
        await kb_router.kb_read_original("policy_999")
    assert exc.value.status_code == 404


async def test_kb_read_original_unavailable_raises_503(monkeypatch):
    monkeypatch.setattr(kb_router.orchestrator, "_kb", None)
    with pytest.raises(HTTPException) as exc:
        await kb_router.kb_read_original("policy_009")
    assert exc.value.status_code == 503


async def test_kb_ask_timeout_raises_504(monkeypatch):
    monkeypatch.setattr(kb_router.orchestrator, "_kb", StubKB())
    monkeypatch.setattr(kb_router, "KB_ASK_TIMEOUT", 0.01)

    async def slow_agent(message, user_profile=None):
        await asyncio.sleep(0.2)
        return {"response": "late", "data": {}}

    monkeypatch.setattr(kb_router.orchestrator, "_handle_policy_agent", slow_agent)
    with pytest.raises(HTTPException) as exc:
        await kb_router.kb_ask(kb_router.KbAskRequest(query="慢问题"))
    assert exc.value.status_code == 504
