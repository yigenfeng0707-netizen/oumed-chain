"""等保三级·数据备份脚本（P0-1.2 / 存储演进方案 S4）：在线备份 + GFS 轮转。

用法（在 backend/ 目录下运行）：
    python scripts/backup_db.py                                  # 日备（默认保留 7 日 + 4 周周备）
    python scripts/backup_db.py --keep 14                        # 简单轮转：只保留最近 14 份
    python scripts/backup_db.py --db other.db --out /path/to/backups
    python scripts/backup_db.py --include-files                  # 连附件对象存储目录一起备份

备份方式：sqlite3 原生 Connection.backup()（在线备份 API）——备份期间源库可
正常读写，不锁业务。备份前先 WAL checkpoint（TRUNCATE），把 WAL 内容收回
主库文件再拷贝（S1 启用 WAL 后的配套动作）。备份文件为完整 .db 快照。

GFS 轮转（等保三级·备份保留策略）：
    - 最近 7 天：每日最新一份全保留；
    - 7 天外：每个 ISO 周保留最新一份，最多 4 周；
    - 其余清理。--keep N 可覆盖为简单「保留最近 N 份」。

附件备份（--include-files）：S2 后附件密文在 OBJECT_STORE_DIR（默认
./file_store）；本地后端时建议随库一起备份（生产 S3/ZOS 后端自带冗余，
无需本选项）。加密附件离线副本同样安全（密钥不出应用库）。

恢复演练（等保三级验收要求"备份可恢复"）：
    1. 停止后端服务（或确认无写入）；
    2. 用备份文件替换源库：copy /y backups/yibao_YYYYMMDD_HHMMSS.db yibao.db
       （Windows）或 cp backups/yibao_*.db yibao.db（Linux）；
    3. 重启服务，访问 /api/health/detailed 确认 database available；
    4. 抽查业务数据（如 GET /api/users/user_001/profile）确认完整。
    建议每季度演练一次并留存演练记录。

生产部署建议：crontab 每日备份（0 2 * * * cd /app/backend && python
scripts/backup_db.py），备份目录挂载独立存储卷/离线副本（等保三级要求异地备份）。
"""

import argparse
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def wal_checkpoint(db_path: Path) -> None:
    """备份前把 WAL 内容 checkpoint 回主库（S1 启用 WAL 后的配套动作）。"""
    src = sqlite3.connect(str(db_path))
    try:
        mode = src.execute("PRAGMA journal_mode").fetchone()[0]
        if mode.lower() == "wal":
            busy, log, ckpt = src.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            print(f"[checkpoint] WAL 收回主库（busy={busy} log={log} checkpointed={ckpt}）")
    finally:
        src.close()


def backup(db_path: Path, out_dir: Path, keep: int = 0, verify: bool = True,
           daily: int = 7, weekly: int = 4) -> Path:
    """执行一次在线备份，返回备份文件路径。"""
    if not db_path.exists():
        print(f"[备份失败] 源数据库不存在：{db_path}")
        sys.exit(1)

    wal_checkpoint(db_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_path = out_dir / f"{db_path.stem}_{stamp}.db"

    src = sqlite3.connect(str(db_path))
    try:
        dst = sqlite3.connect(str(backup_path))
        try:
            src.backup(dst)  # 在线备份 API：不锁库
            if verify:
                ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
                if ok != "ok":
                    print(f"[备份失败] 完整性校验未通过：{ok}")
                    sys.exit(1)
                print("[校验] PRAGMA integrity_check = ok")
        finally:
            dst.close()
    finally:
        src.close()

    size_mb = backup_path.stat().st_size / 1024 / 1024
    print(f"[备份完成] {backup_path}（{size_mb:.2f} MB）")

    if keep > 0:
        rotate_simple(out_dir, db_path.stem, keep)
    else:
        rotate_gfs(out_dir, db_path.stem, daily=daily, weekly=weekly)
    return backup_path


def rotate_simple(out_dir: Path, stem: str, keep: int) -> None:
    """简单轮转：只保留最近 N 份。"""
    backups = sorted(out_dir.glob(f"{stem}_*.db"))
    for old in backups[:-keep]:
        old.unlink()
        print(f"[轮转] 清理超期备份：{old.name}")


def rotate_gfs(out_dir: Path, stem: str, daily: int = 7, weekly: int = 4) -> None:
    """GFS 轮转：最近 N 天日备全留；更旧的按 ISO 周留最新一份，最多 W 周。"""
    backups = sorted(out_dir.glob(f"{stem}_*.db"))
    if len(backups) <= daily + weekly:
        return
    now = datetime.now()
    by_day: dict[str, list[Path]] = {}
    for p in backups:
        day = p.stem.split("_", 1)[1][:8]  # YYYYMMDD
        by_day.setdefault(day, []).append(p)

    keep_set: set[Path] = set()
    recent = sorted(by_day)[-daily:] if daily > 0 else []
    for day in recent:
        keep_set.update(by_day[day])  # 近 N 天全留（含当日多份）

    older_days = sorted(set(by_day) - set(recent))
    seen_weeks: set[str] = set()
    kept_weeks = 0
    for day in reversed(older_days):  # 从新到旧
        d = datetime.strptime(day, "%Y%m%d")
        week = d.strftime("%G-W%V")
        if week in seen_weeks:
            continue
        if kept_weeks >= weekly:
            break
        seen_weeks.add(week)
        kept_weeks += 1
        keep_set.update(by_day[day][-1:])  # 该周最新一份

    for p in backups:
        if p not in keep_set:
            p.unlink()
            print(f"[轮转-GFS] 清理：{p.name}")
    print(f"[轮转-GFS] 保留 {len(keep_set)} 份（近 {daily} 天全留 + {kept_weeks} 个历史周各 1 份）")


def backup_files(store_dir: Path, out_dir: Path) -> None:
    """附件对象存储目录随库备份（本地后端时建议开启）。"""
    if not store_dir.is_dir():
        print(f"[附件备份] 目录不存在，跳过：{store_dir}")
        return
    dest = out_dir / "file_store"
    shutil.copytree(store_dir, dest, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(".tmp"))
    n = sum(len(files) for _, _, files in os.walk(dest))
    print(f"[附件备份] {store_dir} → {dest}（{n} 个文件，密文）")


def main() -> None:
    parser = argparse.ArgumentParser(description="浙江电信·医疗数链平台 数据库在线备份（等保三级·数据备份）")
    parser.add_argument("--db", default="./yibao.db", help="源数据库路径（默认 ./yibao.db）")
    parser.add_argument("--out", default="./backups", help="备份目录（默认 ./backups）")
    parser.add_argument("--keep", type=int, default=0,
                        help="简单轮转：保留最近 N 份（默认 0 = 用 GFS 策略）")
    parser.add_argument("--daily", type=int, default=7, help="GFS：近 N 天日备全留（默认 7）")
    parser.add_argument("--weekly", type=int, default=4, help="GFS：历史周各留 1 份，最多 W 周（默认 4）")
    parser.add_argument("--no-verify", dest="verify", action="store_false",
                        help="跳过 PRAGMA integrity_check（默认校验）")
    parser.add_argument("--include-files", action="store_true",
                        help="同时备份附件对象存储目录（OBJECT_STORE_DIR，默认 ./file_store）")
    args = parser.parse_args()

    out = Path(args.out)
    backup(Path(args.db), out, keep=args.keep, verify=args.verify,
           daily=args.daily, weekly=args.weekly)
    if args.include_files:
        from app.config import settings

        backup_files(Path(settings.OBJECT_STORE_DIR), out)


if __name__ == "__main__":
    main()
