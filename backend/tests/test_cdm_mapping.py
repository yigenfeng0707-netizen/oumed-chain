"""P0-2 真异构源映射测试（data_generator 源 schema + mappers + node_agent 映射 SDK）：

验收标准（对标 docs/FDP对标升级改造计划.md P0-2）：
- 负向测试：三家医院源 schema 互异，不经过映射层**无法**联合建模（NHS 第一课的证明）；
- 映射后 CDM 数据：列序唯一、无缺失、取值范围与单位换算正确、编码归一；
- 统计口径保持：阳性率/规模/确定性可复现不变；
- 联邦管线跑在映射后的 CDM 数据上；
- node_agent 侧映射 SDK 契约：spec 校验/映射应用/缺值快速失败。
"""

import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.federated.data_generator import (  # noqa: E402
    FEATURES,
    HOSPITALS,
    SOURCE_SCHEMAS,
    TARGET,
    build_datasets,
    generate_all,
    generate_all_raw,
)
from app.services.federated.engine import FedScaler, run_federated  # noqa: E402
from app.services.federated.mappers import (  # noqa: E402
    FS_TO_EF,
    GL_TO_GDL,
    HOSPITAL_MAPPERS,
    IFCC_TO_NGSP_B,
    IFCC_TO_NGSP_M,
    KPA_TO_MMHG,
    UMOL_TO_MGDL,
    CDM_COLUMNS,
    map_all,
)

SITES = list(HOSPITALS)


# ---------------------------------------------------------------------------
# 负向测试：无映射层就无法联合（本验收的核心证据）
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def raw():
    return generate_all_raw()


@pytest.fixture(scope="module")
def cdm():
    return generate_all()


def test_raw_schemas_are_mutually_incompatible(raw):
    """三家的源 schema 互不相同，且都缺 ≥8 个 CDM 统一特征（列名异构）。"""
    for site in SITES:
        cols = set(raw[site].columns)
        missing = [f for f in FEATURES if f not in cols]
        assert len(missing) >= 8, f"{site} 源 schema 应缺少 ≥8 个统一特征，实际缺 {len(missing)}"
    colsets = [tuple(sorted(raw[s].columns)) for s in SITES]
    assert len(set(colsets)) == 3, "三家源 schema 列集合应互不相同"


def test_raw_cannot_pool_directly(raw):
    """直接 concat 三家源数据 → 统一特征整列缺失或大半为 NaN；按统一特征取列直接 KeyError。"""
    pooled = pd.concat([raw[s] for s in SITES], ignore_index=True)
    absent = [f for f in FEATURES if f not in pooled.columns]
    mostly_nan = [f for f in FEATURES
                  if f in pooled.columns and pooled[f].isna().mean() > 0.3]
    unusable = absent + mostly_nan
    assert len(absent) >= 8, f"拼接后应至少 8 个统一特征整列不存在，实际 {len(absent)}"
    assert len(unusable) >= 10, "拼接后至少 10 个统一特征不可用（整列缺失或大半 NaN）"
    with pytest.raises(KeyError):
        raw["B_县人民医院"][FEATURES]


def test_raw_units_differ_across_sites(raw):
    """单位异构：同一生理量在三家以不同单位落表（血压 kPa/mmHg、肌酐 μmol/mg、Hb g/L/g/dL）。"""
    b, c = raw["B_县人民医院"], raw["C_社区卫生中心"]
    # B 收缩压 kPa（正常 ~13-30），C/A mmHg（80-230）
    assert b["收缩压_kPa"].dropna().between(10, 35).all()
    assert c["诊室收缩压_mmHg"].dropna().between(80, 230).all()
    # B 肌酐 μmol/L（数值量级 ≈ mg/dL × 88.4）
    assert b["血肌酐_umol"].dropna().min() > 8
    assert c["血肌酐_mg_dL"].dropna().max() < 10
    # A/B 血红蛋白 g/L（>50），C g/dL（<25）
    assert raw["A_三甲医院"]["Hb_g_L"].dropna().min() > 50
    assert c["血红蛋白_g_dL"].dropna().max() < 25


# ---------------------------------------------------------------------------
# 映射后 CDM：列序/缺失/范围/换算/编码
# ---------------------------------------------------------------------------

