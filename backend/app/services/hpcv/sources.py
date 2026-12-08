"""五源 schema 元数据 + ODS CSV 加载（贴源层，只读、不可变）。

五源对应课题「一主五源」的五个数据源，schema 方言真实互异（列名/编码/人员键格式）：
- SRC1 省公卫回流：中文列、证件号哈希、是/否授权、中文判定（阳性/阴性/灰区/无效）
- SRC2 E护士就诊消息：英文列、EN- 前缀患者键、Y/N 授权、符号判定（+/-/±/invalid）
- SRC3 检测设备读数：裸读数（13C/14C + DOB/DPM + 质控标志），无人员信息
- SRC4 社区现场登记：拼音列、1/0 编码、括号符号判定（(+)/(-)/(±)/无效）
- SRC5 院内内镜病理：中文文本报告（无统一分级编码，平台按 R-E1~E5 规则重判）

另有居民主数据（persons，平台统一维护、各节点只读引用）与推流随访/院内治疗
两条平台侧记录。所有文件由 scripts/generate_hpcv_sources.py 生成（固定种子可复现）。
"""

from __future__ import annotations

import os

import pandas as pd

# ODS 目录：<repo>/data/hpcv/raw（deploy 随 data/ 打包分发）
# sources.py 位于 backend/app/services/hpcv/，向上 5 层到仓库根
_RAW_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))),
    "data", "hpcv", "raw",
)

# 五源 schema 元数据（联邦页/数据全景展示 + G0 到齐校验）
SOURCE_SCHEMAS: dict[str, dict] = {
    "src1_gongwei": {
        "file": "src1_gongwei.csv", "label": "SRC1 省公卫回流",
        "dialect": "中文列 · 证件号哈希 · 是/否授权 · 中文判定（阳性/阴性/灰区/无效）",
        "person_key": "人员编号", "frequency": "T+1 批量",
    },
    "src2_enurse": {
        "file": "src2_enurse.csv", "label": "SRC2 E护士就诊消息",
        "dialect": "英文列 · EN- 前缀患者键 · Y/N 授权 · 符号判定（+/-/±/invalid）",
        "person_key": "patient_no", "frequency": "实时订阅（按日切片）",
    },
    "src3_device": {
        "file": "src3_device.csv", "label": "SRC3 检测设备读数",
        "dialect": "裸读数（13C/14C · DOB/DPM · 质控标志），无人员信息，按盒码对账",
        "person_key": "", "frequency": "设备直采（按日切片）",
    },
    "src4_field": {
        "file": "src4_field.csv", "label": "SRC4 社区现场登记",
        "dialect": "拼音列 · 1/0 编码 · 括号符号判定（(+)/(-)/(±)/无效）",
        "person_key": "rybh", "frequency": "实时录入（按日切片）",
    },
    "src5_endoscopy": {
        "file": "src5_endoscopy.csv", "label": "SRC5 院内内镜病理",
        "dialect": "中文文本报告 · 无统一分级编码（平台按 R-E1~E5 规则重判）",
        "person_key": "人员编号", "frequency": "按日",
    },
}

# 支撑文件（居民主数据 + 平台侧推流/院内治疗）
SUPPORT_FILES = {
    "persons": "persons.csv",
    "followup": "followup.csv",
    "treatment": "treatment.csv",
}


def raw_dir() -> str:
    return _RAW_DIR


def load_sources(data_dir: str | None = None) -> dict[str, pd.DataFrame]:
    """加载五源 + 支撑文件（ODS 只读）。缺文件抛 FileNotFoundError（G0 源完整性）。"""
    base = data_dir or _RAW_DIR
    out: dict[str, pd.DataFrame] = {}
    for key, meta in SOURCE_SCHEMAS.items():
        path = os.path.join(base, meta["file"])
        if not os.path.exists(path):
            raise FileNotFoundError(f"五源缺失：{meta['label']}（{path}）")
        out[key] = pd.read_csv(path, encoding="utf-8-sig")
    for key, fname in SUPPORT_FILES.items():
        path = os.path.join(base, fname)
        if not os.path.exists(path):
            raise FileNotFoundError(f"支撑文件缺失：{fname}（{path}）")
        out[key] = pd.read_csv(path, encoding="utf-8-sig")
    return out


def source_overview() -> list[dict]:
    """五源全景（前端数据源卡片用）：方言/键/频率/文件。"""
    return [
        {"key": key, **meta} for key, meta in SOURCE_SCHEMAS.items()
    ]
