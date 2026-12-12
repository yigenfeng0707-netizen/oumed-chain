# -*- coding: utf-8 -*-
"""训练集构建器测试（P0-3）：防泄漏断言 + 标签状态机 + 任务白名单。"""
import pandas as pd
import pytest

from app.services.hpcv.training import (TrainingLeakageError,
                                        build_training_dataset,
                                        available_tasks)


def _ads_frame() -> pd.DataFrame:
    """完整 ADS 宽表（T0/T1/T2 混排，同真实 ads_hpcv_gv10 结构）。"""
    return pd.DataFrame({
        "resident_id": ["R1", "R2", "R3"],
        "age_group": ["50-54", "55-59", "60-64"],
        "gender": ["男", "女", "男"],
        "district_code": ["330302"] * 3,
        "community_code": ["C1", "C1", "C2"],
        "cohort_batch": ["B1"] * 3,
        "test_count": [1, 2, 1],
        "symptom_score": [35, 70, 0],
        "first_test_month": ["2026-01"] * 3,
        "latest_method": ["C13"] * 3,
        "latest_dob_value": ["12.0", "25.0", "1.0"],
        "latest_dpm_value": ["0", "0", "0"],
        "latest_judge": ["P", "P", "N"],
        "severity_grade": ["1", "2", "0"],
        "push_level": ["3", "1", ""],
        "retest_count": [0, 1, 0],
        "infection_state": ["S2", "S2", "S1"],
        "state_basis": ["B2", "B2", "B1"],
        "treatment_history": ["否", "是", "否"],
        "endoscopy_flag": ["是", "否", "否"],
        "endoscopy_class": ["E3", "", ""],
        "pathology_flag": ["是", "否", "否"],
        "cancer_flag": ["否", "否", "否"],
        "push_flag": ["是", "否", "否"],
        "respond_flag": ["是", "", ""],
        "visit_status": ["V1", "", ""],
        "auth_complete": ["是", "是", "是"],
        "valid_person": ["是", "是", "是"],
        "dataset_version": ["GV1.0"] * 3,
    })


def _t0t1_frame() -> pd.DataFrame:
    """T0/T1 子集（预测类任务的合法输入）。"""
    df = _ads_frame()
    t2 = [c for c in ("treatment_history", "endoscopy_flag", "endoscopy_class",
                      "pathology_flag", "cancer_flag", "respond_flag", "visit_status")]
    return df.drop(columns=t2)


def _labels_frame() -> pd.DataFrame:
    return pd.DataFrame({
        "resident_id": ["R1", "R2", "R3", "R1"],
        "label_type": ["感染状态"] * 4,
        "label_value": ["S2", "S2", "S1", "S2"],
        "status": ["certified", "prelabel", "certified", "certified"],
    })


def test_mixed_wide_table_raises_leakage_error():
    """B1 断点机器化（核心断言）：T0/T1 任务喂混排宽表 → 构建即抛泄漏错。"""
    with pytest.raises(TrainingLeakageError, match="treatment_history"):
        build_training_dataset("gastric_risk_t0t1", _ads_frame(), _labels_frame())


def test_t0t1_task_clean_frame_ok():
    """T0/T1 子集构建成功：无任何 T2 列、含真 T0 症状特征（B5 落地）。"""
    ds = build_training_dataset("gastric_risk_t0t1", _t0t1_frame(), _labels_frame())
    t2_cols = {f["name"] for f in ds["feature_schema"] if f["time_point"] == "T2"}
    assert not t2_cols
    assert "symptom_score" in ds["X"].columns
    assert ds["leakage_check"] == "passed"


def test_t2_column_raises_leakage_error():
    """喂 T2 的 feature 列给内部选择器 → TrainingLeakageError。"""
    from app.services.hpcv.training import _select_feature_columns
    with pytest.raises(TrainingLeakageError, match="treatment_history"):
        _select_feature_columns("gastric_risk_t0t1", ["treatment_history"])
    # role=label 的列被 role 过滤器静默排除（标签列永不进特征，无需报错）
    feats, _ = _select_feature_columns("gastric_risk_t0t1", ["cancer_flag"])
    assert feats == []


def test_label_role_columns_never_in_features():
    """role=label 的列（感染状态/内镜分级/癌变）永不进特征矩阵。"""
    ds = build_training_dataset("endo_assist_t2", _ads_frame(), _labels_frame())
    for col in ("infection_state", "endoscopy_class", "cancer_flag"):
        assert col not in ds["X"].columns
    # T2 辅助判读任务允许 T2 输入
    t2_features = [f["name"] for f in ds["feature_schema"] if f["time_point"] == "T2"]
    assert t2_features  # 内镜日期/萎缩分型/诊断文本等


def test_only_certified_labels_enter_training():
    """B3 落地：prelabel 标签不进训练集（R2 被排除），certified 才可训。"""
    ds = build_training_dataset("gastric_risk_t0t1", _t0t1_frame(), _labels_frame())
    assert list(ds["y"].index) == ["R1", "R3"]
    assert list(ds["y"].values) == ["S2", "S1"]
    assert ds["n_certified_labels"] == 3  # 表内 certified 行数（含重复 R1）


def test_no_labels_returns_features_only():
    """无标签时返回特征矩阵 + 空标签（训练就绪度如实为 0，不伪造）。"""
    ds = build_training_dataset("gastric_risk_t0t1", _t0t1_frame(), None)
    assert len(ds["X"]) == 3
    assert ds["y"].empty
    assert ds["n_certified_labels"] == 0


def test_unknown_task_raises():
    with pytest.raises(ValueError, match="未知任务"):
        build_training_dataset("no_such_task", _t0t1_frame())


def test_outcome_task_registered_with_zero_labels():
    """P0-5：胃癌结局任务已登记（当前无标签，如实返回空）。"""
    assert "gastric_outcome_t0t1" in available_tasks()
    ds = build_training_dataset("gastric_outcome_t0t1", _t0t1_frame(), _labels_frame())
    assert ds["y"].empty
    assert ds["task"] == "gastric_outcome_t0t1"
