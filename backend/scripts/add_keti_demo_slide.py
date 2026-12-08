# -*- coding: utf-8 -*-
"""在课题汇报 PPT 的结尾页之前插入「依托医疗数链平台的原型验证」页（不改原文件，输出副本）。

页面内容与医疗数链平台 HPCV 集成实际交付一致（数字可现场演示复核）：
- 五源 → CDM → 主索引 R1-R4 → 门禁 G0-G5 → 双标一裁 → 数据产品 → 泛癌卫士消费
- 金标对账：1,200 居民 / Kappa 0.963 / 灰区闭环 93.02% / 有效人份 96.17% / 门禁 16/16
- 三个可复用组件的平台实现落点（主索引与去重 / 阶段门禁 / 标注管理）
"""

import copy
import os

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

SRC = r"D:\APPs\大数据燎原1207课题研究\课题大数据高价培训\第二组-幽门螺杆菌高质量数据集\HPCV-GV1.0课题汇报.pptx"
DST = os.path.join(os.path.dirname(SRC), "HPCV-GV1.0课题汇报_含数链演示页.pptx")

prs = Presentation(SRC)
n = len(prs.slides)
assert n >= 2, "PPT 页数异常"

# 取一页正文版式做底（与既有内页一致），在结尾页之前插入
layout = prs.slides[2].slide_layout
slide = prs.slides.add_slide(layout)

# 标题（版式无标题占位符时用文本框）
title = slide.shapes.title
if title is not None:
    title.text = "原型验证：十二字方法论在医疗数链平台的落地"
    title_box = title
else:
    title_box = slide.shapes.add_textbox(Inches(0.5), Inches(0.35), Inches(8.5), Inches(0.7))
for p in title_box.text_frame.paragraphs:
    for r in p.runs:
        r.font.size = Pt(28)
        r.font.bold = True
        r.font.color.rgb = RGBColor(0x0F, 0x2A, 0x43)
if title is None:
    r = title_box.text_frame.paragraphs[0].add_run()
    r.text = "原型验证：十二字方法论在医疗数链平台的落地"
    r.font.size = Pt(28)
    r.font.bold = True
    r.font.color.rgb = RGBColor(0x0F, 0x2A, 0x43)

def add_box(left, top, width, height, heading, lines, accent):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = heading
    p.runs[0].font.size = Pt(13)
    p.runs[0].font.bold = True
    p.runs[0].font.color.rgb = accent
    for line in lines:
        p = tf.add_paragraph()
        p.text = line
        p.runs[0].font.size = Pt(11)
        p.runs[0].font.color.rgb = RGBColor(0x33, 0x44, 0x55)
        p.space_after = Pt(2)

TEAL = RGBColor(0x0D, 0x94, 0x88)
VIOLET = RGBColor(0x6D, 0x28, 0xD9)
ROSE = RGBColor(0xBE, 0x12, 0x3C)

add_box(0.5, 1.5, 4.2, 2.2, "一条数据链，走通平台全部机制", [
    "五源接入 → CDM 映射（10 表 / 7 对象）",
    "主索引 R1-R4 合并 → 合并日志入传播存证链",
    "有效人份五条件 → S1-S5 / E1-E5 规则预标",
    "G0-G5 六门放行 → 门禁证书入存证链",
    "一人一档 k≥10 匿名导出 → 数据产品上架",
], TEAL)

add_box(4.95, 1.5, 4.2, 2.2, "「双标一裁」= 平台置信度分流", [
    "A 类 / 分歧 / S4 标注 → 人工复核队列（87 条）",
    "复核即仲裁：维持 / 降级 / 退回，结论回写标注",
    "复核存证链 + triage.reviewed 传播事件双链留痕",
    "C 类规则预标直通（预标覆盖率 ≥80% 的产能设计）",
], VIOLET)

add_box(0.5, 3.85, 4.2, 1.9, "金标对账（现场可复核）", [
    "队列 1,200 人（合并前 1,224，R2 合并 24）",
    "双人标注一致率 97.55% · Cohen's Kappa 0.963",
    "灰区复检闭环 93.02% · 有效人份占比 96.17%",
    "G0-G5 门禁 16/16 通过（与课题演示逐项一致）",
], ROSE)

add_box(4.95, 3.85, 4.2, 1.9, "三个可复用组件 → 平台实现", [
    "跨机构主索引与去重：R1-R4 规则引擎 + 合并日志",
    "阶段门禁数据质量：G0-G5 六门 + 问题池 + 证书",
    "标注管理：分层标注 + 置信度分流 + 仲裁闭环",
    "泛癌卫士消费：胃癌风险分层（T0/T1 特征防泄漏）",
], TEAL)

# 页脚口径声明
foot = slide.shapes.add_textbox(Inches(0.5), Inches(6.9), Inches(8.5), Inches(0.4))
tf = foot.text_frame
tf.word_wrap = True
p = tf.paragraphs[0]
p.text = "注：演示为模拟数据（固定种子可复现）；门禁阈值取课题建议值，待 M1 标准冻结会确认"
p.runs[0].font.size = Pt(9)
p.runs[0].font.color.rgb = RGBColor(0x94, 0xA3, 0xB8)

prs.save(DST)
print(f"已生成：{DST}（原文件未改动；共 {len(prs.slides)} 页，新增 1 页）")
