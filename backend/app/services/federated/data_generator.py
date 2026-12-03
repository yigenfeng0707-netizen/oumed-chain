"""Synthetic heterogeneous EHR generator: 3 simulated hospitals.

Task: heart-failure 30-day readmission prediction.

P0-2 真异构源映射：三家医院各自以**自己的源 schema** 产出数据
（不同列名 / 不同单位 / 不同编码——HL7 导出、检验科中文缩写、公卫简表），
再经 app/services/federated/mappers.py 归一为 CDM 统一口径后才能联邦建模。
这是 NHS FDP 第一课（先统一数据模型）在数据层的落地：
没有映射层，三家源数据根本无法联合（见 tests/test_cdm_mapping.py 负向测试）。

Hospitals draw biased slices of a shared patient population with
site-specific measurement noise and missingness, so single-site models
are structurally weaker than a federated one. All data is synthetic —
zero privacy/compliance risk for demos.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# CDM 统一特征（联邦特征工程契约；node_agent/trainer.FEATURES 与此严格一致）
FEATURES = [
    "age", "sex_male", "bmi", "systolic_bp", "hba1c", "creatinine",
    "ejection_fraction", "sodium", "hemoglobin", "prior_admissions",
    "comorbidity_count", "polypharmacy", "followup_planned",
]
TARGET = "readmit_30d"

HOSPITALS = {
    # 规模 / 患者结构 / 检验能力 / 随访水平各不相同 —— 真实基层医疗格局的缩影
    "A_三甲医院": dict(n=4200, age_mean=71, age_std=11, care_effect=-0.30,
                    lab_noise=0.02, missing_ef=0.05, missing_hba1c=0.05,
                    followup_rate=0.86),
    "B_县人民医院": dict(n=2400, age_mean=68, age_std=13, care_effect=-0.05,
                     lab_noise=0.06, missing_ef=0.12, missing_hba1c=0.10,
                     followup_rate=0.68),
    "C_社区卫生中心": dict(n=1100, age_mean=64, age_std=15, care_effect=+0.08,
                       lab_noise=0.10, missing_ef=0.22, missing_hba1c=0.20,
                       followup_rate=0.55),
}

# ---------------------------------------------------------------------------
# 源 schema 元数据（展示与映射器共用；单位/编码异构是本模块的核心事实）
# ---------------------------------------------------------------------------

SOURCE_SCHEMAS: dict[str, dict] = {
    "A_三甲医院": {
        "dialect": "HL7 风格导出",
        "columns": ["patient_id", "age_yrs", "sex", "BMI", "SBP_mmHg", "HbA1c_pct",
                    "SCr_mg_dL", "EF_pct", "Na_mmol_L", "Hb_g_L", "prior_admissions",
                    "comorbidity_count", "polypharmacy_count", "followup_plan",
                    "readmit_30d"],
        "units": {"HbA1c_pct": "%(NGSP)", "SCr_mg_dL": "mg/dL", "Hb_g_L": "g/L",
                  "SBP_mmHg": "mmHg"},
        "encodings": {"sex": "M/F", "followup_plan": "Y/N"},
    },
    "B_县人民医院": {
        "dialect": "检验科中文缩写",
        "columns": ["住院号", "年龄", "性别", "体质指数", "收缩压_kPa",
                    "糖化血红蛋白_mmol", "血肌酐_umol", "超声EF_pct", "血钠_mmol_L",
                    "血红蛋白_g_L", "既往住院次数", "合并症数", "合用药品数",
                    "计划随访", "再入院_30d"],
        "units": {"收缩压_kPa": "kPa", "糖化血红蛋白_mmol": "mmol/L(IFCC)",
                  "血肌酐_umol": "μmol/L", "血红蛋白_g_L": "g/L"},
        "encodings": {"性别": "男/女", "计划随访": "是/否"},
    },
    "C_社区卫生中心": {
        "dialect": "公卫随访简表",
        "columns": ["编号", "年龄", "性别", "体质指数", "诊室收缩压_mmHg", "糖化_百分比",
                    "血肌酐_mg_dL", "室壁运动短缩率_FS_pct", "血钠_mmol_L",
                    "血红蛋白_g_dL", "住院史", "慢病数", "服药种数", "已随访",
                    "半年内再入院"],
        "units": {"糖化_百分比": "%", "血肌酐_mg_dL": "mg/dL",
                  "室壁运动短缩率_FS_pct": "%(FS，非 EF)", "血红蛋白_g_dL": "g/dL"},
        "encodings": {"性别": "1=男/2=女", "已随访": "0/1"},
    },
}


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-z))


def _true_logit(df: pd.DataFrame, care_effect: float) -> np.ndarray:
    """Ground-truth risk model shared by the whole population."""
    creatinine_excess = np.clip(df["creatinine"] - 1.0, 0, None)
    bmi_excess = np.clip(df["bmi"] - 27.5, 0, None)
    z = (
        -2.65  # 基准校准：全人群 30 天再入院率约 20%，贴近真实心衰流行病学
        + 0.042 * df["age"]
        + 0.27 * df["prior_admissions"]
        + 0.21 * df["comorbidity_count"]
        - 0.047 * df["ejection_fraction"]
        + 0.50 * (df["hba1c"] > 8.0).astype(float)
        + 0.45 * creatinine_excess
        + 0.05 * bmi_excess
        - 0.32 * df["followup_planned"]
        + 0.04 * df["polypharmacy"]
        - 0.25 * df["sex_male"]
        + care_effect
    )
    return z


def generate_hospital_raw(name: str, rng: np.random.Generator) -> pd.DataFrame:
    """生成一家医院的**源 schema** 数据（异构列名/单位/编码，含缺失与测量噪声）。

    抽样顺序与旧版逐位一致（保证统计口径与可复现性不变），
    差别仅在渲染层：同一份人群真值按本院方言落表。
    """
    cfg = HOSPITALS[name]
    n = cfg["n"]
    age = np.clip(rng.normal(cfg["age_mean"], cfg["age_std"], n), 30, 100)
    sex_male = (rng.random(n) < 0.52).astype(float)
    bmi = np.clip(rng.normal(25.5, 3.8, n), 15, 45)
    systolic_bp = np.clip(rng.normal(138, 20, n), 80, 230)
    hba1c = np.clip(rng.gamma(6.0, 1.05, n) + 0.9, 3.5, 16)
    creatinine = np.clip(rng.lognormal(0.0, 0.32, n) * 0.95 + 0.15, 0.3, 8)
    ejection_fraction = np.clip(rng.normal(48, 11, n), 10, 75)
    sodium = np.clip(rng.normal(139, 3.4, n), 120, 152)
    hemoglobin = np.clip(rng.normal(12.4, 1.9, n), 5, 19)
    prior_admissions = rng.poisson(0.9, n).astype(float)
    comorbidity_count = np.clip(rng.poisson(2.3, n), 0, 10).astype(float)
    polypharmacy = np.clip(rng.poisson(3.2, n), 0, 15).astype(float)
    followup_planned = (rng.random(n) < cfg["followup_rate"]).astype(float)

    # 测量层：小医院仪器/流程差异 → 特征含噪 + 缺失（缺失保持 NaN，映射器负责填补）
    noise = 1.0 + rng.normal(0, cfg["lab_noise"], (n, 1))
    noisy = {}
    for col in ("hba1c", "creatinine", "ejection_fraction"):
        noisy[col] = {"hba1c": hba1c, "creatinine": creatinine,
                      "ejection_fraction": ejection_fraction}[col] * noise.ravel() \
            * (1 + rng.normal(0, cfg["lab_noise"], n))
    for col, p in (("ejection_fraction", cfg["missing_ef"]),
                   ("hba1c", cfg["missing_hba1c"])):
        mask = rng.random(n) < p
        noisy[col] = np.where(mask, np.nan, noisy[col])

    p = _sigmoid(_true_logit(pd.DataFrame({
        "age": age, "sex_male": sex_male, "bmi": bmi, "systolic_bp": systolic_bp,
        "hba1c": hba1c, "creatinine": creatinine,
        "ejection_fraction": ejection_fraction, "sodium": sodium,
        "hemoglobin": hemoglobin, "prior_admissions": prior_admissions,
        "comorbidity_count": comorbidity_count, "polypharmacy": polypharmacy,
        "followup_planned": followup_planned,
    }), cfg["care_effect"]))
    target = (rng.random(n) < p).astype(int)

    # ---- 渲染为本院源 schema（单位/编码异构在此落地） ----
    if name == "A_三甲医院":
        df = pd.DataFrame({
            "patient_id": [f"A{i:06d}" for i in range(n)],
            "age_yrs": np.round(age, 1),
            "sex": np.where(sex_male == 1, "M", "F"),
            "BMI": np.round(bmi, 1),
            "SBP_mmHg": np.round(systolic_bp, 0),
            "HbA1c_pct": np.round(noisy["hba1c"], 2),
            "SCr_mg_dL": np.round(noisy["creatinine"], 2),
            "EF_pct": np.round(noisy["ejection_fraction"], 0),
            "Na_mmol_L": np.round(sodium, 1),
            "Hb_g_L": np.round(hemoglobin * 10.0, 1),  # g/dL → g/L
            "prior_admissions": prior_admissions.astype(int),
            "comorbidity_count": comorbidity_count.astype(int),
            "polypharmacy_count": polypharmacy.astype(int),
            "followup_plan": np.where(followup_planned == 1, "Y", "N"),
            "readmit_30d": target,
        })
    elif name == "B_县人民医院":
        df = pd.DataFrame({
            "住院号": [f"B{i:06d}" for i in range(n)],
            "年龄": np.round(age, 1),
            "性别": np.where(sex_male == 1, "男", "女"),
            "体质指数": np.round(bmi, 1),
            "收缩压_kPa": np.round(systolic_bp / 7.501, 1),  # mmHg → kPa
            "糖化血红蛋白_mmol": np.round((noisy["hba1c"] - 2.152) / 0.09148, 1),
            # NGSP% → IFCC mmol/L
            "血肌酐_umol": np.round(noisy["creatinine"] * 88.4, 1),  # mg/dL → μmol/L
            "超声EF_pct": np.round(noisy["ejection_fraction"], 0),
            "血钠_mmol_L": np.round(sodium, 1),
            "血红蛋白_g_L": np.round(hemoglobin * 10.0, 1),  # g/dL → g/L
            "既往住院次数": prior_admissions.astype(int),
            "合并症数": comorbidity_count.astype(int),
            "合用药品数": polypharmacy.astype(int),
            "计划随访": np.where(followup_planned == 1, "是", "否"),
            "再入院_30d": target,
        })
    else:  # C_社区卫生中心
        df = pd.DataFrame({
            "编号": [f"C{i:06d}" for i in range(n)],
            "年龄": np.round(age, 1),
            "性别": np.where(sex_male == 1, 1, 2),  # 1=男 2=女
            "体质指数": np.round(bmi, 1),
            "诊室收缩压_mmHg": np.round(systolic_bp, 0),
            "糖化_百分比": np.round(noisy["hba1c"], 1),
            "血肌酐_mg_dL": np.round(noisy["creatinine"], 2),
            "室壁运动短缩率_FS_pct": np.round(noisy["ejection_fraction"] * 0.55, 1),
            # FS ≈ EF×0.55（基层常报短缩率而非 EF）
            "血钠_mmol_L": np.round(sodium, 1),
            "血红蛋白_g_dL": np.round(hemoglobin, 1),
            "住院史": prior_admissions.astype(int),
            "慢病数": comorbidity_count.astype(int),
            "服药种数": polypharmacy.astype(int),
            "已随访": followup_planned.astype(int),
            "半年内再入院": target,
        })
    return df


def generate_hospital(name: str, rng: np.random.Generator) -> pd.DataFrame:
    """一家医院的 CDM 统一口径数据（源 schema → mapper → CDM，缺失本院中位数填补）。"""
    from app.services.federated.mappers import HOSPITAL_MAPPERS

    return HOSPITAL_MAPPERS[name].to_cdm(generate_hospital_raw(name, rng))


def build_datasets(seed: int = 2026) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame]]:
    """一次生成三家医院的（源 schema, CDM 统一口径）双份数据。"""
    rng = np.random.default_rng(seed)
    raw = {name: generate_hospital_raw(name, rng) for name in HOSPITALS}
    from app.services.federated.mappers import HOSPITAL_MAPPERS, map_all
    return raw, map_all(raw)


def generate_all_raw(seed: int = 2026) -> dict[str, pd.DataFrame]:
    """三家医院源 schema 数据（异构，未经映射——直接联合建模会失败）。"""
    rng = np.random.default_rng(seed)
    return {name: generate_hospital_raw(name, rng) for name in HOSPITALS}


def generate_all(seed: int = 2026) -> dict[str, pd.DataFrame]:
    """三家医院 CDM 统一口径数据（联邦管线的输入）。"""
    return build_datasets(seed)[1]


if __name__ == "__main__":
    raw, cdm = build_datasets()
    for name in HOSPITALS:
        print(f"{name}: n={len(cdm[name])}, 阳性率={cdm[name][TARGET].mean():.1%}, "
              f"平均年龄={cdm[name]['age'].mean():.1f}, "
              f"源列数={len(raw[name].columns)} ({SOURCE_SCHEMAS[name]['dialect']})")
