"""节点侧字段映射契约（P0-2 真异构源映射 · Agent SDK）。

平台创建分布式联邦任务时可下发 mapping_spec：医院源 schema → CDM 特征的
列映射 + 单位/编码变换。Node Agent 在本地训练前应用映射，原始数据不出院。

设计约束：纯 Python 标准库（node_agent 仅依赖 numpy+cryptography）；
缺值快速失败（fail-fast），宁可拒训不可脏训。

spec 结构：
{
  "features": ["age", ...],                    # CDM 特征顺序（与 trainer.FEATURES 一致）
  "columns": {"age": "年龄", ...},             # CDM 特征名 → 源列名
  "transforms": {                               # 可选；缺省 = 直取数值
    "sex_male": {"op": "map", "mapping": {"M": 1, "F": 0}},
    "hemoglobin": {"op": "scale", "factor": 0.1},
    "hba1c": {"op": "affine", "m": 0.09148, "b": 2.152},
  },
  "target": "再入院_30d",                       # 源目标列名（0/1）
}
"""

from __future__ import annotations

SUPPORTED_OPS = {"map", "scale", "affine"}


def validate_spec(spec: dict) -> list[str]:
    """spec 静态校验：特征齐全、变换合法。返回错误列表（空 = 合法）。"""
    errors: list[str] = []
    features = spec.get("features") or []
    columns = spec.get("columns") or {}
    for f in features:
        if f not in columns:
            errors.append(f"特征 {f} 未在 columns 中映射")
    for name, t in (spec.get("transforms") or {}).items():
        if name not in features:
            errors.append(f"变换目标 {name} 不在 features 中")
        op = t.get("op")
        if op not in SUPPORTED_OPS:
            errors.append(f"变换 {name} 使用不支持的 op: {op}")
        elif op == "map" and not t.get("mapping"):
            errors.append(f"变换 {name} 的 map 缺 mapping 表")
        elif op == "scale" and "factor" not in t:
            errors.append(f"变换 {name} 的 scale 缺 factor")
        elif op == "affine" and ("m" not in t or "b" not in t):
            errors.append(f"变换 {name} 的 affine 缺 m/b")
    if not spec.get("target"):
        errors.append("缺目标列 target")
    return errors


def _to_float(value, feature: str, row_idx: int) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as e:
        raise ValueError(f"第 {row_idx} 行特征 {feature} 值 {value!r} 无法数值化") from e


def apply_mapping(rows: list[dict], spec: dict) -> tuple[list[list[float]], list[float]]:
    """源 schema 行 → (CDM 特征矩阵, 标签向量)。缺值快速失败。"""
    errors = validate_spec(spec)
    if errors:
        raise ValueError(f"mapping_spec 非法：{errors}")
    features = spec["features"]
    columns = spec["columns"]
    transforms = spec.get("transforms") or {}
    target_col = spec["target"]

    X: list[list[float]] = []
    y: list[float] = []
    for i, row in enumerate(rows):
        vec: list[float] = []
        for f in features:
            src = columns[f]
            if src not in row or row[src] in ("", None):
                raise ValueError(f"第 {i} 行特征 {f}（源列 {src}）缺失")
            t = transforms.get(f)
            if t is None:
                vec.append(_to_float(row[src], f, i))
            elif t["op"] == "map":
                key = row[src]
                mapping = t["mapping"]
                # 键按字符串匹配（CSV 读入均为字符串；数值键双兼容）
                if key in mapping:
                    vec.append(float(mapping[key]))
                elif str(key) in mapping:
                    vec.append(float(mapping[str(key)]))
                else:
                    raise ValueError(f"第 {i} 行特征 {f} 值 {key!r} 不在映射表内")
            elif t["op"] == "scale":
                vec.append(_to_float(row[src], f, i) * t["factor"])
            else:  # affine
                vec.append(_to_float(row[src], f, i) * t["m"] + t["b"])
        X.append(vec)
        if target_col not in row or row[target_col] in ("", None):
            raise ValueError(f"第 {i} 行目标列 {target_col} 缺失")
        y.append(_to_float(row[target_col], target_col, i))
    return X, y
