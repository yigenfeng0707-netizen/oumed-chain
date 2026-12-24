"""软著程序说明书 Word 生成：按「第 N 页」分块翻页，截图按页插入。

运行：backend/.venv/Scripts/python scripts/gen_ruanzhu_docx.py [件号 ...]
  不带参数生成全部；只重出某几件时给件号（如 `4 7`）。
输出：docs/软著申请/程序说明书-<件号>-*.docx（docx 不进 git，本地重建）
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "软著申请"
SHOTS = ROOT / "docs" / "screenshots"

INK = RGBColor(0x1E, 0x29, 0x3B)
GRAY = RGBColor(0x64, 0x74, 0x8B)
BODY_FONT = "微软雅黑"
MONO_FONT = "Consolas"

# 说明书 → 截图（页号 → docs/screenshots 文件名）。
# 说明书增删页后页号会移位、新增「界面参见截图」行时须同步，否则该页不出图（渲染时会告警）
SHOT_MAP = {
    "程序说明书-4-数链医疗数据本体引擎V1.0.md": {
        3: "11-CDM本体页-对象目录.png",
        8: "12-CDM本体页-Ask数链.png",
        9: "15-CDM本体页-判别路由.png",
        10: "16-CDM本体页-参数抽取.png",
    },
    "程序说明书-5-数链数据产品交易质保门系统V1.0.md": {
        5: "13-数据要素市场-质保应用.png",
    },
    "程序说明书-6-数链医疗数据治理冲突裁定系统V1.0.md": {
        8: "14-委托方治理台.png",
    },
    "程序说明书-7-数链医疗智能体决策治理系统V1.0.md": {
        6: "17-委托方治理台-复核队列.png",
        8: "18-委托方治理台-规则演化.png",
    },
}


def doc_no(md_name: str) -> str:
    """说明书 md 文件名里的件号（程序说明书-4-… → "4"）。"""
    return md_name.split("-")[1]


def set_run_font(run, size=10.5, bold=False, color=INK, font=BODY_FONT):
    run.font.name = "Segoe UI"
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    r = run._element.rPr.rFonts
    r.set(qn("w:eastAsia"), font)


def add_para(doc, text="", size=10.5, bold=False, color=INK, indent=None,
             space_after=3, space_before=0, line=1.25, font=BODY_FONT):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_after = Pt(space_after)
    pf.space_before = Pt(space_before)
    pf.space_before = Pt(0)
    pf.line_spacing = line
    if indent is not None:
        pf.first_line_indent = Cm(indent)
    if text:
        run = p.add_run(text)
        set_run_font(run, size=size, bold=bold, color=color, font=font)
    return p


def add_table(doc, rows: list[list[str]]):
    table = doc.add_table(rows=len(rows), cols=len(rows[0]))
    table.style = "Table Grid"
    for i, row in enumerate(rows):
        for j, cell in enumerate(row):
            c = table.cell(i, j)
            c.text = ""
            run = c.paragraphs[0].add_run(cell)
            set_run_font(run, size=9.5, bold=(i == 0))
    doc.add_paragraph().paragraph_format.space_after = Pt(0)


def add_image(doc, path: Path):
    if not path.exists():
        print(f"  !! 截图缺失: {path}")
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(str(path), width=Cm(14))
    print(f"  ++ 插图 {path.name}")


def render(md_path: Path, out_path: Path):
    text = md_path.read_text(encoding="utf-8")
    shots = SHOT_MAP.get(md_path.name, {})

    doc = Document()
    section = doc.sections[0]
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.3)
    section.right_margin = Cm(2.3)

    blocks = re.split(r"^## 第\s*(\d+)\s*页[：:]", text, flags=re.M)
    # blocks: [前言, 页号, 内容, 页号, 内容...]
    for idx in range(1, len(blocks), 2):
        page_no = int(blocks[idx])
        content = blocks[idx + 1]
        if page_no > 1:
            doc.add_page_break()

        title_line, _, body = content.partition("\n")
        h = doc.add_heading(level=1)
        run = h.add_run(f"第 {page_no} 页：{title_line.strip()}")
        set_run_font(run, size=15, bold=True, color=INK)

        lines = body.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i]
            s = line.strip()
            if not s:
                i += 1
                continue
            if s.startswith("### "):
                add_para(doc, s[4:], size=12, bold=True, space_before=4)
            elif s.startswith("## "):
                pass
            elif s.startswith("> "):
                add_para(doc, s[2:], size=8.5, color=GRAY)
            elif s.startswith("|"):
                rows = []
                while i < len(lines) and lines[i].strip().startswith("|"):
                    cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                    if not all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                        rows.append(cells)
                    i += 1
                add_table(doc, rows)
                continue
            elif line.startswith("    ") and not s.startswith(("1.", "2.", "3.", "4.", "5.",
                                                              "6.", "7.", "8.", "9.")):
                add_para(doc, line[4:], size=8.5, color=GRAY, font=MONO_FONT, space_after=0)
            elif re.match(r"^\d+\. ", s):
                add_para(doc, s, indent=0.74)
            elif s.startswith("界面参见截图"):
                add_para(doc, s, size=9, color=GRAY)
                img = shots.get(page_no)
                if img:
                    add_image(doc, SHOTS / img)
                else:
                    print(f"  !! 第 {page_no} 页写了「界面参见截图」但 SHOT_MAP 未登记该页")
            else:
                add_para(doc, s)
            i += 1

    doc.save(out_path)
    print(f"{out_path.name} 完成")


if __name__ == "__main__":
    known = {doc_no(name) for name in SHOT_MAP}
    wanted = sys.argv[1:] or sorted(known)
    unknown = [w for w in wanted if w not in known]
    if unknown:
        sys.exit(f"未知件号：{' '.join(unknown)}（可选：{' '.join(sorted(known))}）")
    for md_name in SHOT_MAP:
        if doc_no(md_name) in wanted:
            md_path = DOCS / md_name
            render(md_path, md_path.with_suffix(".docx"))
