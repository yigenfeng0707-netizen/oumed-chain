"""等保三级·数据备份 CLI（P0-1.2 / 存储演进方案 S4）。

备份核心逻辑在 app/services/backup_service.py（进程内定时调度共用同一实现）。
本脚本只是命令行入口：手动/外部 cron 触发用。

用法（在 backend/ 目录下运行）：
    python scripts/backup_db.py                                  # 日备（GFS：7 日 + 4 周周备）
    python scripts/backup_db.py --keep 14                        # 简单轮转：只保留最近 14 份
    python scripts/backup_db.py --db other.db --out /path/to/backups
    python scripts/backup_db.py --include-files                  # 连附件对象存储目录一起备份
    python scripts/backup_db.py --no-verify                      # 跳过完整性校验

恢复演练（等保三级验收要求"备份可恢复"）：
    1. 停止后端服务（或确认无写入）；
    2. 用备份文件替换源库：copy /y backups/yibao_YYYYMMDD_HHMMSS.db yibao.db
       （Windows）或 cp backups/yibao_*.db yibao.db（Linux）；
    3. 重启服务，访问 /api/health/detailed 确认 database available；
    4. 抽查业务数据（如 GET /api/users/user_001/profile）确认完整。
    建议每季度演练一次并留存演练记录。
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.services.backup_service import run_backup  # noqa: E402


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

    files_dir = Path(settings.OBJECT_STORE_DIR) if args.include_files else None
    try:
        backup_path = run_backup(
            Path(args.db), Path(args.out), keep=args.keep, verify=args.verify,
            daily=args.daily, weekly=args.weekly,
            include_files=args.include_files, files_dir=files_dir,
        )
        print(f"[备份完成] {backup_path}")
    except Exception as exc:
        print(f"[备份失败] {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
