#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""医疗知识库语料扩充管线（三期）：把一批原始语料增量入库（FTS5 + Chroma 双索引）。

支持的语料：JSON（policy_knowledge 同结构）/ Markdown / TXT / DOCX / PDF 文本层。
扫描版 PDF：默认进隔离区（不阻塞主索引）；加 --ocr 时用 PyMuPDF 渲染页面
+ 现有 OCR 服务（OCR.space）识别后入库，OCR 仍为空则进隔离区。

用法（在 backend/ 目录下运行）：
    python scripts/kb_ingest.py --dir ../data/kb_corpus --category 门诊慢病政策
    python scripts/kb_ingest.py ../data/kb_corpus/门诊慢病政策.docx --source 温州市医保局
    python scripts/kb_ingest.py --dir ../data/kb_corpus --dry-run --report ingest_report.json
    python scripts/kb_ingest.py --dir ../data/kb_corpus --ocr

分类/来源默认值也可写在 Markdown front-matter 或同名 `<文件>.meta.json`；
版本取代：语料元数据写 `supersedes: 旧doc_id`，旧文档自动标过期（新文档
生效日或入库当天），检索降权 + 引用加“已过期”标注。
"""

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.config import settings  # noqa: E402
from app.services.kb_corpus import (  # noqa: E402
    SUPPORTED_EXTS,
    ScannedPDFError,
    build_document,
    extract_documents,
    ingest_documents,
    render_pdf_pages,
)
from app.services.knowledge_base import KnowledgeBase  # noqa: E402

logger = logging.getLogger(__name__)


def _collect_files(targets: list[str]) -> list[Path]:
    """收集语料文件（目录递归，跳过隐藏/元数据 sidecar 文件）。"""
    files: list[Path] = []
    for raw in targets:
        p = Path(raw)
        if not p.is_absolute():
            p = Path.cwd() / p
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if not f.is_file() or f.name.startswith("."):
                    continue
                if f.name.endswith(".meta.json") or f.name.lower() == "readme.md":
                    continue
                files.append(f)
        elif p.is_file():
            files.append(p)
        else:
            print(f"⚠️ 跳过不存在的路径: {raw}")
    return files


async def _ocr_pdf(path: Path, defaults: dict) -> dict | None:
    """扫描版 PDF 前置 OCR：渲染页面 → OCR 服务识别 → 文档字典；无文本返回 None。"""
    from app.services.ocr_service import get_ocr_service

    ocr = get_ocr_service()
    if not getattr(ocr, "_initialized", False):
        print(f"   ⚠️ OCR 服务未配置 API Key，无法识别 {path.name}")
        return None
    images = render_pdf_pages(path, max_pages=20)
    texts: list[str] = []
    for idx, img in enumerate(images, 1):
        text = await ocr.recognize_text(img, f"{path.stem}_p{idx}.png")
        if text.strip():
            texts.append(text.strip())
    text = "\n".join(texts).strip()
    if not text:
        return None
    return build_document(
        title=path.stem,
        content=text,
        category=str(defaults.get("category") or ""),
        source=str(defaults.get("source") or ""),
        publish_date=str(defaults.get("publish_date") or ""),
        effective_date=str(defaults.get("effective_date") or ""),
    )


async def run(args) -> int:
    targets = args.paths or [str(args.dir)]
    files = _collect_files(targets)
    if not files:
        print(f"❌ 没有找到语料文件（目录: {args.dir}）")
        return 1

    defaults = {
        "category": args.category or "",
        "source": args.source or "",
        "publish_date": args.publish_date or "",
        "effective_date": args.effective_date or "",
        "version": args.version or "",
    }

    docs: list[dict] = []
    quarantine: list[dict] = []
    for path in files:
        if path.suffix.lower() not in SUPPORTED_EXTS:
            quarantine.append({"path": str(path), "reason": "不支持的文件类型"})
            continue
        try:
            docs.extend(extract_documents(path, defaults=defaults))
        except ScannedPDFError as e:
            if args.ocr:
                print(f"📷 扫描版 PDF 前置 OCR: {path.name}")
                try:
                    doc = await _ocr_pdf(path, defaults)
                except Exception as ocr_e:  # noqa: BLE001 —— OCR 失败同样只隔离该文件
                    logger.warning("扫描版 PDF 前置 OCR 失败 %s: %s", path.name, ocr_e)
                    doc = None
                if doc is not None:
                    doc["source_path"] = str(path)
                    docs.append(doc)
                    continue
            quarantine.append({"path": str(path), "reason": str(e)})
        except Exception as e:  # noqa: BLE001 —— 单个坏文件不阻塞整批
            quarantine.append({"path": str(path), "reason": f"{type(e).__name__}: {e}"})
            print(f"   ⚠️ 语料解析失败已隔离: {path.name}（{e}）")

    print(f"语料文件 {len(files)} 个 → 解析出 {len(docs)} 篇文档，隔离 {len(quarantine)} 个")

    persist = Path(settings.CHROMA_PERSIST_DIR)
    if not persist.is_absolute():
        persist = PROJECT_ROOT / persist
    kb = KnowledgeBase(embedding_api_key="", embedding_base_url="", embedding_model="")
    await kb.initialize(persist_dir=str(persist))

    result = await ingest_documents(kb, docs, dry_run=args.dry_run)
    result["files"] = len(files)
    result["parsed_docs"] = len(docs)
    result["quarantine"] = quarantine

    print(f"\n===== 入库结果{'（演练，不写入）' if args.dry_run else ''} =====")
    print(f"新增/更新 {len(result['ingested'])} 篇（{result['chunks']} 块）"
          f"，跳过 {len(result['skipped'])} 篇，版本取代 {len(result['superseded'])} 篇")
    for item in result["ingested"]:
        print(f"  [{item['status']}] {item['id']} {item['title']}")
    for item in result["skipped"]:
        extra = f"（同 {item['duplicate_of']}）" if item.get("duplicate_of") else ""
        print(f"  [跳过:{item['status']}] {item['id']} {item['title']}{extra}")
    for item in result["superseded"]:
        print(f"  [旧版过期] {item['id']} → expire_date={item['expire_date']}"
              f"（被 {item['superseded_by']} 取代）")
    for item in quarantine:
        print(f"  [隔离] {item['path']}：{item['reason']}")
    for did, warns in result["warnings"].items():
        print(f"  [元数据告警] {did}: {'；'.join(warns)}")

    if args.report:
        out = Path(args.report)
        if not out.is_absolute():
            out = PROJECT_ROOT / out
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n入库报告已写入 {out}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="医疗知识库语料扩充管线（增量入库）")
    parser.add_argument("paths", nargs="*", help="语料文件或目录（缺省用 --dir）")
    parser.add_argument("--dir", default=str(PROJECT_ROOT.parent / "data" / "kb_corpus"),
                        help="语料目录（缺省 data/kb_corpus）")
    parser.add_argument("--category", default="", help="默认分类（元数据未给时使用）")
    parser.add_argument("--source", default="", help="默认来源机构")
    parser.add_argument("--publish-date", default="", help="默认发布日期 YYYY-MM-DD")
    parser.add_argument("--effective-date", default="", help="默认生效日期 YYYY-MM-DD")
    parser.add_argument("--version", default="", help="默认版本号")
    parser.add_argument("--ocr", action="store_true", help="扫描版 PDF 先渲染页面调 OCR 再入库")
    parser.add_argument("--dry-run", action="store_true", help="只演练不写入")
    parser.add_argument("--report", default="", help="入库报告 JSON 输出路径")
    args = parser.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
