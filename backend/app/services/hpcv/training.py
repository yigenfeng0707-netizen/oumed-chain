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

import hashlib
import json

import pandas as pd
from sqlalchemy import select

from app.models import HpcvCohortRecord, HpcvLabel, TrainingDatasetManifest
from app.services.ontology.schema import (
    CDM_OBJECTS,
    SCHEMA_VERSION,
    TASKS,
    canonical_json,
)

_ADS_OBJ = "hpcv_cohort"


class TrainingLeakageError(RuntimeError):
    """特征矩阵含任务时点白名单之外的列（标签泄漏风险）——构建中止。"""


class UnknownTaskError(ValueError):
    """任务名未注册。"""


# 任务注册表已上移 services/ontology/schema.py（TASKS 由上方 import 保留兼容导出）
__all__ = [
    "TASKS",
    "UnknownTaskError",
    "TrainingLeakageError",
    "available_tasks",
    "build_training_dataset",
    "build_training_dataset_from_db",
    "create_manifest",
    "feature_contract_hash",
    "load_ads_frame",
    "load_labels_frame",
    "manifest_to_dict",
]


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


def _feature_schema(columns: list[str]) -> list[dict]:
    """特征契约 schema（Spec §3.1 / §3.2）：固定字段名含 term。"""
    amap = _attr_map()
    return [{"name": c, "time_point": amap[c].time_point,
             "role": amap[c].role, "unit": amap[c].unit,
             "value_domain": amap[c].value_domain, "term": amap[c].term}
            for c in columns]


def _task_feature_columns(task: str) -> list[str]:
    """按任务定义从 CDM hpcv_cohort 属性直接推导特征列（与输入数据无关）。

    口径与 ``_select_feature_columns`` 一致：只取 role=feature，
    排除 exclude_features，且 time_point 必须在任务白名单内。
    """
    cfg = TASKS.get(task)
    if cfg is None:
        raise UnknownTaskError(f"未知任务 {task}，可用：{available_tasks()}")
    allowed = cfg["feature_time_points"]
    exclude = set(cfg["exclude_features"])
    return [a.name for a in CDM_OBJECTS[_ADS_OBJ].attributes
            if a.role == "feature" and a.name not in exclude
            and a.time_point in allowed]


def feature_contract_hash(task: str) -> str:
    """特征契约哈希（Spec §3.2）：对 {task, feature_schema} 规范化 JSON 后 sha256。"""
    schema = _feature_schema(_task_feature_columns(task))
    payload = {"task": task, "feature_schema": schema}
    digest = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def build_training_dataset(task: str, ads: pd.DataFrame,
                           labels: pd.DataFrame | None = None) -> dict:
    """构建训练数据集。

    ads：ADS 宽表（列名 = CDM hpcv_cohort 属性名，即 build_ads 输出）。
    labels：标注表（resident_id/label_type/label_value/status）；
            None 或无 certified 行 → 只返回特征矩阵与空标签（训练就绪度如实为 0）。
    返回值新增（WP1）：feature_schema（含 term）、feature_contract_hash、
    label_status_counts（按传入 labels 的 status 计数，None 时为 {}）。
    """
    cfg = TASKS.get(task)
    if cfg is None:
        raise UnknownTaskError(f"未知任务 {task}，可用：{available_tasks()}")
    ads = ads.copy()
    feature_cols, excluded_t2 = _select_feature_columns(task, list(ads.columns))
    X = ads[feature_cols].copy()

    y = pd.Series(dtype=object, name="label")
    n_certified = 0
    label_status_counts: dict[str, int] = {}
    if labels is not None:
        # 传入 labels（即使为空表）→ 仅保留有 certified 标签的行；
        # labels is None 保持既有语义（仅返回特征矩阵、空 y，不筛行）。
        if len(labels):
            if "status" in labels.columns:
                counts = labels["status"].value_counts()
                raw = {str(k): int(v) for k, v in counts.items()}
                # 固定四态口径：出现缺失状态补 0（与 Spec §4.3.2 示例一致）
                label_status_counts = {
                    "prelabel": raw.get("prelabel", 0),
                    "annotated": raw.get("annotated", 0),
                    "arbitrating": raw.get("arbitrating", 0),
                    "certified": raw.get("certified", 0),
                }
                # 其他未知状态原样补充，避免静默丢失计数
                for k, v in raw.items():
                    label_status_counts.setdefault(k, v)
            cert = labels[(labels["status"] == "certified")
                          & (labels["label_type"].isin(cfg["label_types"]))]
            n_certified = len(cert)
        else:
            cert = labels
        idx = ads["resident_id"] if "resident_id" in ads else ads.index
        if len(cert):
            cert = cert.drop_duplicates("resident_id", keep="last").set_index("resident_id")
            y = cert["label_value"].reindex(idx)
        else:
            y = pd.Series([None] * len(ads), index=idx, dtype=object)
        y.index = idx
        y.name = "label"
        # 无 certified 标签的行不进训练集（如实披露，不伪造）
        mask = y.notna()
        X = X[mask.values] if "resident_id" in ads else X[mask]
        y = y[mask]

    return {
        "task": task,
        "title": cfg["title"],
        "ontology_version": SCHEMA_VERSION,
        "feature_contract_hash": feature_contract_hash(task),
        "X": X,
        "y": y,
        "feature_schema": _feature_schema(feature_cols),
        "n_rows": len(X),
        "n_features": len(feature_cols),
        "n_certified_labels": n_certified,
        "label_status_counts": label_status_counts,
        "leakage_check": "passed",
        "excluded_t2_columns": excluded_t2,
    }


