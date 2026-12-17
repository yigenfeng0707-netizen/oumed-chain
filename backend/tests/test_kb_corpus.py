"""医疗知识库三期测试：语料扩充管线 + 过期降权/版本取代 + 增量入库。

- 文本指纹/去重计划：同内容不同 id 跳过、同 id 改正文更新、无变化跳过
- Markdown front-matter / 一级标题抽取；DOCX 抽取；扫描版 PDF → ScannedPDFError 隔离
- ingest_documents：dry-run 不写入；supersedes 旧文档标过期（新文档生效日）
- 过期降权与引用标注：过期文档 RRF 降权 + 引用追加「已过期」提示
- KnowledgeBase.upsert_documents：Chroma + FTS 按 doc_id 增量替换、旧 chunk 清理
"""

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.kb_corpus import (  # noqa: E402
    ScannedPDFError,
    build_document,
    content_hash,
    extract_documents,
    ingest_documents,
    plan_ingest,
    validate_metadata,
)
from app.services.knowledge_base import (  # noqa: E402
    EXPIRED_CITATION_NOTE,
    KnowledgeBase,
    format_citation,
    is_expired,
)
from app.services.knowledge_store import KnowledgeStore  # noqa: E402


def _doc(doc_id, title="门诊慢特病保障政策", content="高血压门诊用药纳入统筹报销。", **kw):
    params = {"category": "门诊慢病政策", "source": "温州市医保局",
              "publish_date": "2026-01-01", "effective_date": "2026-02-01"}
    params.update(kw)
    return build_document(doc_id=doc_id, title=title, content=content, **params)


# ----------------------------------------------------------------------
# 抽取 / 元数据
# ----------------------------------------------------------------------


def test_content_hash_ignores_whitespace():
    assert content_hash("高血压 门诊\n用药") == content_hash("高血压门诊用药")
    assert content_hash("A") != content_hash("B")


def test_extract_markdown_front_matter_and_heading(tmp_path):
    p = tmp_path / "policy_new.md"
    p.write_text(
        "---\n"
        "title: 新版门诊慢特病政策\n"
        "category: 门诊慢病政策\n"
        "source: 温州市医保局\n"
        "publish_date: 2026-03-01\n"
        "effective_date: 2026-04-01\n"
        "version: v2\n"
        "tags: 慢病,门诊\n"
        "supersedes: policy_001\n"
        "---\n"
        "## 一、适用病种\n高血压、糖尿病。\n",
        encoding="utf-8",
    )
    docs = extract_documents(p)
    assert len(docs) == 1
    d = docs[0]
    assert d["title"] == "新版门诊慢特病政策"
    assert d["category"] == "门诊慢病政策"
    assert d["source"] == "温州市医保局"
    assert d["effective_date"] == "2026-04-01"
    assert d["version"] == "v2"
    assert d["tags"] == ["慢病", "门诊"]
    assert d["supersedes"] == "policy_001"
    assert "## 一、适用病种" in d["content"]  # 保留层级标题
    assert d["id"].startswith("doc_")


def test_extract_markdown_h1_as_title_when_no_front_matter(tmp_path):
    p = tmp_path / "guide.md"
    p.write_text("# 异地就医备案指引\n\n跨省就医先备案。\n", encoding="utf-8")
    d = extract_documents(p, defaults={"category": "平台自助", "source": "平台自产"})[0]
    assert d["title"] == "异地就医备案指引"
    assert d["content"] == "跨省就医先备案。"
    assert d["category"] == "平台自助"


def test_extract_json_list_with_defaults(tmp_path):
    p = tmp_path / "batch.json"
    p.write_text(
        '{"documents": [{"id": "p1", "title": "政策一", "content": "正文一"},'
        ' {"title": "政策二", "content": "正文二"}]}',
        encoding="utf-8",
    )
    docs = extract_documents(p, defaults={"category": "医保政策", "source": "国家医保局"})
    assert len(docs) == 2
    assert docs[0]["id"] == "p1"
    assert docs[0]["category"] == "医保政策"
    assert docs[1]["id"].startswith("doc_")


def test_extract_docx(tmp_path):
    import docx

    p = tmp_path / "guide.docx"
    d = docx.Document()
    d.add_paragraph("慢病管理患者教育要点")
    d.add_paragraph("规律服药，定期复诊。")
    d.save(str(p))
    (tmp_path / "guide.meta.json").write_text(
        '{"category": "患者教育", "source": "平台自产", "publish_date": "2026-01-01"}',
        encoding="utf-8",
    )
    doc = extract_documents(p)[0]
    assert doc["title"] == "guide"
    assert "规律服药" in doc["content"]
    assert doc["category"] == "患者教育"


def test_scanned_pdf_raises_for_quarantine(tmp_path):
    from pypdf import PdfWriter

    p = tmp_path / "scan.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with open(p, "wb") as f:
        writer.write(f)
    try:
        extract_documents(p)
        raise AssertionError("扫描版 PDF 应抛 ScannedPDFError")
    except ScannedPDFError:
        pass


