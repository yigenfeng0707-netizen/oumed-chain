"""数据库定时备份调度器（存储演进方案 S4，后台任务，零新依赖）。

等保三级要求数据日备；魔搭容器无 crontab，用与 anchor_scheduler 相同的
调度循环模式替代：每日把持久库快照 + GFS 轮转到持久化目录。
调度循环由 main.py lifespan 拉起，失败只记日志，绝不拖垮主服务。
"""

import asyncio
import logging
from pathlib import Path

from app.config import settings

logger = logging.getLogger(__name__)


async def scheduled_backup_once() -> Path | None:
    """执行一次备份（同步 sqlite3 操作丢线程池，不阻塞事件循环）。"""
    from app.services.backup_service import run_backup

    db_path = _db_file_path()
    if db_path is None:
        logger.warning("非 SQLite 后端（%s），跳过进程内备份（PG 用平台快照）",
                       settings.DATABASE_URL.split("://")[0])
        return None
    return await asyncio.to_thread(
        run_backup,
        db_path,
        Path(settings.BACKUP_DIR),
        daily=settings.BACKUP_GFS_DAILY,
        weekly=settings.BACKUP_GFS_WEEKLY,
        include_files=settings.OBJECT_STORE_BACKEND == "local",
        files_dir=Path(settings.OBJECT_STORE_DIR),
    )


def _db_file_path() -> Path | None:
    """从 DATABASE_URL 解析 SQLite 文件路径；非 SQLite 返回 None。"""
    url = settings.DATABASE_URL
    if not url.startswith("sqlite"):
        return None
    path = url.split("///")[-1]  # sqlite+aiosqlite:////mnt/... → /mnt/...
    return Path(path)


async def backup_loop(interval_hours: float) -> None:
    """备份循环：启动后先立即备一次，随后按周期重复（取消即退出）。"""
    interval = max(interval_hours, 0.01) * 3600
    while True:
        try:
            p = await scheduled_backup_once()
            logger.info("定时备份完成：%s", p)
        except Exception as exc:  # 任何异常都不能杀死调度循环
            logger.warning("定时备份失败（下周期重试）：%s", exc)
            # 迭代一·D3：备份失败必须有人知道（等保要求「备份成功可确认」，
            # 静默重试等于没保障）。告警模式复制 admin.py：线程池 + 吞异常。
            try:
                from app.services import alerting

                await asyncio.to_thread(
                    alerting.send_alert,
                    "backup_failure",
                    "定时数据库备份失败",
                    f"本周期备份失败（下周期自动重试）：{exc}",
                )
            except Exception:  # noqa: BLE001
                pass  # 告警触达失败不影响调度循环
        await asyncio.sleep(interval)


def start_backup_task() -> asyncio.Task | None:
    """按配置启动调度任务；间隔为 0 时返回 None（仅手动备份）。"""
    if settings.BACKUP_INTERVAL_HOURS <= 0:
        return None
    return asyncio.create_task(
        backup_loop(settings.BACKUP_INTERVAL_HOURS),
        name="backup-scheduler",
    )
