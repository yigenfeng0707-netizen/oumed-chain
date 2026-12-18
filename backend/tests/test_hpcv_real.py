# -*- coding: utf-8 -*-
"""真实数据适配层（real_sources）测试——全部使用合成 S0-S6 形状夹具。

数据边界：医院真实样例按「数据不出域」红线不进仓库、不进测试；
本文件只造同构小样本验证 join / 编码 / 预标分支 / 门禁 profile。
"""
from __future__ import annotations

import pandas as pd
import pytest

from app.services.hpcv import real_sources
from app.services.hpcv.dataset_qa import run_gates


# ── 合成 S0-S6 夹具（同构于《数据字典_S0-S6》，3 人 3 检） ──

def _s0() -> pd.DataFrame:
    return pd.DataFrame({
        "cohort_id": ["C1", "C1", "C1"],
        "person_id": ["P1", "P2", "P3"],
        "id_hash": ["h1", "h2", "h3"],
        "name_anon": ["n1", "n2", "n3"],
        "gender": [1, 2, 1],
        "birth_date": ["1980-01-01"] * 3,
        "age": [50, 65, 30],
        "district_code": ["D1", "D1", "D2"],
        "street_code": ["S1"] * 3,
        "phone_masked": ["138****0001"] * 3,
        "risk_tags": ["", "", ""],
        "source_channel": [3, 4, 1],
        "consent_status": [1, 1, 1],
        "include_flag": [1, 1, 1],
        "exclude_reason": ["", "", ""],
    })


def _s1() -> pd.DataFrame:
    return pd.DataFrame({
        "screen_id": ["SC1", "SC2", "SC3"],
        "person_id": ["P1", "P2", "P3"],
        "screen_date": ["2026-01-01"] * 3,
        "community_id": ["CM1", "CM1", "CM2"],
        "sym_abd_pain": [0, 1, 0], "sym_alarm": [0, 0, 1],
        "hx_ulcer": [0, 0, 0], "hx_gastric_cancer": [0, 0, 0],
        "hx_atrophy": [0, 0, 0], "hx_family_gc": [0, 0, 0],
        "hx_eradication": [0, 1, 0],
        "med_ppi_days": [0, 0, 0], "med_abx_4w": [0, 0, 0], "med_bismuth_4w": [0, 0, 0],
        "risk_score": [2, 6, 9], "risk_level": [1, 2, 2], "suspected_flag": [0, 0, 1],
        "consent_flags": ["1111", "1011", "110"],  # 第三人 3 位 → zfill 补齐
        "sero_flag": [1, 1, 1], "sero_method": [4, 3, 4], "sero_result": [1, 2, 3],
        "sero_titer": [30.0, 2.0, 15.0], "q_version": ["Q1.0"] * 3, "operator_id": ["op"] * 3,
    })


def _s2() -> pd.DataFrame:
    return pd.DataFrame({
        "test_id": ["T1", "T2", "T3"],
        "screen_id": ["SC1", "SC2", "SC3"],
        "method": [4, 3, 4], "device_id": ["DEV1"] * 3,
        "reagent_lot": ["L1"] * 3, "reagent_expiry": ["2027-12-31"] * 3,
        "test_date": ["2026-01-02"] * 3,
        "fasting_hours": [8, 8, 8], "stop_ppi_days": [0, 0, 0], "stop_abx_days": [0, 0, 0],
        "dob_value": [30.0, 2.0, 15.0], "dpm_value": [0.0, 0.0, 0.0],
        "cutoff": [10, 10, 10], "result": [1, 2, 3], "grade": [0, 0, 0],
        "qc_flag": [0, 0, 0], "retest_flag": [0, 0, 1], "operator_id": ["op"] * 3,
    })


def _s3() -> pd.DataFrame:
    return pd.DataFrame({
        "referral_id": ["R1", "R2"], "test_id": ["T1", "T3"],
        "person_id": ["P1", "P3"], "push_level": [1, 2],
        "push_reason": ["阳性", "灰区"], "notify_time": ["2026-01-03"] * 2,
        "notify_channel": [1, 3], "appointment_id": ["A1", "A2"],
        "appoint_time": ["2026-01-05"] * 2, "dept_code": ["D"] * 2,
        "arrival_status": [3, 2], "arrival_time": ["2026-01-05", ""],
        "timeout_hours": [0, 24], "responsive": ["", ""],
    }).drop(columns=["responsive"])