def test_mapped_cdm_exact_columns(cdm):
    for site, df in cdm.items():
        assert list(df.columns) == CDM_COLUMNS, f"{site} 映射输出列序必须是 CDM_COLUMNS"


def test_mapped_cdm_no_missing(cdm):
    for site, df in cdm.items():
        assert df[FEATURES].isna().sum().sum() == 0, f"{site} 映射后不得有缺失"


def test_mapped_cdm_ranges_and_encodings(cdm):
    """范围断言只需排除「未换算的源单位」（kPa 10-35 / IFCC 15-160 / μmol 26-708 /
    g/L 50-190）；乘性测量噪声允许小幅越出生成层 clip 边界。"""
    for site, df in cdm.items():
        assert df["systolic_bp"].between(60, 250).all(), f"{site} 血压应已归一为 mmHg"
        assert df["hba1c"].between(2, 20).all(), f"{site} 糖化应已归一为 NGSP %"
        assert df["creatinine"].between(0.2, 10).all(), f"{site} 肌酐应已归一为 mg/dL"
        assert df["ejection_fraction"].between(5, 95).all(), f"{site} EF 应已归一"
        assert df["hemoglobin"].between(4, 21).all(), f"{site} 血红蛋白应已归一为 g/dL"
        assert set(df["sex_male"].unique()) <= {0.0, 1.0}
        assert set(df["followup_planned"].unique()) <= {0.0, 1.0}
        assert set(df[TARGET].unique()) <= {0, 1}


def test_unit_conversions_correct(raw, cdm):
    """换算抽查：B kPa/IFCC/μmol、A g/L、C FS→EF 全部对得上。"""
    b_raw, b_cdm = raw["B_县人民医院"], cdm["B_县人民医院"]
    mask = b_raw["收缩压_kPa"].notna()
    np.testing.assert_allclose(
        (b_raw.loc[mask, "收缩压_kPa"] * KPA_TO_MMHG).to_numpy(),
        b_cdm.loc[mask, "systolic_bp"].to_numpy(), rtol=1e-6)
    mask = b_raw["糖化血红蛋白_mmol"].notna()
    np.testing.assert_allclose(
        (b_raw.loc[mask, "糖化血红蛋白_mmol"] * IFCC_TO_NGSP_M + IFCC_TO_NGSP_B).to_numpy(),
        b_cdm.loc[mask, "hba1c"].to_numpy(), rtol=1e-6)
    mask = b_raw["血肌酐_umol"].notna()
    np.testing.assert_allclose(
        (b_raw.loc[mask, "血肌酐_umol"] * UMOL_TO_MGDL).to_numpy(),
        b_cdm.loc[mask, "creatinine"].to_numpy(), rtol=1e-6)
    a_raw, a_cdm = raw["A_三甲医院"], cdm["A_三甲医院"]
    mask = a_raw["Hb_g_L"].notna()
    np.testing.assert_allclose(
        (a_raw.loc[mask, "Hb_g_L"] * GL_TO_GDL).to_numpy(),
        a_cdm.loc[mask, "hemoglobin"].to_numpy(), rtol=1e-6)
    c_raw, c_cdm = raw["C_社区卫生中心"], cdm["C_社区卫生中心"]
    mask = c_raw["室壁运动短缩率_FS_pct"].notna()
    np.testing.assert_allclose(
        (c_raw.loc[mask, "室壁运动短缩率_FS_pct"] * FS_TO_EF).to_numpy(),
        c_cdm.loc[mask, "ejection_fraction"].to_numpy(), rtol=1e-6)


def test_encodings_decoded(raw, cdm):
    """编码归一：M/F、男/女、1/2 → 0/1；Y/N、是/否、0/1 → 0/1。"""
    a_raw, a_cdm = raw["A_三甲医院"], cdm["A_三甲医院"]
    assert (a_cdm.loc[a_raw["sex"] == "M", "sex_male"] == 1).all()
    assert (a_cdm.loc[a_raw["followup_plan"] == "N", "followup_planned"] == 0).all()
    b_raw, b_cdm = raw["B_县人民医院"], cdm["B_县人民医院"]
    assert (b_cdm.loc[b_raw["性别"] == "女", "sex_male"] == 0).all()
    assert (b_cdm.loc[b_raw["计划随访"] == "是", "followup_planned"] == 1).all()
    c_raw, c_cdm = raw["C_社区卫生中心"], cdm["C_社区卫生中心"]
    assert (c_cdm.loc[c_raw["性别"] == 2, "sex_male"] == 0).all()


