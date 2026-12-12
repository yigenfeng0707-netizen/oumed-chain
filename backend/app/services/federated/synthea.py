"""Synthea 真实数据路线加载器（P4 · 真实数据验证）。

Synthea（ONC 支持的开源合成患者生成器）是医疗数据团队的事实标准
「真实数据替身」：患者画像/就诊流/检验值由真实临床指南驱动生成，
比随机合成数据更贴近真实 EHR 统计结构。

输入：Synthea 标准 CSV 导出（output/csv/）：
  patients.csv / encounters.csv / observations.csv / conditions.csv / medications.csv

输出：encounter 级 CDM 特征矩阵（FEATURES + TARGET + site），直接进联邦管线
（与三家合成医院同一套 engine / 评估口径）。

特征工程契约（LOINC 驱动，缺失走站点中位数填补——与 mappers.SourceMapper 同口径）：
- age            索引住院 START − BIRTHDATE
- sex_male       GENDER == "M"
- systolic_bp    LOINC 8480-6（mmHg）
- bmi            LOINC 39156-5
- hba1c          LOINC 4548-4（% NGSP）
- creatinine     LOINC 2160-0（mg/dL）
- sodium         LOINC 2951-2（mmol/L）
- hemoglobin     LOINC 718-7（g/dL；UNITS 含 g/L 时 ÷10 换算）
- ejection_fraction   Synthea 标准导出无 EF 观测 → NaN → 站点中位数填补（诚实缺失）
- prior_admissions   索引住院前的住院次数
- comorbidity_count  索引时在活动期的不同疾病码数（慢病负担代理）
- polypharmacy       索引时在用药的不同药品码数（多重用药代理）
- followup_planned   出院后 14 天内有门诊/随访就诊（随访落地）
- readmit_30d (TARGET) 出院后 30 天内再次住院 = 1

站点划分：patients.csv 的 CITY 取患者数前 3 的城市（医联体三家机构代理）；
城市不足 3 个时按患者 ID 稳定哈希均分三组（可复现）。
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import numpy as np
import pandas as pd

from app.services.federated.data_generator import FEATURES, TARGET

logger = logging.getLogger(__name__)

SYNTHEA_SITE_PREFIX = "Synthea"

# 观测 → CDM 特征（LOINC）
# LOINC 绑定已提升为本体元数据（app/services/ontology/schema.py.OBSERVATION_LOINC），
# 此处引用同一事实源——跨院特征对齐按 LOINC 而非列名（P0-6）。
from app.services.ontology.schema import OBSERVATION_LOINC as _OBS_LOINC  # noqa: E402

_INPATIENT_KEYWORD = "admission"  # Synthea 住院描述：Hospital/Emergency room admission
_FOLLOWUP_WINDOW_DAYS = 14
_READMIT_WINDOW_DAYS = 30


def _read_csv(directory: Path, name: str) -> pd.DataFrame:
    path = directory / name
    if not path.exists():
        raise FileNotFoundError(f"Synthea 导出缺少 {name}（{path}）")
    return pd.read_csv(path, dtype=str)


def _id_column(df: pd.DataFrame) -> str:
    """Synthea 导出主键列名兼容：Id（真实导出）/ ID（简化样本）。"""
    for col in ("Id", "ID", "id"):
        if col in df.columns:
            return col
    raise KeyError(f"找不到患者/就诊主键列（期望 Id/ID）：{list(df.columns)}")


def _is_inpatient(encounters: pd.DataFrame) -> pd.Series:
    """住院判定：优先 ENCOUNTERCLASS == inpatient（真实导出口径）；
    无该列时退回 DESCRIPTION 含 admission 的关键词口径。"""
    if "ENCOUNTERCLASS" in encounters.columns:
        return encounters["ENCOUNTERCLASS"].fillna("") == "inpatient"
    desc = encounters["DESCRIPTION"].fillna("").str.lower()
    return desc.str.contains(_INPATIENT_KEYWORD, regex=False)


def site_partition(patients: pd.DataFrame) -> pd.Series:
    """患者 ID → 站点（医联体三家机构代理）。

    城市患者数前 3 的城市各自成站；其余城市患者按 ID 稳定哈希均分到三站
    （避免全部涌入最大城市导致站点失衡）。城市不足 3 个时全部按哈希三均分。
    返回以患者 ID 为索引。
    """
    id_col = _id_column(patients)
    if "CITY" in patients.columns and patients["CITY"].nunique() >= 3:
        top = patients["CITY"].value_counts().head(3).index.tolist()

        # 城市在 top3 → 原城市；否则按患者 ID 哈希落入三站之一（均衡且可复现）
        def _assign_row(row) -> str:
            if row["CITY"] in top:
                return row["CITY"]
            bucket = int(hashlib.sha256(str(row[id_col]).encode()).hexdigest(), 16) % 3
            return top[bucket]
        mapped = patients.apply(_assign_row, axis=1)
    else:
        def _bucket(pid: str) -> str:
            return f"分组{int(hashlib.sha256(pid.encode()).hexdigest(), 16) % 3 + 1}"
        mapped = patients[id_col].map(_bucket)
    return pd.Series(mapped.values, index=patients[id_col].values)


def _per_patient_obs(observations: pd.DataFrame) -> dict[str, dict[str, pd.DataFrame]]:
    """{feature: {patient_id: 按 DATE 排序的 VALUE 序列}}（单位换算在此落地）。"""
    obs = observations.copy()
    obs["VALUE_NUM"] = pd.to_numeric(obs["VALUE"], errors="coerce")
    obs = obs.dropna(subset=["VALUE_NUM"])
    result: dict[str, dict[str, pd.DataFrame]] = {}
    for feat, loinc in _OBS_LOINC.items():
        sub = obs[obs["CODE"] == loinc].copy()
        if feat == "hemoglobin" and "UNITS" in sub.columns:
            g_l = sub["UNITS"].fillna("").str.contains("g/L", regex=False)
            sub.loc[g_l, "VALUE_NUM"] = sub.loc[g_l, "VALUE_NUM"] / 10.0
        sub = sub.set_index("DATE").sort_index()
        result[feat] = {pid: frame for pid, frame in
                        sub.groupby("PATIENT")["VALUE_NUM"]}
    return result


def _latest_before(series: pd.Series, ts) -> float:
    """series（按时间升序）中 ≤ ts 的最新值；无则 NaN。"""
    sub = series[series.index <= ts]
    return float(sub.iloc[-1]) if len(sub) else np.nan


def load_synthea_cohort(directory: str | Path) -> pd.DataFrame:
    """Synthea CSV → encounter 级 CDM 行（含 patient_id/encounter_id/site，未填补缺失）。"""
    directory = Path(directory)
    patients = _read_csv(directory, "patients.csv")
    encounters = _read_csv(directory, "encounters.csv")
    observations = _read_csv(directory, "observations.csv")
    conditions = _read_csv(directory, "conditions.csv")
    medications = _read_csv(directory, "medications.csv")

    for df, col in ((encounters, "START"), (encounters, "STOP"),
                    (observations, "DATE"), (conditions, "START"),
                    (conditions, "STOP"), (medications, "START"),
                    (medications, "STOP")):
        if col in df.columns:
            # 真实导出带 Z 后缀（UTC），出生日期为纯日期 → 统一转 naive UTC 再运算
            df[col] = pd.to_datetime(df[col], errors="coerce",
                                     utc=True).dt.tz_localize(None)

    pat_id_col = _id_column(patients)
    enc_id_col = _id_column(encounters)

    inpat = encounters[_is_inpatient(encounters)].copy()
    inpat = inpat.dropna(subset=["START"]).sort_values(["PATIENT", "START"])
    if inpat.empty:
        return pd.DataFrame()

    patients = patients.rename(columns={pat_id_col: "ID"})
    sites = site_partition(patients)
    birth = pd.to_datetime(patients.set_index("ID")["BIRTHDATE"], errors="coerce")
    gender = patients.set_index("ID")["GENDER"]

    obs_by_patient = _per_patient_obs(observations)

    def _active_codes(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
        return {pid: frame for pid, frame in df.groupby("PATIENT")}

    cond_by_patient = _active_codes(conditions)
    med_by_patient = _active_codes(medications)
    outpatient = encounters[~_is_inpatient(encounters)]
    out_by_patient = _active_codes(outpatient)

    rows = []
    for pid, grp in inpat.groupby("PATIENT"):
        bday = birth.get(pid, pd.NaT)
        is_male = 1.0 if gender.get(pid) == "M" else 0.0
        site = sites.get(pid, "未知")
        patient_obs = {f: d.get(pid) for f, d in obs_by_patient.items()}
        cond = cond_by_patient.get(pid)
        meds = med_by_patient.get(pid)
        outs = out_by_patient.get(pid)

        for i, (_, enc) in enumerate(grp.iterrows()):
            start, stop = enc["START"], enc.get("STOP")
            if pd.isna(start):
                continue
            row = {
                "patient_id": pid,
                "encounter_id": enc[enc_id_col],
                "site": site,
                "age": (start - bday).days / 365.25 if pd.notna(bday) else np.nan,
                "sex_male": is_male,
                "prior_admissions": float(i),
            }
            for feat in _OBS_LOINC:
                series = patient_obs.get(feat)
                row[feat] = _latest_before(series, start) if series is not None else np.nan

            row["comorbidity_count"] = float(
                cond[(cond["START"] <= start) &
                     (cond["STOP"].isna() | (cond["STOP"] > start))]["CODE"].nunique()) \
                if cond is not None else 0.0
            row["polypharmacy"] = float(
                meds[(meds["START"] <= start) &
                     (meds["STOP"].isna() | (meds["STOP"] > start))]["CODE"].nunique()) \
                if meds is not None else 0.0

            followup = 0.0
            if pd.notna(stop) and outs is not None:
                soon = outs[(outs["START"] > stop) &
                            (outs["START"] <= stop + pd.Timedelta(days=_FOLLOWUP_WINDOW_DAYS))]
                followup = 1.0 if len(soon) else 0.0
            row["followup_planned"] = followup

            readmit = 0.0
            if pd.notna(stop):
                later = grp[(grp["START"] > stop) &
                            (grp["START"] <= stop + pd.Timedelta(days=_READMIT_WINDOW_DAYS))]
                readmit = 1.0 if len(later) else 0.0
            row[TARGET] = readmit
            rows.append(row)

    cohort = pd.DataFrame(rows)
    # Synthea 无 EF 观测 → 诚实缺失列（由站点中位数填补统一收口）
    cohort["ejection_fraction"] = np.nan
    return cohort


def build_synthea_datasets(directory: str | Path) -> dict[str, pd.DataFrame]:
    """Synthea → {站点: CDM 数据框}（站点中位数填补，列序与 mappers.CDM_COLUMNS 一致）。"""
    from app.services.federated.mappers import CDM_COLUMNS

    cohort = load_synthea_cohort(directory)
    if cohort.empty:
        raise ValueError("Synthea 导出未产出住院 cohort（检查 encounters.csv）")

    out: dict[str, pd.DataFrame] = {}
    for site, df in cohort.groupby("site"):
        df = df.copy()
        for col in FEATURES:
            if df[col].isna().all():
                df[col] = 0.0  # 全缺失特征以 0 填补（缺失率见 missing_report，如实报告）
            elif df[col].isna().any():
                df[col] = df[col].fillna(df[col].median())
        df["site"] = f"{SYNTHEA_SITE_PREFIX}-{site}"
        out[f"{SYNTHEA_SITE_PREFIX}-{site}"] = df[CDM_COLUMNS]
    return out


def missing_report(directory: str | Path) -> dict[str, float]:
    """各特征缺失率（诚实口径：EF 在 Synthea 标准导出中为 100% 缺失）。"""
    cohort = load_synthea_cohort(directory)
    if cohort.empty:
        return {}
    return {c: round(float(cohort[c].isna().mean()), 4) for c in FEATURES}