def _s4() -> pd.DataFrame:
    return pd.DataFrame({
        "visit_id": ["V1", "V2", "V3", "V4"],
        "referral_id": ["R1", "R2", "", ""],
        "person_id": ["P1", "P3", "P2", "P1"],
        "visit_type": [1, 1, 2, 2], "visit_date": ["2026-01-05"] * 4,
        "diagnosis_code": ["K29.5", "C16.9", "", "K25.9"],
        "endoscopy_flag": [1, 1, 0, 0],
        "endoscopy_finding": ["", "", "", ""], "pathology_code": ["", "", "", ""],
        "treatment_plan": [1, 4, 4, 2], "drug_json": ["", "", "", ""],
        "start_date": ["2026-01-06", "", "", "2026-01-07"],
        "duration_days": [14.0, None, None, 14.0],
        "eradication_status": [0, 0, 0, 0],
        "data_source": [1, 1, 1, 1], "return_time": ["", "", "", ""],
    })


def _s5() -> pd.DataFrame:
    return pd.DataFrame({
        "family_id": ["F1", "F2", "F3"], "index_person_id": ["P1", "P2", "P3"],
        "member_person_id": ["P1", "P2", "P3"],
        "relation": [0, 0, 0], "cohabit": [1, 1, 1],
        "screen_status": [2, 2, 2], "member_result": [1.0, 2.0, 3.0],
        "followup_id": ["FU1", "FU2", "FU3"], "followup_type": [1, 1, 1],
        "followup_date": ["2026-02-01"] * 3, "stop_date": [""] * 3,
        "earliest_retest": [""] * 3, "retest_date": ["2026-02-01", "", "2026-02-02"],
        "retest_result": [0.0, None, 1.0],  # P1 复查阴性=根除；P3 复查阳性
        "outcome": [1, 1, 2], "risk_factor": ["", "", ""],
        "next_followup_date": ["", "", ""], "family_cancer_flag": [0, 0, 0],
        "followup_channel": [1, 1, 1],
    })


def _raw() -> dict[str, pd.DataFrame]:
    return {t: f() for t, f in (
        ("S0_COHORT", _s0), ("S1_SCREEN", _s1), ("S2_TEST", _s2),
        ("S3_REFERRAL", _s3), ("S4_VISIT", _s4), ("S5_FOLLOWUP", _s5),
        ("S6_SOURCE_LIS", lambda: pd.DataFrame({"x": [1]})))}


# ── load_real_sources：缺表拦截（G0） ──

def test_load_real_sources_missing_table(tmp_path):
    raw = _raw()
    for t, df in raw.items():
        if t != "S4_VISIT":  # 故意漏一张表
            df.to_csv(tmp_path / f"{t}.csv", index=False, encoding="utf-8-sig")
    with pytest.raises(FileNotFoundError, match="S4_VISIT"):
        real_sources.load_real_sources(str(tmp_path))


def test_load_real_sources_ok(tmp_path):
    for t, df in _raw().items():
        df.to_csv(tmp_path / f"{t}.csv", index=False, encoding="utf-8-sig")
    raw = real_sources.load_real_sources(str(tmp_path))
    assert set(raw) == set(real_sources.REQUIRED_TABLES)
    assert len(raw["S0_COHORT"]) == 3


# ── map_real：join 与编码 ──

def test_map_real_shapes_and_joins():
    norm = real_sources.map_real(_raw())
    assert len(norm["persons"]) == 3
    assert len(norm["visits"]) == 3          # S2×S1 按 screen_id 一人一检
    assert len(norm["endoscopy"]) == 2       # S4.endoscopy_flag=1
    assert len(norm["treatment"]) == 2       # treatment_plan != 4（P1、P1 第二次）
    assert len(norm["followup"]) == 2        # S3 推流
    assert norm["source_lis"] is not None


def test_map_real_visits_encoding():
    v = real_sources.map_real(_raw())["visits"].set_index("visit_id")
    # result 1/2/3 → P/N/G；method 4/3 → 血清抗体/粪便抗原
    assert v.loc["T1", "test_judge"] == "P" and v.loc["T1", "test_method"] == "血清抗体"
    assert v.loc["T2", "test_judge"] == "N" and v.loc["T2", "test_method"] == "粪便抗原"
    assert v.loc["T3", "test_judge"] == "G"
    # consent_flags zfill(4) 拆四项授权："110" → 0110
    row = v.loc["T3"]
    assert (bool(row["auth_informed"]), bool(row["auth_personal"]),
            bool(row["auth_datause"]), bool(row["auth_followup"])) == (False, True, True, False)
    # 批次从 S0 取
    assert v.loc["T1", "batch_id"] == "C1"


