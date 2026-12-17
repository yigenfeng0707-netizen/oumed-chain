"""Ask-数链 · 知识类问题兜底（医疗知识库二期慢路）测试：

- NL2SQL 未产出 SQL（source=fallback）→ 调 kb.search_evidence 慢路
- 命中证据：带引用 + 免责声明作答，trace 标注 fallback_to_knowledge_kb
- 无证据：保留原 fallback_to_nl2sql 目录兜底（不编造）
- 本体查询命中时不触发知识库（不改变既有 Ask 链路）
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.knowledge_base import (  # noqa: E402
    KB_DISCLAIMER,
    SearchResult,
)
from app.services.ontology.ask import ask_chain  # noqa: E402

RESULT = SearchResult(
    content="认定流程：携带病历资料向定点医院医保办或医保经办机构申请，评审通过后次月起享受待遇。",
    source="国家医保局",
    title="基本医疗保险门诊慢特病保障政策",
    category="门诊慢病政策",
    score=0.9,
    metadata={"publish_date": "2025-01-01", "doc_id": "policy_001",
              "chunk_id": "policy_001_kp_1"},
)


class StubKB:
    def __init__(self, out):
        self.out = out
        self.calls: list[str] = []

    async def search_evidence(self, query, top_k=5, llm=None, **kwargs):
        self.calls.append(query)
        return self.out


async def _fallback(session, message, llm=None, user_id=None):
    return {
        "answer_summary": "目录摘要兜底",
        "query": {"natural_language": message, "sql": None, "row_count": 0,
                  "time_range": "", "filters": [], "source": "fallback"},
        "result_table": {"columns": [], "rows": [], "row_count": 0},
        "data_source": {"layer": "warehouse", "datasets": []},
        "quality_notes": [],
    }


async def test_ask_knowledge_fallback_cited_answer():
    kb = StubKB({"results": [RESULT], "hops": 1, "judged": 30, "degraded": False})
    result = await ask_chain(None, "门诊慢特病待遇怎么申请？", llm=None,
                             fallback=_fallback, kb=kb)

    assert kb.calls == ["门诊慢特病待遇怎么申请？"]
    assert result["ontology_trace"]["mode"] == "fallback_to_knowledge_kb"
    assert result["ontology_trace"]["hops"] == 1
    assert result["query"]["source"] == "knowledge_kb"
    assert result["answer_summary"].endswith(KB_DISCLAIMER)
    assert "《基本医疗保险门诊慢特病保障政策》" in result["answer_summary"]
    assert result["citations"] == ["《基本医疗保险门诊慢特病保障政策》（2025-01-01） · 国家医保局"]
    assert result["result_table"]["row_count"] == 1
    assert result["data_source"]["layer"] == "knowledge"


async def test_ask_knowledge_fallback_empty_keeps_original():
    kb = StubKB({"results": [], "hops": 0, "judged": 30, "degraded": False})
    result = await ask_chain(None, "门诊慢特病待遇怎么申请？", llm=None,
                             fallback=_fallback, kb=kb)

    assert kb.calls  # 尝试过知识库
    assert result["ontology_trace"]["mode"] == "fallback_to_nl2sql"
    assert result["answer_summary"] == "目录摘要兜底"


async def test_ask_no_kb_keeps_original():
    result = await ask_chain(None, "门诊慢特病待遇怎么申请？", llm=None,
                             fallback=_fallback)
    assert result["ontology_trace"]["mode"] == "fallback_to_nl2sql"
