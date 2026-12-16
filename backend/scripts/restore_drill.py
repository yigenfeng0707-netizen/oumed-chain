#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""备份恢复演练（迭代二·C3）：等保三级「备份可恢复」的自动化证据。

run_backup 保证「备出来的是好的」（integrity_check），
本脚本证明「恢复后应用能起来、数据一行不少」：

  1. 取 BACKUP_DIR 内最新快照（或 --backup 指定）；
  2. 拷贝到临时目录（绝不动源库与备份本体）；
  3. PRAGMA integrity_check；
  4. 以恢复库为 DATABASE_URL 跑 init_db（alembic 增量收编，模拟应用启动）；
  5. 关键表行数 vs 源库逐表对账；
  6. 全部一致 → PASS（exit 0），任何不一致 → FAIL（exit 1）。

用法：
    python scripts/restore_drill.py                  # 自动找最新备份
    python scripts/restore_drill.py --backup X.db    # 指定备份文件

建议每周跑一次（可接 CI/调度）；等保审计时出示本脚本的输出即「可恢复性」证据。
"""

import argparse
import asyncio
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# 对账表：存在才对账（新增核心表后在此登记）
AUDIT_TABLES = [
    "users",
    "medical_records",
    "insurance_records",
    "medication_records",
    "eeg_records",
    "imaging_records",
    "chain_anchors",
    "federation_jobs",
    "data_transactions",
    "governance_conflicts",
    "hpcv_gate_runs",
    "body_archive_files",
]

# 恢复库的 DATABASE_URL 必须在 import app.config 之前就位（settings 读 env）
def _db_file_path(url: str) -> Path | None:
    if not url.startswith("sqlite"):
        return None
    path = url.split("///")[-1]
    return Path(path)


def latest_backup(backup_dir: Path) -> Path | None:
    snaps = sorted(backup_dir.glob("yibao_*.db"), key=lambda p: p.stat().st_mtime)
    return snaps[-1] if snaps else None


def table_counts(db_path: Path, tables: list[str]) -> dict[str, int]:
    con = sqlite3.connect(str(db_path))
    try:
        existing = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        out = {}
        for t in tables:
            if t in existing:
                out[t] = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        return out
    finally:
        con.close()



def main() -> int:
    parser = argparse.ArgumentParser(description="备份恢复演练")
    parser.add_argument("--backup", type=str, default="", help="指定备份文件（默认取最新）")
    parser.add_argument("--source-db", type=str, default="", help="源库路径（默认取 DATABASE_URL）")
    parser.add_argument("--keep", action="store_true", help="保留恢复库临时目录（排障用）")
    args = parser.parse_args()

    from app.config import settings

    source_db = Path(args.source_db) if args.source_db else _db_file_path(settings.DATABASE_URL)
    if source_db is None or not source_db.exists():
        print(f"❌ 源库不存在或非 SQLite：{source_db}（非 SQLite 后端走平台快照，本演练不适用）")
        return 2

    if args.backup:
        backup = Path(args.backup)
    else:
        backup = latest_backup(Path(settings.BACKUP_DIR))
    if backup is None or not backup.exists():
        print(f"❌ 找不到备份文件（BACKUP_DIR={settings.BACKUP_DIR}）——先跑一次备份")
        return 2

    print(f"源库:   {source_db}")
    print(f"备份:   {backup}（{backup.stat().st_size / 1024:.1f} KB）")

    tmpdir = Path(tempfile.mkdtemp(prefix="restore_drill_"))
    restored = tmpdir / backup.name
    shutil.copy2(backup, restored)
    print(f"恢复到: {restored}\n")

    # 1. 完整性
    con = sqlite3.connect(str(restored))
    ok = con.execute("PRAGMA integrity_check").fetchone()[0]
    con.close()
    print(f"integrity_check: {ok}")
    if ok != "ok":
        print("❌ 恢复库完整性校验未通过")
        return 1

    # 2. 模拟应用启动：对恢复库跑 init_db（alembic 增量收编）。
    #    ⚠️ app.database 的 engine 在其 import 时绑定 settings.DATABASE_URL——
    #    必须先改 settings 再 import（否则 alembic 跑在源库上，恢复验证形同虚设）
    settings.DATABASE_URL = f"sqlite+aiosqlite:///{restored}"
    try:
        from app.database import init_db

        asyncio.run(init_db())
        print("init_db（alembic 收编）: ok")
    except Exception as exc:  # noqa: BLE001
        print(f"❌ 恢复库 init_db 失败（应用将无法启动）: {exc}")
        return 1

    # 3. 行数对账
    src_counts = table_counts(source_db, AUDIT_TABLES)
    rst_counts = table_counts(restored, AUDIT_TABLES)
    print(f"\n{'表':<24}{'源库':>8}{'恢复库':>8}  结果")
    all_ok = True
    for t in AUDIT_TABLES:
        if t not in src_counts and t not in rst_counts:
            continue
        s, r = src_counts.get(t, -1), rst_counts.get(t, -1)
        mark = "✅" if s == r else "❌"
        if s != r:
            all_ok = False
        print(f"{t:<24}{s:>8}{r:>8}  {mark}")

    print(f"\n{'🎉 恢复演练 PASS：备份可恢复、数据完整' if all_ok else '❌ 恢复演练 FAIL：行数不一致'}")
    if not args.keep:
        shutil.rmtree(tmpdir, ignore_errors=True)
    else:
        print(f"恢复库保留在: {tmpdir}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
