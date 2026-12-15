"""构建湖层 Parquet（存储演进方案 P2）：data/hpcv/raw/*.csv → data/lake/*.parquet。

用法：cd backend && python scripts/build_lake.py
列式快照只读不可变；源 CSV 更新后重跑本脚本重建（湖层不追增量）。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.data_lake.lake import LAKE_TABLES, _LAKE_DIR  # noqa: E402

# 湖层表名 → 源 CSV（data/hpcv/raw/ 相对路径）
SOURCES = {
    "lake_hpcv_persons": "persons.csv",
    "lake_hpcv_gongwei": "src1_gongwei.csv",
    "lake_hpcv_enurse": "src2_enurse.csv",
    "lake_hpcv_device": "src3_device.csv",
    "lake_hpcv_field": "src4_field.csv",
    "lake_hpcv_endoscopy": "src5_endoscopy.csv",
    "lake_hpcv_treatment": "treatment.csv",
    "lake_hpcv_followup": "followup.csv",
}

RAW_DIR = _LAKE_DIR.parent / "hpcv" / "raw"
assert RAW_DIR.is_dir(), f"五源 CSV 目录不存在：{RAW_DIR}"


def main() -> int:
    try:
        import duckdb
    except ImportError:
        print("duckdb 未安装：pip install duckdb")
        return 1
    _LAKE_DIR.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(":memory:")
    ok = 0
    for table, csv_name in SOURCES.items():
        src = RAW_DIR / csv_name
        if not src.exists():
            print(f"[跳过] 源不存在：{src}")
            continue
        dest = _LAKE_DIR / LAKE_TABLES[table]["file"]
        # UTF-8 BOM（Excel 导出习惯）用 read_csv 自动探测处理
        conn.execute(
            f"COPY (SELECT * FROM read_csv('{src.as_posix()}')) "
            f"TO '{dest.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)"
        )
        n = conn.execute(f"SELECT COUNT(*) FROM read_parquet('{dest.as_posix()}')").fetchone()[0]
        print(f"[完成] {table}: {src.name} → {dest.name}（{n} 行, {dest.stat().st_size // 1024} KB）")
        ok += 1
    print(f"湖层构建完成：{ok}/{len(SOURCES)} 张表")
    return 0 if ok == len(SOURCES) else 1


if __name__ == "__main__":
    sys.exit(main())
