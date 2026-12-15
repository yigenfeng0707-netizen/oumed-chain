"""湖层（Lake）查询模块（存储演进方案 P2）：Parquet + DuckDB 只读查询。

湖层与仓层的分工：
- 仓层（WAREHOUSE_TABLES）：业务库（SQLite/PG）里的结构化主题表，
  走 SQLAlchemy 只读执行（engine.py）；
- 湖层（LAKE_TABLES）：data/lake/*.parquet 分析副本（五源 CSV 等批数据
  的列式快照，只读不可变），走 DuckDB 直查——分析型聚合不占业务库，
  744MB 级 CSV 数据秒级返回。

安全模型与仓层完全一致：表白名单（validate_sql 统一校验）、只读 SELECT、
强制 LIMIT；DuckDB 连接只挂只读视图，无写路径。

零常驻依赖：duckdb 为可选依赖（requirements 可选段），未安装时湖层
查询返回明确降级提示，不影响仓层功能。
"""

from __future__ import annotations

import logging
import re
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_LAKE_DIR = Path(__file__).resolve().parents[4] / "data" / "lake"

# 湖层表注册表：name → Parquet 文件名（位于 data/lake/）+ 业务元数据。
# 与仓层 WAREHOUSE_TABLES 同构，validate_sql 白名单两表合并校验。
LAKE_TABLES: dict[str, dict[str, str]] = {
    "lake_hpcv_persons": {
        "file": "lake_hpcv_persons.parquet",
        "label": "HPCV 主数据（ persons 主档）",
        "lineage": "data/hpcv/raw/persons.csv → scripts/build_lake.py → Parquet",
    },
    "lake_hpcv_gongwei": {
        "file": "lake_hpcv_gongwei.parquet",
        "label": "HPCV 公卫检测源",
        "lineage": "data/hpcv/raw/src1_gongwei.csv → scripts/build_lake.py → Parquet",
    },
    "lake_hpcv_enurse": {
        "file": "lake_hpcv_enurse.parquet",
        "label": "HPCV e Nurs 检测源",
        "lineage": "data/hpcv/raw/src2_enurse.csv → scripts/build_lake.py → Parquet",
    },
    "lake_hpcv_device": {
        "file": "lake_hpcv_device.parquet",
        "label": "HPCV 设备检测源",
        "lineage": "data/hpcv/raw/src3_device.csv → scripts/build_lake.py → Parquet",
    },
    "lake_hpcv_field": {
        "file": "lake_hpcv_field.parquet",
        "label": "HPCV 现场筛查源",
        "lineage": "data/hpcv/raw/src4_field.csv → scripts/build_lake.py → Parquet",
    },
    "lake_hpcv_endoscopy": {
        "file": "lake_hpcv_endoscopy.parquet",
        "label": "HPCV 内镜源",
        "lineage": "data/hpcv/raw/src5_endoscopy.csv → scripts/build_lake.py → Parquet",
    },
    "lake_hpcv_treatment": {
        "file": "lake_hpcv_treatment.parquet",
        "label": "HPCV 治疗源",
        "lineage": "data/hpcv/raw/treatment.csv → scripts/build_lake.py → Parquet",
    },
    "lake_hpcv_followup": {
        "file": "lake_hpcv_followup.parquet",
        "label": "HPCV 随访源",
        "lineage": "data/hpcv/raw/followup.csv → scripts/build_lake.py → Parquet",
    },
}

_conn = None
_conn_lock = threading.Lock()


def _quote_path(p: Path) -> str:
    return str(p).replace("\\", "/")


def get_conn():
    """懒加载 DuckDB 内存连接，为每张湖层表建只读视图（线程安全）。

    duckdb 未安装时返回 None（调用方降级提示）；视图只读（Parquet 本身
    不可变 + 连接不暴露写接口）。
    """
    global _conn
    if _conn is not None:
        return _conn
    with _conn_lock:
        if _conn is not None:
            return _conn
        try:
            import duckdb
        except ImportError:
            logger.warning("duckdb 未安装，湖层查询降级（pip install duckdb）")
            return None
        conn = duckdb.connect(":memory:")
        for name, meta in LAKE_TABLES.items():
            path = _LAKE_DIR / meta["file"]
            if path.exists():
                conn.execute(
                    f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{_quote_path(path)}')"
                )
            else:
                logger.warning("湖层 Parquet 缺失（先跑 scripts/build_lake.py）：%s", path)
        _conn = conn
        return conn


def lake_tables_in_sql(sql: str) -> set[str]:
    """提取 SQL 中引用的湖层表名（供路由与混用校验）。"""
    upper = sql.upper()
    referenced = set()
    for name in LAKE_TABLES:
        if re.search(rf"\b{name.upper()}\b", upper):
            referenced.add(name)
    return referenced


def execute_lake_query(sql: str) -> dict[str, Any]:
    """在 DuckDB 上执行已校验的湖层只读 SQL（同步；调用方包 to_thread）。

    Returns:
        {columns, rows, row_count} — 与仓层 execute_query 同构。
    Raises:
        RuntimeError: duckdb 未安装或湖层文件缺失。
        sqlalchemy 风格的duckdb 异常向上抛（调用方统一 500 处理）。
    """
    conn = get_conn()
    if conn is None:
        raise RuntimeError("duckdb 未安装，湖层查询不可用（pip install duckdb）")
    result = conn.execute(sql)
    columns = [d[0] for d in result.description] if result.description else []
    rows = [[_json_safe(v) for v in row] for row in result.fetchall()]
    return {"columns": columns, "rows": rows, "row_count": len(rows), "engine": "duckdb"}


def _json_safe(value: Any) -> Any:
    """DuckDB 结果转 JSON 安全类型（与仓层 _json_safe 同口径）。"""
    import datetime

    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, float):
        if value != value:  # NaN
            return None
        return round(value, 6)
    return value


def lake_catalog() -> list[dict[str, Any]]:
    """湖层资产目录（catalog 用）：表名/标签/血缘/行数/文件大小。"""
    out = []
    conn = get_conn()
    for name, meta in LAKE_TABLES.items():
        path = _LAKE_DIR / meta["file"]
        entry = {
            "name": name,
            "label": meta["label"],
            "lineage": meta["lineage"],
            "layer": "湖层（Parquet + DuckDB）",
            "rows": None,
            "size_bytes": path.stat().st_size if path.exists() else 0,
        }
        if conn is not None and path.exists():
            try:
                entry["rows"] = conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            except Exception:
                pass
        out.append(entry)
    return out
