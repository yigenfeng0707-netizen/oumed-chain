"""真实课题样例口径（HPCV-GV1.0-S2000V2.1）——平台展示层引用的静态快照。

与平台模拟管线（/overview、/gates，固定种子演示数据）分列展示，避免两套口径混淆。
数据源（均为已核验书面材料）：
- 医院 2026-12-13《医院确认单_收尾批次_医院回复》书面回复件；
- 2026-12-15 独立核验：工作区副本复跑 compute_kappa / validate_gates，与课题仓库
  12/13 产物逐项零差异（κ=0.9085、门禁 38 项逐行一致、fact_label 5/5 仲裁回写）；
- 字典 V1.4（2026-12-15 勘误版：血清 cutoff 4.0→15 AU/mL，医院书面同意，双轨披露留痕）。
真实样例不落平台库——本模块只承载「口径陈述」，不承载行级数据（数据不出院）。
"""

from __future__ import annotations

REAL_CALIBER: dict = {
    "dataset_version": "GV1.0-S2000V2.1",
    "sample_size": 2000,
    "structure": "12 张表（11 业务表 + 1 导出视图）/ 193 字段 / 5.06MB",
    "dictionary_version": "V1.4",
    "dictionary_note": "2026-12-15 勘误版：血清抗体阳性界值由 4.0 更正为 15 AU/mL"
                       "（医院 2026-12-13 书面同意；阴性 <15 / 阳性 ≥15）；双轨披露留痕，"
                       "管线从不按字典值判读，已交付数据标注值零影响",
    "double_annotation": {
        "n_filled": 100,
        "n_total": 100,
        "agree_rate": 0.950,
        "kappa": 0.9085,
        "threshold": 0.85,
        "passed": True,
        "disagree": 5,
        "arbitrated": 5,
        "closed": True,
        "note": "κ 只由两位标注人独立结果计算，仲裁不改变 κ；5 例仲裁结论与规则预标一致 5/5，"
                "两处医院书面结论（工作簿 12/11 + 回复件 12/13）互核一致",
    },
    "gates": {
        "total": 34,
        "passed": 28,
        "confirmed_limitations": 3,
        "failed": 3,
        "note": "三态口径：通过 28 + 已确认局限 3（医院书面）+ 未通过 3（G4 源数据真实缺陷："
                "46 例阳性 QC 无分级、试剂效期/设备批号未导出）；LLM 补充信号 3 条不计入；"
                "问题池 17 条全部随数据集披露",
    },
    "valid_persons": {"count": 1879, "total": 2000, "note": "纳排口径，医院书面确认；双口径披露"},
    "s_distribution": {"S1": 1268, "S2": 579, "S3": 139, "S4": 14},
    "endoscopy": {
        "gastro_pending": 1201,
        "colon": 1097,
        "status": "判读范围医院已确认无误；原始报告调阅「暂无法提供」——启动包已预制完毕"
                  "（判读手册 / 1,201 例工作簿 / 136 例双读清单 / κ 脚本），开放后 2 周内启动，"
                  "已列为 M1 全量建设前置条件",
    },
    "serum_cutoff": {"actual": 15.0, "deprecated_dict": 4.0, "unit": "AU/mL"},
    "sources": [
        "医院《医院确认单_收尾批次_医院回复》（2026-12-13 书面回复）",
        "收尾批次核验报告（2026-12-15，副本独立复跑零差异）",
        "TC609 高质量数据集四规范符合性审计报告（2026-12-15）",
    ],
    "updated_at": "2026-12-15",
    "disclaimer": "真实样例行级数据不出院；本端点仅承载经核验的口径陈述。平台队列/门禁页为"
                  "模拟演示数据（固定种子），两套口径分列、勿混用。",
}


def real_caliber() -> dict:
    """返回真实课题口径快照（深拷贝，防调用方改写常量）。"""
    import copy

    return copy.deepcopy(REAL_CALIBER)
