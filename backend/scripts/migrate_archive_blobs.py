"""S2 附件 BLOB 迁移：body_archive_files 历史行 content → 对象存储。

存储演进方案 S2 配套脚本。逐行取 content 非空且 storage_uri 为空的旧行，
信封加密后落对象存储（save_attachment），回填 storage_uri 并置空 content。
可重复执行（幂等：只处理 storage_uri IS NULL 的行）。

用法：
    cd backend && python scripts/migrate_archive_blobs.py            # 实迁
    cd backend && python scripts/migrate_archive_blobs.py --dry-run  # 只统计
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select  # noqa: E402

from app.models import BodyArchiveFile  # noqa: E402
from app.services.object_store import save_attachment  # noqa: E402


async def main(dry_run: bool) -> int:
    from app.database import async_session

    migrated = skipped = 0
    async with async_session() as session:
        total = (
            await session.execute(
                select(func.count(BodyArchiveFile.id)).where(BodyArchiveFile.storage_uri.is_(None))
            )
        ).scalar()
        rows = (
            await session.execute(
                select(BodyArchiveFile).where(BodyArchiveFile.storage_uri.is_(None)).order_by(BodyArchiveFile.id)
            )
        ).scalars().all()
        print(f"待迁移历史 BLOB 行: {total}")
        for row in rows:
            if row.content is None:
                skipped += 1
                continue
            if dry_run:
                print(f"  [dry-run] 将迁移: id={row.id} stored_name={row.stored_name} size={row.size_bytes}")
                migrated += 1
                continue
            uri = save_attachment(row.user_id, row.stored_name, row.content)
            row.storage_uri = uri
            # 置 b"" 而非 NULL：存量库 content 列仍为 NOT NULL（SQLite 无法在线
            # 改可空），b"" 对新旧两态都合法；读取走 storage_uri 不受影响
            row.content = b""
            migrated += 1
            if migrated % 20 == 0:
                await session.commit()
                print(f"  已迁移 {migrated} 行…")
        await session.commit()
    print(f"完成: 迁移 {migrated} 行, 空内容跳过 {skipped} 行" + ("（dry-run 未实际写入）" if dry_run else ""))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="附件 BLOB → 对象存储 迁移")
    parser.add_argument("--dry-run", action="store_true", help="只统计不写入")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.dry_run)))
