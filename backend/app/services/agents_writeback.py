"""智能体回写分级登记表（P2-1 · 对标 NHS「回写三深浅」）。

回写 = 结论进入业务系统与工作流，而非停留在报表里。三级标尺：
- L1 告警长在决策点：告警/结论内嵌运营工具，与待采取的动作相连；
- L2 采集直入正式资产：护理点/治理点采集直接进入正式数据资产（可被产品/联邦引用）；
- L3 LLM 经本体问答：自然语言提问经本体跨域查询并综合解读。

演示叙事：平台能说清每个 AI 能力走到哪一步——这本身就是治理成熟度。
"""

from __future__ import annotations

# agent_key（orchestrator 意图键）→ 回写层级登记
AGENT_WRITEBACK_LEVELS: list[dict] = [
    # ---- L1：告警长在决策点 ----
    {"agent": "coverage", "label": "权益管家", "level": "L1",
     "evidence": "待遇计算结论内嵌对话决策点，报销差额即时可行动",
     "writeback": "无落库（结论即决策）"},
    {"agent": "claims", "label": "报销助手", "level": "L1",
     "evidence": "预审结论直接给出材料清单与缺失项，嵌入报销准备动作",
     "writeback": "无落库（结论即决策）"},
    {"agent": "health_profile", "label": "健康卫士", "level": "L1",
     "evidence": "主动预警扫描（proactive-alerts）推送至登录与对话入口",
     "writeback": "预警不落库，基于正式资产实时计算"},
    {"agent": "policy", "label": "政策参谋", "level": "L1",
     "evidence": "政策匹配结论与可申报动作相连（脑电/影像联动政策计数留痕）",
     "writeback": "policy_link_count 留痕于 eeg/imaging 资产"},
    {"agent": "drug", "label": "药品卫士", "level": "L1",
     "evidence": "批准文号/有效期核验告警长在拍照识别决策点",
     "writeback": "无落库（结论即决策）"},
    # ---- L2：采集直入正式资产 ----
    {"agent": "governance", "label": "病历治理", "level": "L2",
     "evidence": "persist=true：治理产物直入 governed_records 正式资产"
                 "（湖仓目录可见、可被数据产品/联邦引用、存证链防篡改）",
     "writeback": "governed_records（脱敏+结构化，原文不落库）"},
    {"agent": "body", "label": "档案管家", "level": "L2",
     "evidence": "对话/资料归档只增不删直入 body_records/body_documents 正式资产",
     "writeback": "body_records / body_documents / body_archive_files"},
    {"agent": "eeg", "label": "脑电卫士", "level": "L2",
     "evidence": "每次采集评估直入 eeg_records 正式资产（历史趋势可查）",
     "writeback": "eeg_records"},
    {"agent": "imaging", "label": "影像卫士", "level": "L2",
     "evidence": "AI 检测 + 医师在环复核结果直入 imaging_records 正式资产",
     "writeback": "imaging_records（含 final_findings 复核标注）"},
    {"agent": "cancer", "label": "泛癌卫士", "level": "L2",
     "evidence": "每次泛癌评估存档入 cancer_prediction_records（监管审计口径）",
     "writeback": "cancer_prediction_records"},
    {"agent": "security", "label": "安全守门", "level": "L2",
     "evidence": "患者授权操作直入 data_authorizations 正式资产（授权即资产）",
     "writeback": "data_authorizations"},
    # ---- L3：LLM 经本体问答 ----
    {"agent": "data", "label": "数据管家（Ask-数链）", "level": "L3",
     "evidence": "LLM 在本体查询目录上做意图选择，经 CDM 对象路径跨域查询，"
                 "回答附 ontology_trace 可解释面板",
     "writeback": "只读（本体语义查询）"},
]

LEVELS = {
    "L1": "告警长在决策点（结论内嵌工具与动作）",
    "L2": "采集直入正式资产（可被产品/联邦引用）",
    "L3": "LLM 经本体问答（跨域语义查询）",
}


def levels_catalog() -> dict:
    return {
        "levels": LEVELS,
        "agents": AGENT_WRITEBACK_LEVELS,
        "summary": {
            level: sum(1 for a in AGENT_WRITEBACK_LEVELS if a["level"] == level)
            for level in LEVELS
        },
    }