def test_statistics_preserved(cdm):
    """规模/阳性率/站点标记保持（与旧口径同分布）。"""
    for site, df in cdm.items():
        assert len(df) == HOSPITALS[site]["n"]
        assert (df["site"] == site).all()
        assert 0.10 < df[TARGET].mean() < 0.35, "阳性率应贴近真实流行病学"


def test_deterministic_regeneration():
    """同种子两次生成逐位一致（可复现性契约）。"""
    r1 = generate_all_raw()
    r2 = generate_all_raw()
    for site in SITES:
        pd.testing.assert_frame_equal(r1[site], r2[site])
    c1, c2 = generate_all(), generate_all()
    for site in SITES:
        pd.testing.assert_frame_equal(c1[site], c2[site])


def test_build_datasets_pairwise_consistent():
    """build_datasets 的 raw/cdm 同源：行数一致、目标列逐位一致。"""
    raw, cdm = build_datasets()
    target_col = {"A_三甲医院": "readmit_30d", "B_县人民医院": "再入院_30d",
                  "C_社区卫生中心": "半年内再入院"}
    for site in SITES:
        assert len(raw[site]) == len(cdm[site])
        np.testing.assert_array_equal(
            raw[site][target_col[site]].to_numpy().ravel(),
            cdm[site][TARGET].to_numpy().ravel())


# ---------------------------------------------------------------------------
# 联邦管线跑在映射后的 CDM 上
# ---------------------------------------------------------------------------

def test_federated_pipeline_on_mapped_cdm(cdm):
    """映射后的 CDM 数据可直接联邦建模（2 轮冒烟，AUC 显著高于随机）。"""
    rng = np.random.default_rng(42)
    moments, clients = [], []
    for site, df in cdm.items():
        tr = df.iloc[: int(len(df) * 0.75)]
        X = tr[FEATURES].to_numpy(float)
        moments.append((len(X), X.sum(0), (X**2).sum(0)))
    scaler = FedScaler().fit(moments)
    for site, df in cdm.items():
        cut = int(len(df) * 0.75)
        tr = df.iloc[:cut]
        clients.append({"X": scaler.transform(tr[FEATURES].to_numpy(float)),
                        "y": tr[TARGET].to_numpy(float), "n": len(tr), "site": site})
    test_df = pd.concat([cdm[s].iloc[int(len(cdm[s]) * 0.75):][:500] for s in SITES])
    X_test = scaler.transform(test_df[FEATURES].to_numpy(float))
    y_test = test_df[TARGET].to_numpy(float)
    _, auc, _ = run_federated(clients, X_test, y_test, rounds=2)
    assert auc > 0.55, f"映射后 CDM 联邦建模 AUC 异常：{auc}"


def test_overview_exposes_source_schemas():
    """数据全景暴露各院源 schema 方言（「先统一模型」的可视化证据）。"""
    from app.services.federated import get_overview

    overview = get_overview()
    for h in overview["hospitals"]:
        assert h["source_dialect"] == SOURCE_SCHEMAS[h["site"]]["dialect"]
        assert len(h["source_columns"]) == 15
        assert overview["cdm_note"]


# ---------------------------------------------------------------------------
# node_agent 映射 SDK 契约
# ---------------------------------------------------------------------------

def _agent_mapping_spec():
    """用 B 院方言表达完整 spec（与平台侧 _map_b 等价的纯 Python 契约）。"""
    return {
        "features": FEATURES,
        "columns": {
            "age": "年龄", "sex_male": "性别", "bmi": "体质指数",
            "systolic_bp": "收缩压_kPa", "hba1c": "糖化血红蛋白_mmol",
            "creatinine": "血肌酐_umol", "ejection_fraction": "超声EF_pct",
            "sodium": "血钠_mmol_L", "hemoglobin": "血红蛋白_g_L",
            "prior_admissions": "既往住院次数", "comorbidity_count": "合并症数",
            "polypharmacy": "合用药品数", "followup_planned": "计划随访",
        },
        "transforms": {
            "sex_male": {"op": "map", "mapping": {"男": 1, "女": 0}},
            "followup_planned": {"op": "map", "mapping": {"是": 1, "否": 0}},
            "systolic_bp": {"op": "scale", "factor": KPA_TO_MMHG},
            "hba1c": {"op": "affine", "m": IFCC_TO_NGSP_M, "b": IFCC_TO_NGSP_B},
            "creatinine": {"op": "scale", "factor": UMOL_TO_MGDL},
            "hemoglobin": {"op": "scale", "factor": GL_TO_GDL},
        },
        "target": "再入院_30d",
    }


