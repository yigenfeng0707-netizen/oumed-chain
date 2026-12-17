# 医疗知识库语料投递目录（data/kb_corpus）

把待入库的公开语料（政策原文 / 指南要点 / 患者教育 / 平台自助说明）放进本目录，
执行增量入库（FTS5 + Chroma 双索引，去重、不重建全库）：

```powershell
cd oumed-chain\backend
.\.venv\Scripts\python.exe scripts\kb_ingest.py --dir ..\data\kb_corpus --dry-run --report ingest_report.json
.\.venv\Scripts\python.exe scripts\kb_ingest.py --dir ..\data\kb_corpus
```

支持格式：

| 格式 | 说明 |
|---|---|
| `.md` | 支持 front-matter 元数据；无 front-matter 时取首个 `# 一级标题` 作标题 |
| `.txt` | 正文直接入库，元数据用 `--category/--source/--publish-date/--effective-date/--version` 默认值 |
| `.json` | 与 `data/policy_knowledge.json` 同结构（对象 / 数组 / `{"documents": [...]}`） |
| `.docx` | 段落 + 表格抽取；元数据用同目录同名 `<文件>.meta.json` 或命令行默认值 |
| `.pdf` | 文本层抽取；扫描版（无文本层）默认进隔离区不阻塞主索引，`--ocr` 时 PyMuPDF 渲染页面调 OCR 服务 |

元数据字段（建议齐全，缺失只在入库报告告警）：

```yaml
---
title: 标题
category: 门诊慢病政策
source: 温州市医保局
publish_date: 2026-03-01      # 发布日
effective_date: 2026-04-01    # 生效日
expire_date: ""               # 失效日（为空表示长期有效）
version: v1
tags: 慢病,门诊
supersedes: policy_001        # 可选：取代的旧 doc_id（旧文档自动标过期降权）
---
```

说明：

- 正文完全相同的语料自动去重（跨库/批内指纹比对），同 id 正文变化视为修订更新；
- `expire_date` 已过期的文档仍可检索但 RRF 降权（×0.5），引用后追加「（已过期，请核对最新政策）」；
- 本 README 文件不参与入库；入库报告（`--report`）会列出新增/更新/跳过/隔离/元数据告警明细。