def test_validate_metadata_warns_missing_and_bad_date():
    d = build_document(title="某指南", content="正文", category="", source="",
                       publish_date="2026/01/01")
    warns = validate_metadata(d)
    assert any("source" in w for w in warns)
    assert any("category" in w for w in warns)
    assert any("publish_date 非 YYYY-MM-DD" in w for w in warns)
    good = _doc("d_ok")
    assert validate_metadata(good) == []


# ----------------------------------------------------------------------
# 去重计划 / 版本取代
# ----------------------------------------------------------------------


def test_plan_ingest_dedupe_and_update():
    existing = [{"doc_id": "d1", "content_hash": content_hash("正文一"),
                 "title": "旧标题", "category": "门诊慢病政策",
                 "source": "温州市医保局", "publish_date": "2026-01-01",
                 "effective_date": "2026-02-01", "expire_date": "", "version": ""}]
    same_content_other_id = _doc("d2", content="正文一")
    duplicate = _doc("d3", content="正文二")
    # 让 d3 与批内另一篇同内容 → 批内去重
    duplicate_twin = _doc("d4", content="正文二")
    updated = _doc("d1", title="旧标题", content="正文一（修订）")
    unchanged = _doc("d1", title="旧标题", content="正文一")

    to_write, skipped = plan_ingest(
        [same_content_other_id, duplicate, duplicate_twin, updated], existing)
    # updated 与 unchanged 同 id 同内容？这里 updated 已修改内容 → 写入 updated；
    # d2 与 existing d1 同内容 → 跳过 duplicate
    statuses = {d["id"]: d["_ingest_status"] for d in to_write}
    assert statuses == {"d3": "new", "d1": "updated"}
    assert any(s["status"] == "duplicate" and s["duplicate_of"] == "d1"
               for s in skipped)  # d2
    assert any(s["status"] == "duplicate" and s["id"] == "d4" for s in skipped)

    # 单独测 unchanged
    to_write2, skipped2 = plan_ingest([unchanged], existing)
    assert to_write2 == []
    assert skipped2[0]["status"] == "unchanged"


class _StubKBForIngest:
    def __init__(self, existing):
        self._existing = existing
        self.written: list[dict] = []
        self.expired: list[tuple] = []
        self._store = self

    def list_doc_meta(self):
        return self._existing

    async def upsert_documents(self, docs):
        self.written.extend(docs)
        return len(docs) * 3

    async def mark_expired(self, doc_id, expire_date):
        self.expired.append((doc_id, expire_date))
        return True


async def test_ingest_documents_supersedes_and_dry_run():
    existing = [{"doc_id": "policy_001", "title": "旧政策", "category": "门诊慢病政策",
                 "source": "温州市医保局", "publish_date": "2024-01-01",
                 "effective_date": "2024-02-01", "expire_date": "", "version": "v1",
                 "content_hash": content_hash("旧正文")}]
    new_doc = _doc("policy_001_v2", title="新政策", content="新正文",
                   effective_date="2026-05-01", supersedes="policy_001")

    kb = _StubKBForIngest(existing)
    plan = await ingest_documents(kb, [new_doc], dry_run=True)
    assert kb.written == [] and kb.expired == []  # 演练不写入
    assert plan["ingested"][0]["status"] == "new"
    assert plan["superseded"] == [{"id": "policy_001", "expire_date": "2026-05-01",
                                   "superseded_by": "policy_001_v2"}]

    result = await ingest_documents(kb, [new_doc])
    assert [d["id"] for d in kb.written] == ["policy_001_v2"]
    assert kb.expired == [("policy_001", "2026-05-01")]
    assert result["chunks"] == 3


async def test_ingest_documents_supersedes_defaults_to_today():
    existing = [{"doc_id": "old", "content_hash": content_hash("旧"),
                 "title": "旧", "category": "", "source": "", "publish_date": "",
                 "effective_date": "", "expire_date": "", "version": ""}]
    new_doc = _doc("new", content="新", supersedes="old")  # 有 effective_date
    kb = _StubKBForIngest(existing)
    await ingest_documents(kb, [new_doc], today="2026-12-18")
    assert kb.expired == [("old", "2026-02-01")]  # 取新文档生效日

    new_doc2 = build_document(doc_id="new2", title="新2", content="新正文2",
                              effective_date="", supersedes="old")
    kb2 = _StubKBForIngest(existing)
    await ingest_documents(kb2, [new_doc2], today="2026-12-18")
    assert kb2.expired == [("old", "2026-12-18")]  # 缺省入库当天


# ----------------------------------------------------------------------
# 过期降权 / 引用标注 / 增量入库（真实 store + Chroma 内存集合）
# ----------------------------------------------------------------------