# ---------------------------------------------------------------------------
# DB 读取与训练清单（WP1 T1.3–T1.6，Spec §3.1 / §3.6.3）
# ---------------------------------------------------------------------------

async def load_ads_frame(db, task: str) -> tuple[pd.DataFrame, list[str]]:
    """从 ADS 宽表（HpcvCohortRecord）读全量列并按任务裁剪 T2 特征列。

    - 列名按 CDM hpcv_cohort 属性名对齐（``resident_id`` ← ``id``）；
    - 任务白名单不含 T2 时（T0/T1 预测类任务），裁掉全部 T2 特征列并
      在返回值第二项列出列名，避免整表进入 build_training_dataset 触发
      TrainingLeakageError；build_training_dataset 自身的严格抛错语义不变；
    - 返回 ``(df, excluded_t2_columns)``。
    """
    cfg = TASKS.get(task)
    if cfg is None:
        raise UnknownTaskError(f"未知任务 {task}，可用：{available_tasks()}")
    rows = (await db.execute(select(HpcvCohortRecord))).scalars().all()
    attrs = CDM_OBJECTS[_ADS_OBJ].attributes
    data: dict[str, list] = {}
    for a in attrs:
        if a.name == "resident_id":
            data["resident_id"] = [r.id for r in rows]
        elif hasattr(HpcvCohortRecord, a.name):
            data[a.name] = [getattr(r, a.name) for r in rows]
    df = pd.DataFrame(data)

    allowed = set(cfg["feature_time_points"])
    excluded: list[str] = []
    drop: list[str] = []
    if "T2" not in allowed:
        for a in attrs:
            if a.role == "feature" and a.time_point == "T2" and a.name in df.columns:
                drop.append(a.name)
                excluded.append(a.name)
    if drop:
        df = df.drop(columns=drop)
    return df, excluded


async def load_labels_frame(db) -> pd.DataFrame:
    """读取标注表（仅服务内部使用，不返回 API 行级明文）。"""
    rows = (await db.execute(
        select(HpcvLabel.resident_id, HpcvLabel.label_type,
               HpcvLabel.label_value, HpcvLabel.status))).all()
    if not rows:
        return pd.DataFrame({
            "resident_id": pd.Series(dtype="object"),
            "label_type": pd.Series(dtype="object"),
            "label_value": pd.Series(dtype="object"),
            "status": pd.Series(dtype="object"),
        })
    return pd.DataFrame(rows, columns=["resident_id", "label_type", "label_value", "status"])


async def build_training_dataset_from_db(db, task: str) -> dict:
    """组合 load_ads_frame + load_labels_frame；附带 n_ads_rows 与裁剪 T2 列。"""
    if task not in TASKS:
        raise UnknownTaskError(f"未知任务 {task}，可用：{available_tasks()}")
    ads, excluded_t2 = await load_ads_frame(db, task)
    labels = await load_labels_frame(db)
    ds = build_training_dataset(task, ads, labels)
    ds["excluded_t2_columns"] = excluded_t2
    ds["n_ads_rows"] = int(len(ads))
    return ds


async def create_manifest(db, task: str, dataset: dict, created_by: str,
                          dataset_version: str | None = None) -> TrainingDatasetManifest:
    """写入训练数据集构建清单（只存聚合统计与 feature_schema，不含行级数据/标签明文）。"""
    row = TrainingDatasetManifest(
        task=task,
        ontology_version=SCHEMA_VERSION,
        feature_contract_hash=str(dataset["feature_contract_hash"]),
        dataset_version=dataset_version,
        n_rows=int(dataset["n_rows"]),
        n_features=int(dataset["n_features"]),
        n_certified_labels=int(dataset["n_certified_labels"]),
        feature_schema=json.dumps(dataset["feature_schema"], ensure_ascii=False),
        created_by=created_by or "anonymous",
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


def manifest_to_dict(row: TrainingDatasetManifest) -> dict:
    """清单行 → 响应字典（聚合快照，无行级数据）。"""
    return {
        "id": row.id,
        "task": row.task,
        "ontology_version": row.ontology_version,
        "feature_contract_hash": row.feature_contract_hash,
        "dataset_version": row.dataset_version or "",
        "n_rows": row.n_rows,
        "n_features": row.n_features,
        "n_certified_labels": row.n_certified_labels,
        "feature_schema": json.loads(row.feature_schema or "[]"),
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
