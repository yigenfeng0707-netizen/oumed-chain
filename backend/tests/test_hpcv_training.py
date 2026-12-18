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


# ---------------------------------------------------------------------------
# WP1 T1.1–T1.7：训练契约元数据（状态计数 / 契约哈希 / DB 读取裁剪 T2）
# ---------------------------------------------------------------------------

def test_tasks_moved_to_schema_and_reexported():
    """T1.10：TASKS 上移 services/ontology/schema.py，training.py 保留兼容导出。"""
    from app.services.hpcv import training
    from app.services.ontology import schema

    assert training.TASKS is schema.TASKS
    assert set(schema.TASKS) == {"gastric_risk_t0t1", "gastric_outcome_t0t1", "endo_assist_t2"}
    assert training.available_tasks() == list(schema.TASKS)


def test_label_status_counts_by_status_and_none():
    """T1.1：label_status_counts 按传入 labels 的 status 计数，None 时为空字典。"""
    ds = build_training_dataset("gastric_risk_t0t1", _t0t1_frame(), _labels_frame())
    assert ds["label_status_counts"] == {"prelabel": 1, "annotated": 0,
                                         "arbitrating": 0, "certified": 3}
    ds_none = build_training_dataset("gastric_risk_t0t1", _t0t1_frame(), None)
    assert ds_none["label_status_counts"] == {}
    # n_certified_labels 旧口径不变（certified 行数，含同居民重复行）
    assert ds["n_certified_labels"] == 3
    assert ds_none["n_certified_labels"] == 0
    # 全部 prelabel：无可训练行，n_rows=0（不伪造）
    all_pre = _labels_frame().assign(status="prelabel")
    ds_pre = build_training_dataset("gastric_risk_t0t1", _t0t1_frame(), all_pre)
    assert ds_pre["label_status_counts"] == {"prelabel": 4, "annotated": 0,
                                             "arbitrating": 0, "certified": 0}
    assert ds_pre["n_rows"] == 0 and ds_pre["y"].empty


def test_feature_schema_fields_and_contract_hash(monkeypatch):
    """T1.2 / T1.18：feature_schema 含 term 字段；契约哈希稳定且对字段改动敏感。"""
    from dataclasses import replace

    from app.services.hpcv import training
    from app.services.ontology import schema

    ds = build_training_dataset("gastric_risk_t0t1", _t0t1_frame(), _labels_frame())
    assert set(ds["feature_schema"][0]) == {
        "name", "time_point", "role", "unit", "value_domain", "term"}
    assert ds["feature_contract_hash"] == training.feature_contract_hash("gastric_risk_t0t1")
    assert ds["feature_contract_hash"].startswith("sha256:")
    # 同一 schema 两次计算一致
    assert training.feature_contract_hash("gastric_risk_t0t1") == \
        training.feature_contract_hash("gastric_risk_t0t1")
    # 不同任务契约不同
    assert training.feature_contract_hash("gastric_risk_t0t1") != \
        training.feature_contract_hash("endo_assist_t2")
    # 改动 schema 字段（unit）→ 契约哈希变化；schema_fingerprint 同样变化
    before_fp = schema.schema_fingerprint()
    obj = schema.CDM_OBJECTS["hpcv_cohort"]
    attrs = tuple(
        replace(a, unit="公斤") if a.name == "symptom_score" else a for a in obj.attributes)
    monkeypatch.setitem(schema.CDM_OBJECTS, "hpcv_cohort", replace(obj, attributes=attrs))
    assert training.feature_contract_hash("gastric_risk_t0t1") != ds["feature_contract_hash"]
    assert schema.schema_fingerprint() != before_fp
    with pytest.raises(training.UnknownTaskError, match="未知任务"):
        training.feature_contract_hash("no_such_task")


def test_term_bindings_freeze_standard_codes():
    """S1：仅 observation.name 绑 LOINC:*；自由文本诊断/描述 term 为空（不伪造 ICD-10）。"""
    from app.services.ontology.schema import CDM_OBJECTS

    assert CDM_OBJECTS["observation"].attribute("name").term == "LOINC:*"
    assert CDM_OBJECTS["encounter"].attribute("diagnosis").term == ""
    assert CDM_OBJECTS["condition"].attribute("description").term == ""
    for key, obj in CDM_OBJECTS.items():
        for a in obj.attributes:
            assert "ICD-10" not in a.term, f"{key}.{a.name} 不得绑定未核定 ICD-10"


@pytest.mark.asyncio
async def test_load_ads_frame_trims_t2_and_dataset_builds():
    """T1.3 / T1.5：load_ads_frame 按任务裁剪 T2 特征列；build_training_dataset_from_db 可构建。"""
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    from app.models import Base, HpcvCohortRecord
    from app.services.hpcv import training

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        db.add(HpcvCohortRecord(id="HPCV000001", age_group="50-54", gender="男",
                                symptom_score=35, test_count=1))
        db.add(HpcvCohortRecord(id="HPCV000002", age_group="55-59", gender="女",
                                symptom_score=70, test_count=2))
        await db.commit()

        df, excluded = await training.load_ads_frame(db, "gastric_risk_t0t1")
        assert list(df["resident_id"]) == ["HPCV000001", "HPCV000002"]
        assert set(excluded) == {"treatment_history", "endoscopy_flag", "pathology_flag"}
        for col in excluded:
            assert col not in df.columns
        # role=label 的 T2 列（如 cancer_flag）保留但不进特征；
        # 传入 labels=None 保持既有语义（只返回特征矩阵、y 为空）；空标签表才筛为 0 行
        ds = training.build_training_dataset("gastric_risk_t0t1", df, None)
        assert ds["n_rows"] == 2 and ds["y"].empty
        empty_labels = pd.DataFrame(columns=["resident_id", "label_type",
                                             "label_value", "status"])
        ds_empty = training.build_training_dataset("gastric_risk_t0t1", df, empty_labels)
        assert ds_empty["n_rows"] == 0 and ds_empty["y"].empty
        all_pre = pd.DataFrame({
            "resident_id": ["HPCV000001", "HPCV000002"],
            "label_type": ["感染状态", "感染状态"],
            "label_value": ["S2", "S2"],
            "status": ["prelabel", "prelabel"],
        })
        ds_pre = training.build_training_dataset("gastric_risk_t0t1", df, all_pre)
        assert ds_pre["n_rows"] == 0 and ds_pre["label_status_counts"] == {
            "prelabel": 2, "annotated": 0, "arbitrating": 0, "certified": 0}
        assert "cancer_flag" not in ds["X"].columns
        # T2 辅助判读任务不裁剪 T2 特征列
        df_t2, excluded_t2 = await training.load_ads_frame(db, "endo_assist_t2")
        assert excluded_t2 == []
        assert {"treatment_history", "endoscopy_flag", "pathology_flag"} <= set(df_t2.columns)

        full = await training.build_training_dataset_from_db(db, "gastric_risk_t0t1")
        assert full["n_ads_rows"] == 2 and full["n_rows"] == 0
        assert set(full["excluded_t2_columns"]) == {"treatment_history", "endoscopy_flag",
                                                    "pathology_flag"}
        assert full["leakage_check"] == "passed"
        # 未裁剪的混排宽表仍严格抛 TrainingLeakageError（原语义不变）
        df_full = df.copy()
        df_full["treatment_history"] = "否"
        with pytest.raises(training.TrainingLeakageError, match="treatment_history"):
            training.build_training_dataset("gastric_risk_t0t1", df_full, None)
        with pytest.raises(training.UnknownTaskError, match="未知任务"):
            await training.load_ads_frame(db, "no_such_task")
    await engine.dispose()
