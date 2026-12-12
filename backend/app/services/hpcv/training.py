"""训练集构建器（P0-3 · 本体驱动训练的核心执行件）。

从 ADS 宽表 + 标签表构建「可训练」的数据集——防泄漏不靠约定，靠本体元数据：
- 每个 ADS 列在 CDM（hpcv_cohort 对象）里有 time_point（T0/T1/T2）与 role；
- 任务定义声明允许的特时点（如 gastric_risk_t0t1 只允许 T0/T1）；
- 任何超出任务时点白名单的列进入特征矩阵即抛 TrainingLeakageError；
- role=label 的列永不进特征矩阵；
- 标签只取 cohort_label 中 status=certified 的行（prelabel/arbitrating 不可训练）。

用法：
    ds = build_training_dataset("gastric_risk_t0t1", ads_frame, labels_frame)
    ds["X"], ds["y"], ds["feature_schema"]
"""
from __future__ import annotations

import pandas as pd

from app.services.ontology.schema import CDM_OBJECTS, SCHEMA_VERSION

_ADS_OBJ = "hpcv_cohort"


class TrainingLeakageError(RuntimeError):
    """特征矩阵含任务时点白名单之外的列（标签泄漏风险）——构建中止。"""


class UnknownTaskError(ValueError):
    """任务名未注册。"""


# 任务注册表：任务名 → 特征时点白名单 + 标签类型 + 显式排除列
TASKS: dict[str, dict] = {
    "gastric_risk_t0t1": {
        "title": "胃癌风险分层（T0/T1 特征，防泄漏）",
        "feature_time_points": ("T0", "T1"),
        "label_types": ("感染状态",),
        # 特征-标签循环：感染状态标签由 test_judge/dob/dpm 派生（B7）
        "exclude_features": ("latest_judge", "latest_dob_value", "latest_dpm_value",
                             "test_judge"),
    },
    "gastric_outcome_t0t1": {
        "title": "胃癌结局预测（T0/T1；结局标签当前 n=0，已登记待回填）",
        "feature_time_points": ("T0", "T1"),
        "label_types": ("胃癌结局",),
        "exclude_features": ("latest_judge", "latest_dob_value", "latest_dpm_value"),
    },
    "endo_assist_t2": {
        "title": "内镜文本→E1-E5 辅助判读（T2 输入可用，仅限判读类任务）",
        "feature_time_points": ("T0", "T1", "T2"),
        "label_types": ("内镜分级",),
        "exclude_features": (),  # 标签列由 role=label 自动排除
    },
}


def available_tasks() -> list[str]:
    return list(TASKS)


def _attr_map() -> dict[str, object]:
    """ADS 列名 → CDM 属性（含 time_point/role/unit/value_domain）。"""
    return {a.name: a for a in CDM_OBJECTS[_ADS_OBJ].attributes}


def _select_feature_columns(task: str, columns: list[str]) -> tuple[list[str], list[str]]:
    """按任务白名单选特征列；越时点即抛 TrainingLeakageError（B1 断点的机器化）。"""
    cfg = TASKS.get(task)
    if cfg is None:
        raise UnknownTaskError(f"未知任务 {task}，可用：{available_tasks()}")
    allowed = cfg["feature_time_points"]
    exclude = set(cfg["exclude_features"])
    amap = _attr_map()
    features: list[str] = []
    excluded_t2: list[str] = []
    for col in columns:
        attr = amap.get(col)
        if attr is None:
            continue  # 非契约列（如 created_at）不进特征
        if attr.role != "feature":
            continue  # label/neither 不进特征
        if col in exclude:
            continue
        if attr.time_point not in allowed:
            # 时点越界 = 标签泄漏风险：宁可构建失败，不可静默进模
            raise TrainingLeakageError(
                f"列 {col}（time_point={attr.time_point}）超出任务 {task} "
                f"白名单 {allowed}——T2 结局列进入 T0/T1 特征矩阵即标签泄漏")
        if attr.time_point == "T2":
            excluded_t2.append(col)
        features.append(col)
    return features, excluded_t2


def build_training_dataset(task: str, ads: pd.DataFrame,
                           labels: pd.DataFrame | None = None) -> dict:
    """构建训练数据集。

    ads：ADS 宽表（列名 = CDM hpcv_cohort 属性名，即 build_ads 输出）。
    labels：标注表（resident_id/label_type/label_value/status）；
            None 或无 certified 行 → 只返回特征矩阵与空标签（训练就绪度如实为 0）。
    """
    cfg = TASKS.get(task)
    if cfg is None:
        raise UnknownTaskError(f"未知任务 {task}，可用：{available_tasks()}")
    ads = ads.copy()
    feature_cols, excluded_t2 = _select_feature_columns(task, list(ads.columns))
    X = ads[feature_cols].copy()

    y = pd.Series(dtype=object, name="label")
    n_certified = 0
    if labels is not None and len(labels):
        cert = labels[(labels["status"] == "certified")
                      & (labels["label_type"].isin(cfg["label_types"]))]
        n_certified = len(cert)
        cert = cert.drop_duplicates("resident_id", keep="last").set_index("resident_id")
        y = cert["label_value"].reindex(ads["resident_id"] if "resident_id" in ads else ads.index)
        y.index = ads["resident_id"] if "resident_id" in ads else ads.index
        y.name = "label"
        # 无 certified 标签的行不进训练集（如实披露，不伪造）
        mask = y.notna()
        X = X[mask.values] if "resident_id" in ads else X[mask]
        y = y[mask]

    amap = _attr_map()
    return {
        "task": task,
        "title": cfg["title"],
        "ontology_version": SCHEMA_VERSION,
        "X": X,
        "y": y,
        "feature_schema": [{"name": c, "time_point": amap[c].time_point,
                            "role": amap[c].role, "unit": amap[c].unit,
                            "value_domain": amap[c].value_domain}
                           for c in feature_cols],
        "n_rows": len(X),
        "n_features": len(feature_cols),
        "n_certified_labels": n_certified,
        "leakage_check": "passed",
        "excluded_t2_columns": excluded_t2,
    }
