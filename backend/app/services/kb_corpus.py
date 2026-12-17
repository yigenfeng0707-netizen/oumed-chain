"""医疗知识库语料扩充管线（三期）：抽取 → 元数据 → 去重 → 版本/过期 → 双索引增量入库。

对齐 docs/医疗知识库完整方案.md §2.1 / §4 三期：
- 支持 JSON / Markdown / TXT / DOCX / PDF 文本层；
- 扫描版 PDF（无文本层）抛 ScannedPDFError 进隔离区，可由调用方前置 OCR，
  不阻塞主索引（文章实测：扫描件卡死整个索引）；
- 元数据必填项校验（来源 / 发布 / 生效日期），缺失只告警不拒绝——语料域不同
  （指南摘要、平台自助文档）字段不一定齐全；
- 去重：正文归一化后指纹（content_hash），跨库/批内内容重复直接跳过，
  同 id 正文变化视为修订更新；
- 版本管理：新文档可声明 supersedes=旧 doc_id，旧文档自动标 expire_date
  （新政策生效日，缺省为入库当天），检索降权 + 引用加过期标注。

入库走 KnowledgeBase.upsert_documents（增量，不重建全库）。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from datetime import date
from pathlib import Path

from app.services.knowledge_base import is_expired
# 正文指纹与 KnowledgeStore 共用同一实现（去重跨库一致）
from app.services.knowledge_store import content_hash

logger = logging.getLogger(__name__)

SUPPORTED_EXTS = {".json", ".md", ".txt", ".docx", ".pdf"}
# PDF 文本层少于此字数视为扫描件（需 OCR）
SCANNED_PDF_MIN_CHARS = 20
_FRONT_MATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.S)
_FRONT_MATTER_LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$")


class ScannedPDFError(RuntimeError):
    """PDF 无文本层（扫描件），需要前置 OCR 或进隔离区。"""


# ----------------------------------------------------------------------
# front-matter / 文本抽取
# ----------------------------------------------------------------------


def _parse_front_matter(text: str) -> tuple[dict, str]:
    """解析 Markdown 简单 YAML front-matter（key: value），无则原样返回。"""
    m = _FRONT_MATTER_RE.match(text or "")
    if not m:
        return {}, text
    meta: dict = {}
    for line in m.group(1).splitlines():
        lm = _FRONT_MATTER_LINE_RE.match(line.strip())
        if not lm:
            continue
        key, value = lm.group(1), lm.group(2).strip().strip('"').strip("'")
        if key == "tags":
            raw = value.strip("[]")
            meta[key] = [t.strip() for t in re.split(r"[,，]", raw) if t.strip()]
        elif key == "key_points":
            raw = value.strip("[]")
            meta[key] = [t.strip() for t in re.split(r"[;；]", raw) if t.strip()]
        else:
            meta[key] = value
    return meta, text[m.end():]


def _parse_tags(value) -> list[str]:
    if isinstance(value, list):
        return [str(t).strip() for t in value if str(t).strip()]
    if isinstance(value, str) and value.strip():
        return [t.strip() for t in re.split(r"[,，]", value) if t.strip()]
    return []


def _read_sidecar_meta(path: Path) -> dict:
    """同目录同名 `.meta.json` 元数据文件（PDF/DOCX 补来源/日期/版本用）。"""
    sidecar = path.with_suffix(".meta.json")
    if not sidecar.exists():
        return {}
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception as e:  # noqa: BLE001
        logger.warning("元数据文件解析失败 %s: %s", sidecar, e)
        return {}


# ----------------------------------------------------------------------
# 文本抽取（PDF/DOCX/MD/TXT）
# ----------------------------------------------------------------------


def extract_text(path: str | Path) -> tuple[str, dict]:
    """从单个非 JSON 文件抽取正文与元数据。

    Returns: (text, meta) —— meta 来自 Markdown front-matter / PDF 同名 .meta.json
    Raises: ScannedPDFError（扫描版 PDF）/ ValueError（不支持类型或无法解码）
    """
    path = Path(path)
    ext = path.suffix.lower()
    meta: dict = {}

    if ext in (".md", ".txt"):
        raw = None
        for enc in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                raw = path.read_text(encoding=enc)
                break
            except UnicodeDecodeError:
                continue
        if raw is None:
            raise ValueError("文本文件无法解码（尝试 utf-8/gb18030 均失败）")
        if ext == ".md":
            meta, raw = _parse_front_matter(raw)
        return raw.strip(), meta

    if ext == ".docx":
        import docx

        doc = docx.Document(str(path))
        parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))
        meta = _read_sidecar_meta(path)
        return "\n".join(parts).strip(), meta

    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        pages = [((pg.extract_text() or "").strip()) for pg in reader.pages]
        text = "\n".join(p for p in pages if p).strip()
        if len(text) < SCANNED_PDF_MIN_CHARS:
            raise ScannedPDFError(
                f"PDF 文本层仅 {len(text)} 字（疑似扫描件），未启用 OCR 时进隔离区")
        meta = _read_sidecar_meta(path)
        return text, meta

    raise ValueError(f"不支持的文件类型: {ext}")


def render_pdf_pages(path: str | Path, max_pages: int = 20, dpi: int = 150) -> list[bytes]:
    """扫描版 PDF → 页面 PNG 字节列表（前置 OCR 用，依赖 PyMuPDF/fitz）。"""
    import fitz

    doc = fitz.open(str(path))
    images: list[bytes] = []
    try:
        for i, page in enumerate(doc):
            if i >= max_pages:
                break
            pix = page.get_pixmap(dpi=dpi)
            images.append(pix.tobytes("png"))
    finally:
        doc.close()
    return images


# ----------------------------------------------------------------------
# 文档构造 / 元数据校验
# ----------------------------------------------------------------------


def build_document(
    *,
    title: str,
    content: str,
    doc_id: str = "",
    category: str = "",
    source: str = "",
    publish_date: str = "",
    effective_date: str = "",
    expire_date: str = "",
    version: str = "",
    tags=None,
    summary: str = "",
    key_points=None,
    applicable_to: str = "",
    supersedes: str = "",
) -> dict:
    """把抽取结果规整为知识库文档字典（字段与 policy_knowledge.json 对齐）。"""
    content = (content or "").strip()
    if not content:
        raise ValueError("正文为空，拒绝入库")
    title = (title or "").strip() or "未命名文档"
    h = content_hash(content)
    if not doc_id:
        doc_id = "doc_" + hashlib.sha1(
            f"{title}\n{h}".encode("utf-8")).hexdigest()[:10]
    return {
        "id": doc_id,
        "title": title,
        "category": (category or "").strip(),
        "source": (source or "").strip(),
        "publish_date": str(publish_date or "").strip(),
        "effective_date": str(effective_date or "").strip(),
        "expire_date": str(expire_date or "").strip(),
        "version": str(version or "").strip(),
        "content_hash": h,
        "tags": _parse_tags(tags),
        "applicable_to": (applicable_to or "").strip(),
        "summary": (summary or "").strip(),
        "key_points": [str(k).strip() for k in (key_points or []) if str(k).strip()],
        "content": content,
        "supersedes": (supersedes or "").strip(),
    }


def validate_metadata(doc: dict) -> list[str]:
    """元数据完整性校验：返回告警列表（空列表 = 齐全）。

    政策类语料至少需要 来源 / 发布日期 / 生效日期 / 分类；缺失只告警不拒绝，
    由入库报告统一暴露（指南/平台自助语料字段口径不同）。
    """
    warnings: list[str] = []
    if not (doc.get("source") or "").strip():
        warnings.append("缺少来源(source)")
    if not (doc.get("publish_date") or "").strip():
        warnings.append("缺少发布日期(publish_date)")
    if not (doc.get("effective_date") or "").strip():
        warnings.append("缺少生效日期(effective_date)")
    if not (doc.get("category") or "").strip():
        warnings.append("缺少分类(category)")
    for field in ("publish_date", "effective_date", "expire_date"):
        value = (doc.get(field) or "").strip()
        if value and not re.match(r"^\d{4}-\d{2}-\d{2}$", value):
            warnings.append(f"{field} 非 YYYY-MM-DD 格式: {value}")
    return warnings


def _doc_from_item(item: dict, defaults: dict | None = None) -> dict:
    """JSON 语料单条 → build_document（defaults 为目录级默认元数据）。"""
    d = dict(defaults or {})
    d.update({k: v for k, v in item.items() if v not in (None, "")})
    return build_document(
        doc_id=str(d.get("id") or d.get("doc_id") or ""),
        title=str(d.get("title") or ""),
        content=str(d.get("content") or ""),
        category=str(d.get("category") or ""),
        source=str(d.get("source") or ""),
        publish_date=str(d.get("publish_date") or ""),
        effective_date=str(d.get("effective_date") or ""),
        expire_date=str(d.get("expire_date") or ""),
        version=str(d.get("version") or ""),
        tags=d.get("tags") or [],
        summary=str(d.get("summary") or ""),
        key_points=d.get("key_points") or [],
        applicable_to=str(d.get("applicable_to") or ""),
        supersedes=str(d.get("supersedes") or ""),
    )


def extract_documents(path: str | Path, defaults: dict | None = None) -> list[dict]:
    """单个语料文件 → 文档列表（JSON 可含多篇）。

    Raises: ScannedPDFError / ValueError / json.JSONDecodeError
    """
    path = Path(path)
    ext = path.suffix.lower()
    defaults = dict(defaults or {})

    if ext == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict) and isinstance(data.get("documents"), list):
            items = data["documents"]
        elif isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            items = [data]
        else:
            raise ValueError("JSON 语料格式不支持（需对象/数组/documents 数组）")
        return [_doc_from_item(it, defaults) for it in items if isinstance(it, dict)]

    text, meta = extract_text(path)
    title = str(meta.get("title") or "").strip()
    if not title and ext == ".md":
        # 无 front-matter 标题时取首个一级标题，并从正文去掉（避免标题重复）
        m = re.search(r"^#\s+(.+?)\s*$", text, flags=re.M)
        if m:
            title = m.group(1).strip()
            text = (text[:m.start()] + text[m.end():]).strip()
    if not title:
        title = path.stem

    merged = {**defaults, **meta}
    return [build_document(
        doc_id=str(meta.get("id") or meta.get("doc_id") or ""),
        title=title,
        content=text,
        category=str(merged.get("category") or ""),
        source=str(merged.get("source") or ""),
        publish_date=str(merged.get("publish_date") or ""),
        effective_date=str(merged.get("effective_date") or ""),
        expire_date=str(merged.get("expire_date") or ""),
        version=str(merged.get("version") or ""),
        tags=merged.get("tags") or [],
        summary=str(merged.get("summary") or ""),
        key_points=merged.get("key_points") or [],
        applicable_to=str(merged.get("applicable_to") or ""),
        supersedes=str(merged.get("supersedes") or ""),
    )]


# ----------------------------------------------------------------------
# 去重 / 增量计划
# ----------------------------------------------------------------------


_META_COMPARE_FIELDS = (
    "title", "category", "source", "publish_date", "effective_date",
    "expire_date", "version",
)


def plan_ingest(docs: list[dict], existing_meta: list[dict]) -> tuple[list[dict], list[dict]]:
    """对比已有文档元数据，决定新增 / 更新 / 跳过。

    - 正文指纹相同但 id 不同 → duplicate（不重复入库）
    - id 已存在且正文/元数据都没变 → unchanged
    - id 已存在但正文或元数据变了 → updated
    - id 不存在 → new

    Returns: (需写入的文档列表, 跳过记录列表)
    """
    by_hash = {m["content_hash"]: m["doc_id"]
               for m in existing_meta if m.get("content_hash")}
    by_id = {m["doc_id"]: m for m in existing_meta}
    batch_hashes: dict[str, str] = {}
    to_write: list[dict] = []
    skipped: list[dict] = []

    for doc in docs:
        h = doc.get("content_hash") or content_hash(doc.get("content", ""))
        doc["content_hash"] = h
        did = doc["id"]

        if h in by_hash and by_hash[h] != did:
            skipped.append({"id": did, "title": doc.get("title", ""),
                            "status": "duplicate", "duplicate_of": by_hash[h]})
            continue
        if h in batch_hashes and batch_hashes[h] != did:
            skipped.append({"id": did, "title": doc.get("title", ""),
                            "status": "duplicate", "duplicate_of": batch_hashes[h]})
            continue
        batch_hashes[h] = did

        old = by_id.get(did)
        if old is None:
            doc["_ingest_status"] = "new"
            to_write.append(doc)
            continue
        meta_same = all(
            str(old.get(f) or "") == str(doc.get(f) or "")
            for f in _META_COMPARE_FIELDS
        )
        if old.get("content_hash") == h and meta_same:
            skipped.append({"id": did, "title": doc.get("title", ""),
                            "status": "unchanged"})
            continue
        doc["_ingest_status"] = "updated"
        to_write.append(doc)

    return to_write, skipped


async def ingest_documents(
    kb,
    docs: list[dict],
    *,
    dry_run: bool = False,
    today: str | None = None,
) -> dict:
    """把文档列表增量写入知识库（去重 + 版本取代 + 双索引）。

    - 去重：plan_ingest 对比 knowledge.db 现有文档；
    - 版本管理：新文档 `supersedes` 指向旧 doc_id → 旧文档标 expire_date
      （取新文档 effective_date，缺省今天），检索降权 + 引用过期标注；
    - dry_run=True 只算计划不写入。
    """
    store = getattr(kb, "_store", None)
    existing_meta = (
        await asyncio.to_thread(store.list_doc_meta) if store is not None else []
    )
    existing_by_id = {m["doc_id"]: m for m in existing_meta}

    to_write, skipped = plan_ingest(docs, existing_meta)
    today_str = today or date.today().isoformat()

    superseded: list[dict] = []
    for doc in to_write:
        old_id = (doc.get("supersedes") or "").strip()
        if not old_id or old_id not in existing_by_id:
            continue
        new_expire = (doc.get("effective_date") or "").strip() or today_str
        old_meta = existing_by_id[old_id]
        if old_meta.get("expire_date") == new_expire:
            continue
        # 同一批次里被多次取代时只保留第一次
        if any(s["id"] == old_id for s in superseded):
            continue
        superseded.append({"id": old_id, "expire_date": new_expire,
                           "superseded_by": doc["id"]})
        existing_by_id[old_id] = {**old_meta, "expire_date": new_expire}

    # 边界：同一批里旧文档自身也被修订写入时，写入的旧文档也要带上过期日，
    # 避免后续 upsert 把刚标记的 expire_date 覆盖回空
    superseded_map = {s["id"]: s["expire_date"] for s in superseded}
    for doc in to_write:
        if doc["id"] in superseded_map and not (doc.get("expire_date") or "").strip():
            doc["expire_date"] = superseded_map[doc["id"]]

    chunks = 0
    if not dry_run:
        # 先写新文档，再标记被取代旧文档（新文档入库失败时旧文档不会被误标过期）
        if to_write:
            chunks = await kb.upsert_documents(to_write)
        for item in superseded:
            await kb.mark_expired(item["id"], item["expire_date"])

    warnings = {
        d["id"]: validate_metadata(d) for d in to_write if validate_metadata(d)
    }
    result = {
        "dry_run": dry_run,
        "ingested": [{"id": d["id"], "title": d.get("title", ""),
                      "status": d.get("_ingest_status", "new"),
                      "content_hash": d.get("content_hash", "")}
                     for d in to_write],
        "superseded": superseded,
        "skipped": skipped,
        "chunks": chunks,
        "warnings": warnings,
    }
    logger.info("语料入库%s：写入 %d 篇（%d 块），跳过 %d 篇，取代旧版 %d 篇，告警 %d 篇",
                "（演练）" if dry_run else "", len(to_write), chunks,
                len(skipped), len(superseded), len(warnings))
    return result


def is_expired_doc(doc: dict, today: date | None = None) -> bool:
    """文档是否已过期（透传 knowledge_base.is_expired，便于管线侧判断）。"""
    return is_expired(doc.get("expire_date", ""), today=today)