def test_is_expired_and_citation_note():
    assert is_expired("", date(2026, 12, 18)) is False
    assert is_expired("2026-12-17", date(2026, 12, 18)) is True
    assert is_expired("2026-12-18", date(2026, 12, 18)) is False
    assert is_expired("not-a-date", date(2026, 12, 18)) is False

    from app.services.knowledge_base import SearchResult

    r = SearchResult(content="x", source="温州市医保局", title="旧政策",
                     category="c", score=0.9,
                     metadata={"publish_date": "2024-01-01", "expire_date": "2025-01-01"})
    assert format_citation(r).endswith(EXPIRED_CITATION_NOTE)


async def test_expired_doc_downranked_in_search(tmp_path):
    store = KnowledgeStore(tmp_path / "knowledge.db")
    today = date.today()
    old_expire = (today - timedelta(days=1)).isoformat()
    future_expire = (today + timedelta(days=365)).isoformat()
    docs = [
        {"id": "old", "title": "旧版门诊慢特病政策", "category": "门诊慢病政策",
         "source": "温州市医保局", "publish_date": "2024-01-01",
         "effective_date": "2024-02-01", "expire_date": old_expire,
         "version": "v1", "content": "门诊慢特病 高血压 糖尿病 门诊用药 报销 申请 流程",
         "key_points": [], "summary": ""},
        {"id": "new", "title": "新版门诊慢特病政策", "category": "门诊慢病政策",
         "source": "温州市医保局", "publish_date": "2026-01-01",
         "effective_date": "2026-02-01", "expire_date": future_expire,
         "version": "v2", "content": "门诊慢特病 高血压 糖尿病 门诊用药 报销 申请 流程 最新",
         "key_points": [], "summary": ""},
    ]
    store.rebuild(docs, lambda d: [
        {"id": f"{d['id']}_c0", "content": d["content"],
         "metadata": {"doc_id": d["id"], "title": d["title"],
                      "chunk_type": "content"}}])

    kb = KnowledgeBase(embedding_api_key="", embedding_base_url="", embedding_model="")
    kb._store = store
    kb._initialized = True
    kb._vector_search = lambda *a, **k: []  # 只验 FTS 路 + 过期降权
    try:
        results = await kb.search("门诊慢特病 高血压 糖尿病 报销", top_k=5, min_score=0.0)
        assert [r.metadata["doc_id"] for r in results][:2] == ["new", "old"]
        old_r = next(r for r in results if r.metadata["doc_id"] == "old")
        assert old_r.metadata["expired"] is True
        assert format_citation(old_r).endswith(EXPIRED_CITATION_NOTE)
        new_r = next(r for r in results if r.metadata["doc_id"] == "new")
        assert new_r.metadata["expired"] is False
    finally:
        store.close()


async def test_kb_upsert_documents_replaces_old_chunks(tmp_path):
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    store = KnowledgeStore(tmp_path / "knowledge.db")
    store.rebuild([_doc("base", title="基础政策", content="基础正文")],
                  lambda d: [{"id": f"{d['id']}_c0", "content": d["content"],
                              "metadata": {"doc_id": d["id"], "title": d["title"],
                                           "chunk_type": "content"}}])
    kb = KnowledgeBase(embedding_api_key="", embedding_base_url="", embedding_model="")
    kb._store = store
    kb._initialized = True
    kb._openai_client = None
    kb._client = chromadb.Client(ChromaSettings(anonymized_telemetry=False))
    kb._collection = kb._client.get_or_create_collection("test_kb_upsert")
    kb._generate_embeddings = lambda texts: [[0.1] * 8 for _ in texts]
    try:
        # 第一版带摘要 + 要点 → summary / kp_0 / content_0 三个 chunk
        n1 = await kb.upsert_documents([_doc("d_new", title="新入库", content="第一版正文",
                                             summary="摘要", key_points=["要点1"])])
        assert n1 == 3
        assert store.read_original("d_new")["title"] == "新入库"
        assert store.doc_count() == 2  # base 保留 + d_new 新增
        ids1 = kb._collection.get(where={"doc_id": "d_new"}, include=[])["ids"]
        assert len(ids1) == 3
        assert store.chunk_count() == 1 + 3  # base 1 chunk + d_new 3 chunks

        # 修订：去掉摘要/要点、正文变短 → 旧 chunk（summary/kp_0）必须被清理，不残留
        n2 = await kb.upsert_documents([_doc("d_new", title="新入库", content="短正文",
                                             version="v2")])
        assert n2 == 1
        ids2 = kb._collection.get(where={"doc_id": "d_new"}, include=[])["ids"]
        assert ids2 == ["d_new_content_0"]
        assert store.chunk_count() == 1 + 1
        assert store.fts_count() == 1 + 1
        old_doc = await kb.read_original("d_new")
        assert old_doc["content"] == "短正文"
        assert old_doc["version"] == "v2"
        assert store.doc_count() == 2
    finally:
        store.close()