def test_map_real_endoscopy_and_treatment():
    norm = real_sources.map_real(_raw())
    endo = norm["endoscopy"].set_index("endoscopy_id")
    assert bool(endo.loc["V2", "cancer_flag"]) is True      # C16.9
    assert bool(endo.loc["V1", "cancer_flag"]) is False     # K29.5
    treat = norm["treatment"]
    assert set(treat["regimen"]) == {"铋剂四联一线", "青霉素过敏方案"}
    # 根除 = 复查阴性（S5.retest_result=0.0 → N → 根除）
    p1 = treat[treat["person_key"] == "P1"]
    assert bool(p1["eradicated"].iloc[0]) is True
    assert p1["retest_result"].iloc[0] == "N"


def test_map_real_followup_status():
    fu = real_sources.map_real(_raw())["followup"].set_index("follow_id")
    assert fu.loc["R1", "visit_status"] == "V1"   # arrival 3 → 到诊
    assert fu.loc["R2", "visit_status"] == "V2"   # arrival 2 → 待随访


# ── prelabel_states_real：R-S6 分支 ──

def test_prelabel_states_real_branches():
    norm = real_sources.map_real(_raw())
    proc_visits = norm["visits"].copy()
    proc_visits["resident_id"] = proc_visits["person_key"]
    treat = norm["treatment"].copy()
    treat["resident_id"] = treat["person_key"]
    states = real_sources.prelabel_states_real(proc_visits, treat)
    assert states["P1"] == ("A类人工", "B6")   # 阳性（血清）→ R-S6 人工
    assert states["P2"] == ("S3", "B3")        # 阴性 + 根除史
    assert states["P3"] == ("S4", "B5")        # 不确定 → 灰区复检


# ── run_real_pipeline：端到端 + 门禁 profile ──

def test_run_real_pipeline_end_to_end():
    norm = real_sources.map_real(_raw())
    proc = real_sources.run_real_pipeline(norm)
    assert len(proc["dim"]) == 3
    assert len(proc["ads"]) == 3
    labels = proc["labels"]
    # 真实路径不做模拟双标：全部 RULE 单标
    state_labels = labels[labels["label_type"] == "感染状态"]
    assert (state_labels["annotator_1"] == "RULE").all()
    assert (state_labels["annotator_2"] == "").all()
    # 状态分布：1 阳性→A类人工、1 阴性+根除史→S3、1 不确定→S4
    assert proc["states"]["P1"] == ("A类人工", "B6")
    # A 类 = 1 例阳性标注 + 1 例 C16.9 内镜标注
    assert int((labels["label_class"] == "A").sum()) == 2


def test_run_real_pipeline_gates_profile():
    norm = real_sources.map_real(_raw())
    proc = real_sources.run_real_pipeline(norm)
    a_class = proc["labels"][proc["labels"]["label_class"] == "A"]
    gate_data = {
        "sources_present": 7,
        "visits": proc["visits"], "labels": proc["labels"], "ads": proc["ads"],
        "dim": proc["dim"], "device": None, "merge_log": proc["merge_log"],
        "persons_count": proc["persons_count"], "ods_count": proc["ods_count"],
        "pending_count": 0,
    }
    gates, _ = run_gates(gate_data, expected_sources=7)
    by_item = {g["item"]: g for g in gates}
    assert by_item["源批次到齐"]["passed"] is True
    assert by_item["源批次到齐"]["value"] == "7/7"
    assert by_item["合并后主索引唯一率"]["passed"] is True   # 医院主索引沿用
    # 灰区无复检 → 闭环率 0% → 诚实失败
    assert by_item["灰区复检闭环率"]["passed"] is False
    # G5 空集≠满分：零双标数据 → 「未认证」三连 FAIL（B3 断点修复）
    assert by_item["双人标注一致率（分类型取最小）"]["passed"] is False
    assert by_item["双人标注一致率（分类型取最小）"]["value"] == "未认证：无双标样本"
    assert by_item["Cohen's Kappa（感染状态/内镜分层）"]["passed"] is False
    assert by_item["分歧仲裁闭环率"]["passed"] is False
    # 真实路径标注：未认证（prelabel 待人工标注 / 进入复核队列 arbitrating），绝不模拟 certified
    statuses = set(proc["labels"]["status"])
    assert statuses <= {"prelabel", "arbitrating"}
    assert "certified" not in statuses
    # P1 感染状态 A类人工 + P3 感染状态 S4 + P3 内镜 C16.9 A类 → 3 条进人工队列
    assert int((proc["labels"]["status"] == "arbitrating").sum()) == 3
    assert a_class.shape[0] == 2
