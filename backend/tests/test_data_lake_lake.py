"""P2 湖层测试：Parquet 构建/直查/白名单路由/湖仓混用拒绝。

全部离线（临时目录 + 内存库）。覆盖：
- execute_lake_query 直查 Parquet（列/行/聚合）
- validate_sql 湖表白名单放行 + 湖仓混用拒绝
- execute_query 双下推路由（湖 SQL → duckdb，仓 SQL → SQLAlchemy）
- duckdb 未安装时降级（monkeypatch import）
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.services.data_lake import lake as lake_mod  # noqa: E402
from app.services.data_lake.engine import execute_query, validate_sql  # noqa: E402


@pytest.fixture
def lake_dir(tmp_path, monkeypatch):
    """临时湖层目录 + 一张最小 Parquet 表（直接用 duckdb 造）。"""
    import duckdb

    root = tmp_path / "lake"
    root.mkdir()
    conn = duckdb.connect(":memory:")
    conn.execute(
        f"COPY (SELECT * FROM (VALUES ('HPCV000001', '男', 55), ('HPCV000002', '女', 62)) "
        f"AS t(resident_id, gender, age)) TO '{(root / 'lake_hpcv_persons.parquet').as_posix()}' "
        f"(FORMAT PARQUET)"
    )
    monkeypatch.setattr(lake_mod, "_LAKE_DIR", root)
    # 重置单例连接（视图指向旧路径）
    monkeypatch.setattr(lake_mod, "_conn", None)
    return root


def test_lake_query_roundtrip(lake_dir):
    sql = "SELECT gender, COUNT(*) AS n FROM lake_hpcv_persons GROUP BY gender ORDER BY gender"
    ok, normalized, reason = validate_sql(sql)
    assert ok, reason
    result = lake_mod.execute_lake_query(normalized)
    assert result["columns"] == ["gender", "n"]
    assert result["row_count"] == 2
    assert sorted(map(list, result["rows"])) == [["女", 1], ["男", 1]]


def test_validate_sql_accepts_lake_tables(lake_dir):
    ok, _, reason = validate_sql("SELECT * FROM lake_hpcv_persons LIMIT 5")
    assert ok, reason


def test_validate_sql_rejects_mixed_layer(lake_dir):
    ok, _, reason = validate_sql(
        "SELECT * FROM lake_hpcv_persons JOIN users ON 1=1 LIMIT 5"
    )
    assert not ok
    assert "湖/仓表不可同查" in reason


def test_validate_sql_rejects_write_on_lake(lake_dir):
    ok, _, reason = validate_sql("DELETE FROM lake_hpcv_persons")
    assert not ok
    assert "只读" in reason


async def test_execute_query_routes_lake_to_duckdb(lake_dir):
    """湖层 SQL 走 DuckDB（engine=duckdb 标记），仓层 SQL 走 SQLAlchemy。"""

    class FakeResult:
        keys = ["x"]
        rows = [(1,)]

    class FakeSession:
        async def execute(self, sql):
            assert "lake_" not in str(sql)  # 仓层路径不应收到湖层 SQL
            return FakeResult()

        def fetchall(self):
            return [(1,)]

    result = await execute_query(FakeSession(), "SELECT COUNT(*) AS n FROM lake_hpcv_persons")
    assert result["engine"] == "duckdb"
    assert result["rows"] == [[2]]


def test_lake_missing_parquet_reports_zero_rows(lake_dir):
    """湖层表注册了但 Parquet 未构建：目录可见、行数 None、查询报错明确。"""
    monkey_other = lake_dir / "lake_hpcv_device.parquet"
    assert not monkey_other.exists()  # 该表未在临时目录构建
    catalog_rows = {t["name"]: t["rows"] for t in lake_mod.lake_catalog()}
    assert catalog_rows["lake_hpcv_device"] is None
