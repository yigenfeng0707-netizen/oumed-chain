"""数据库备份服务（存储演进方案 S4）：等保三级·每日备份的进程内实现。

被两处复用：
- scripts/backup_db.py：CLI 手动/外部 cron 触发；
- backup_scheduler.py：应用内置每日调度（魔搭无 crontab，用调度循环替代）。

能力：WAL checkpoint 前置（S1 启用 WAL 后的配套）+ 在线备份 API（不锁业务）
+ integrity_check + GFS 轮转（近 N 天日备全留 + 历史周各留 1 份）+
附件对象存储目录随备（--include-files / include_files=True）。

备份保留策略（等保三级）：默认近 7 天日备全留 + 4 个历史周各留最新 1 份。
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger(__name__)


def wal_checkpoint(db_path: Path) -> None:
    """备份前把 WAL 内容 checkpoint 回主库（S1 启用 WAL 后的配套动作）。"""
    src = sqlite3.connect(str(db_path))
    try:
        mode = src.execute("PRAGMA journal_mode").fetchone()[0]
        if mode.lower() == "wal":
            busy, log, ckpt = src.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            logger.info("备份前 checkpoint：busy=%s log=%s checkpointed=%s", busy, log, ckpt)
    finally:
        src.close()


def run_backup(db_path: Path, out_dir: Path, keep: int = 0, verify: bool = True,
               daily: int = 7, weekly: int = 4,
               include_files: bool = False, files_dir: Path | None = None) -> Path:
    """执行一次在线备份，返回备份文件路径。异常向上抛（调用方决定是否容忍）。"""
    if not db_path.exists():
        raise FileNotFoundError(f"源数据库不存在：{db_path}")

    wal_checkpoint(db_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    # UTC 命名（迭代二·C6）：GFS 周轮转按文件名 strptime 分桶，本地时间在
    # 时区切换/漂移时会错桶；库内时间语义全是 UTC 墙钟，命名与之对齐
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_%f")
    backup_path = out_dir / f"{db_path.stem}_{stamp}.db"

    src = sqlite3.connect(str(db_path))
    try:
        dst = sqlite3.connect(str(backup_path))
        try:
            src.backup(dst)  # 在线备份 API：不锁库
            if verify:
                ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
                if ok != "ok":
                    backup_path.unlink(missing_ok=True)
                    raise RuntimeError(f"备份完整性校验未通过：{ok}")
        finally:
            dst.close()
    finally:
        src.close()

    size_mb = backup_path.stat().st_size / 1024 / 1024
    logger.info("备份完成：%s（%.2f MB）", backup_path, size_mb)

    if keep > 0:
        _rotate_simple(out_dir, db_path.stem, keep)
    else:
        _rotate_gfs(out_dir, db_path.stem, daily=daily, weekly=weekly)
    if include_files and files_dir is not None:
        _backup_files(files_dir, out_dir)
    return backup_path


def _rotate_simple(out_dir: Path, stem: str, keep: int) -> None:
    """简单轮转：只保留最近 N 份。"""
    backups = sorted(out_dir.glob(f"{stem}_*.db"))
    for old in backups[:-keep]:
        old.unlink()
        logger.info("轮转清理：%s", old.name)


def _rotate_gfs(out_dir: Path, stem: str, daily: int = 7, weekly: int = 4) -> None:
    """GFS 轮转：最近 N 天日备全留；更旧的按 ISO 周留最新一份，最多 W 周。"""
    backups = sorted(out_dir.glob(f"{stem}_*.db"))
    if len(backups) <= daily + weekly:
        return
    by_day: dict[str, list[Path]] = {}
    for p in backups:
        day = p.stem.split("_", 1)[1][:8]  # YYYYMMDD
        by_day.setdefault(day, []).append(p)

    keep_set: set[Path] = set()
    recent = sorted(by_day)[-daily:] if daily > 0 else []
    for day in recent:
        keep_set.update(by_day[day])

    older_days = sorted(set(by_day) - set(recent))
    seen_weeks: set[str] = set()
    kept_weeks = 0
    for day in reversed(older_days):
        week = datetime.strptime(day, "%Y%m%d").strftime("%G-W%V")
        if week in seen_weeks or kept_weeks >= weekly:
            continue
        seen_weeks.add(week)
        kept_weeks += 1
        keep_set.update(by_day[day][-1:])

    for p in backups:
        if p not in keep_set:
            p.unlink()
            logger.info("GFS 轮转清理：%s", p.name)
    logger.info("GFS 轮转后保留 %d 份", len(keep_set))


def _backup_files(store_dir: Path, out_dir: Path) -> None:
    """附件对象存储目录随库备份（本地后端时建议开启；密文落盘，离线副本安全）。"""
    if not store_dir.is_dir():
        logger.info("附件目录不存在，跳过随备：%s", store_dir)
        return
    dest = out_dir / "file_store"
    shutil.copytree(store_dir, dest, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(".tmp"))
    n = sum(len(files) for _, _, files in os.walk(dest))
    logger.info("附件随备：%s → %s（%d 个文件，密文）", store_dir, dest, n)