def _agent_module():
    sys.path.insert(0, os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "node_agent"))
    from node_agent import mapping as agent_mapping

    return agent_mapping


def test_agent_mapping_spec_validates():
    am = _agent_module()
    assert am.validate_spec(_agent_mapping_spec()) == []
    bad = {"features": ["age"], "columns": {}, "transforms": {"x": {"op": "nope"}}}
    errors = am.validate_spec(bad)
    assert any("age" in e for e in errors) and any("nope" in e for e in errors)


def test_agent_mapping_applies_transforms():
    am = _agent_module()
    rows = [{"年龄": "70", "性别": "男", "体质指数": "25", "收缩压_kPa": "18.66",
             "糖化血红蛋白_mmol": "40", "血肌酐_umol": "88.4", "超声EF_pct": "48",
             "血钠_mmol_L": "139", "血红蛋白_g_L": "124", "既往住院次数": "1",
             "合并症数": "2", "合用药品数": "3", "计划随访": "是", "再入院_30d": "1"}]
    X, y = am.apply_mapping(rows, _agent_mapping_spec())
    assert len(X) == 1 and len(X[0]) == len(FEATURES)
    assert X[0][1] == 1.0  # 男 → sex_male=1
    assert X[0][3] == pytest.approx(18.66 * KPA_TO_MMHG, rel=1e-6)
    assert X[0][4] == pytest.approx(40 * IFCC_TO_NGSP_M + IFCC_TO_NGSP_B, rel=1e-6)
    assert X[0][5] == pytest.approx(88.4 * UMOL_TO_MGDL, rel=1e-6)
    assert X[0][8] == pytest.approx(124 * GL_TO_GDL, rel=1e-6)
    assert X[0][12] == 1.0  # 是 → followup=1
    assert y == [1.0]


def test_agent_mapping_fail_fast():
    am = _agent_module()
    spec = _agent_mapping_spec()
    row = {"年龄": "70", "性别": "男", "体质指数": "25", "收缩压_kPa": "18.66",
           "糖化血红蛋白_mmol": "40", "血肌酐_umol": "88.4", "超声EF_pct": "48",
           "血钠_mmol_L": "139", "血红蛋白_g_L": "124", "既往住院次数": "1",
           "合并症数": "2", "合用药品数": "3", "计划随访": "是", "再入院_30d": "0"}
    # 缺列快速失败
    with pytest.raises(ValueError, match="缺失"):
        am.apply_mapping([dict(row, **{"年龄": None})], spec)
    # 未登记类别快速失败
    with pytest.raises(ValueError, match="不在映射表"):
        am.apply_mapping([dict(row, **{"性别": "未知"})], spec)
    # 非法 spec 快速失败
    with pytest.raises(ValueError, match="非法"):
        am.apply_mapping([row], {"features": FEATURES, "columns": {}})


def test_agent_mapping_matches_platform_mapper():
    """同一行数据经平台 mapper 与 Agent SDK 映射结果一致（双端契约一致）。"""
    am = _agent_module()
    raw_b = generate_all_raw()["B_县人民医院"].head(200)
    # Agent SDK 缺值快速失败：取无缺失行对照（缺失行走平台侧中位数填补口径）
    need = ["年龄", "性别", "体质指数", "收缩压_kPa", "糖化血红蛋白_mmol",
            "血肌酐_umol", "超声EF_pct", "血钠_mmol_L", "血红蛋白_g_L",
            "既往住院次数", "合并症数", "合用药品数", "计划随访", "再入院_30d"]
    raw_b = raw_b.dropna(subset=need)
    rows = raw_b.to_dict("records")
    X, y = am.apply_mapping(rows, _agent_mapping_spec())
    mapped = HOSPITAL_MAPPERS["B_县人民医院"].to_cdm(raw_b)
    np.testing.assert_allclose(np.array(X), mapped[FEATURES].to_numpy(float), rtol=1e-6)
    np.testing.assert_allclose(y, mapped[TARGET].to_numpy(float))
