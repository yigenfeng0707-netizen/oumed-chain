"""医院源 schema → CDM 统一口径映射器（P0-2 真异构源映射的核心）。

三家医院各持一个 SourceMapper：把本院方言（不同列名/单位/编码）归一为
CDM 统一口径（FEATURES + TARGET）。联邦管线只消费映射后的 CDM 数据，
永远不接触源 schema——这就是 NHS FDP「先统一数据模型」在数据层的形态。

单位换算（临床检验标准口径）：
- 血压 kPa → mmHg：×7.501
- 肌酐 μmol/L → mg/dL：÷88.4
- HbA1c IFCC mmol/L → NGSP %：% = 0.09148×IFCC + 2.152
- 血红蛋白 g/L → g/dL：÷10
- 室壁运动短缩率 FS% → EF%：EF ≈ FS/0.55（基层超声常报 FS）
"""

from __future__ import annotations

import pandas as pd

from app.services.federated.data_generator import FEATURES, TARGET

# CDM 特征 + 目标 + 站点标记（映射输出的唯一合法列序）
CDM_COLUMNS = [*FEATURES, TARGET, "site"]

KPA_TO_MMHG = 7.501
UMOL_TO_MGDL = 1.0 / 88.4
IFCC_TO_NGSP_M = 0.09148
IFCC_TO_NGSP_B = 2.152
GL_TO_GDL = 0.1
FS_TO_EF = 1.0 / 0.55


class SourceMapper:
    """一家医院的源 schema → CDM 映射器。"""

    def __init__(self, site: str, dialect: str, to_cdm_fn):
        self.site = site
        self.dialect = dialect
        self._to_cdm_fn = to_cdm_fn

    def to_cdm(self, df: pd.DataFrame) -> pd.DataFrame:
        """源 schema → CDM 统一口径（缺失用本院中位数填补，输出列序固定）。"""
        out = self._to_cdm_fn(df)
        # 缺失填补：联邦统计口径——用本院中位数（与旧版 generate_hospital 一致）
        for col in FEATURES:
            if out[col].isna().any():
                out[col] = out[col].fillna(out[col].median())
        out["site"] = self.site
        return out[CDM_COLUMNS]


def _map_a(df: pd.DataFrame) -> pd.DataFrame:
    """A_三甲医院（HL7 风格导出）：改名单 + 性别/随访编码 + 血红蛋白 g/L→g/dL。"""
    return pd.DataFrame({
        "age": df["age_yrs"],
        "sex_male": df["sex"].map({"M": 1, "F": 0}),
        "bmi": df["BMI"],
        "systolic_bp": df["SBP_mmHg"],
        "hba1c": df["HbA1c_pct"],
        "creatinine": df["SCr_mg_dL"],
        "ejection_fraction": df["EF_pct"],
        "sodium": df["Na_mmol_L"],
        "hemoglobin": df["Hb_g_L"] * GL_TO_GDL,
        "prior_admissions": df["prior_admissions"],
        "comorbidity_count": df["comorbidity_count"],
        "polypharmacy": df["polypharmacy_count"],
        "followup_planned": df["followup_plan"].map({"Y": 1, "N": 0}),
        TARGET: df["readmit_30d"],
    })


def _map_b(df: pd.DataFrame) -> pd.DataFrame:
    """B_县人民医院（检验科中文缩写）：中文列名 + kPa/IFCC/μmol/L/g/L 换算 + 男/女、是/否。"""
    return pd.DataFrame({
        "age": df["年龄"],
        "sex_male": df["性别"].map({"男": 1, "女": 0}),
        "bmi": df["体质指数"],
        "systolic_bp": df["收缩压_kPa"] * KPA_TO_MMHG,
        "hba1c": df["糖化血红蛋白_mmol"] * IFCC_TO_NGSP_M + IFCC_TO_NGSP_B,
        "creatinine": df["血肌酐_umol"] * UMOL_TO_MGDL,
        "ejection_fraction": df["超声EF_pct"],
        "sodium": df["血钠_mmol_L"],
        "hemoglobin": df["血红蛋白_g_L"] * GL_TO_GDL,
        "prior_admissions": df["既往住院次数"],
        "comorbidity_count": df["合并症数"],
        "polypharmacy": df["合用药品数"],
        "followup_planned": df["计划随访"].map({"是": 1, "否": 0}),
        TARGET: df["再入院_30d"],
    })


def _map_c(df: pd.DataFrame) -> pd.DataFrame:
    """C_社区卫生中心（公卫简表）：1/2 性别编码 + FS→EF 换算。"""
    return pd.DataFrame({
        "age": df["年龄"],
        "sex_male": df["性别"].map({1: 1, 2: 0, "1": 1, "2": 0}),
        "bmi": df["体质指数"],
        "systolic_bp": df["诊室收缩压_mmHg"],
        "hba1c": df["糖化_百分比"],
        "creatinine": df["血肌酐_mg_dL"],
        "ejection_fraction": df["室壁运动短缩率_FS_pct"] * FS_TO_EF,
        "sodium": df["血钠_mmol_L"],
        "hemoglobin": df["血红蛋白_g_dL"],
        "prior_admissions": df["住院史"],
        "comorbidity_count": df["慢病数"],
        "polypharmacy": df["服药种数"],
        "followup_planned": df["已随访"],
        TARGET: df["半年内再入院"],
    })


HOSPITAL_MAPPERS: dict[str, SourceMapper] = {
    "A_三甲医院": SourceMapper("A_三甲医院", "HL7 风格导出", _map_a),
    "B_县人民医院": SourceMapper("B_县人民医院", "检验科中文缩写", _map_b),
    "C_社区卫生中心": SourceMapper("C_社区卫生中心", "公卫随访简表", _map_c),
}


def map_all(raw: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """全部医院源数据 → CDM 统一口径。"""
    return {site: HOSPITAL_MAPPERS[site].to_cdm(df) for site, df in raw.items()}
