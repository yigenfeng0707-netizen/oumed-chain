from contextlib import suppress
from pathlib import Path
import asyncio

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

engine = create_async_engine(settings.DATABASE_URL, echo=False)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragma(dbapi_conn, _record):
    """SQLite 连接级调参（存储演进方案 S1）。

    - journal_mode=WAL：读写不互斥，消除多 worker（生产 Dockerfile --workers 2）
      下的 database is locked；
    - busy_timeout=10s：写锁等待上限，替代默认 5s；
    - synchronous=NORMAL：WAL 下的安全折中（掉电最多丢最后事务，不损库）。

    仅对 SQLite 方言生效；PG（asyncpg）直连跳过。WAL 是库级持久属性，
    每次连接重复设置无害且可自愈（如库文件被拷贝到新环境后退化）。
    """
    if engine.dialect.name != "sqlite":
        return
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=10000")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


async def get_db():
    async with async_session() as session:
        yield session


# SQLite 轻量迁移 DDL：给已有表补新增列
# （create_all 只建新表不改旧表；重复执行时忽略 DuplicateColumn）
# ⚠️ scripts/init_db.py 必须共用本清单：平台入口先跑 init_db.py 再跑种子账号，
#    持久库旧 schema 缺新列会导致种子插入失败回滚（2026-12-13 线上实证：
#    医生账号种子因 users 表缺 department 列报错，连带医院记录一起回滚）
MIGRATION_DDLS = (
    "ALTER TABLE users ADD COLUMN email VARCHAR(255)",
    "ALTER TABLE users ADD COLUMN password_hash VARCHAR(255)",
    "ALTER TABLE users ADD COLUMN role VARCHAR(30) NOT NULL DEFAULT 'member'",
    # P1.3 节点存活可见性：最后活跃时间（可空，历史节点未上报前为 NULL）
    "ALTER TABLE federated_nodes ADD COLUMN last_seen_at DATETIME",
    # P2.3 多租户：医院级租户归属（可空，历史数据 NULL=平台直管）
    "ALTER TABLE users ADD COLUMN hospital_id INTEGER",
    "ALTER TABLE federated_nodes ADD COLUMN hospital_id INTEGER",
    "ALTER TABLE distributed_federation_jobs ADD COLUMN hospital_id INTEGER",
    # 分角色注册：医生执业信息（可空，member/管理者为 NULL）
    "ALTER TABLE users ADD COLUMN department VARCHAR(50)",
    "ALTER TABLE users ADD COLUMN title VARCHAR(50)",
    "ALTER TABLE users ADD COLUMN license_no VARCHAR(50)",
)


async def migrate_sqlite_columns(conn) -> None:
    """对已存在的表幂等补齐新增列（conn 须处于未提交事务中）。

    ⚠️ S3 迁移收口后 deprecated：仅作为「早于 Alembic 的古董库」在 stamp
    前的兜底补列保留一个周期。新列一律走 Alembic revision
    （migrations/versions/），由 run_schema_migration 统一执行。
    """
    from sqlalchemy import text

    for ddl in MIGRATION_DDLS:
        with suppress(Exception):  # 列已存在
            await conn.execute(text(ddl))


def _alembic(*args: str, url: str | None = None) -> None:
    """以编程方式执行 Alembic 命令（连接串经 env.py 与应用同源）。

    url 显式传入时写入 sqlalchemy.url——env.py 检测到非占位符即直接采用，
    保证迁移目标与应用引擎严格同库，不依赖进程环境变量状态。
    """
    from alembic import command
    from alembic.config import Config

    ini = Path(__file__).resolve().parents[1] / "alembic.ini"
    cfg = Config(str(ini))
    if url:
        cfg.set_main_option("sqlalchemy.url", url)
    getattr(command, args[0])(cfg, *args[1:])


async def run_schema_migration(engine) -> None:
    """S3 迁移收口：Alembic 成为唯一 schema 演进通道（存储演进方案）。

    调用方须已执行 create_all（本函数会补跑，见下）。分支：
    - 库中已有 alembic_version（常规路径）→ `alembic upgrade head` 增量；
    - 无 alembic_version（新库 / 早于 Alembic 的古董库）→ 先跑 deprecated
      MIGRATION_DDLS 幂等补列（古董库兜底），再 `alembic stamp head` 收编，
      此后走常规增量。

    正确性由 tests/test_schema_consistency.py 门禁保证：alembic head 与
    create_all 在全新库上逐列一致。
    """
    from sqlalchemy import inspect

    from app.models import Base

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

        def _has_alembic_version(sync_conn) -> bool:
            return inspect(sync_conn).has_table("alembic_version")

        has_alembic = await conn.run_sync(_has_alembic_version)

    if has_alembic:
        await asyncio.to_thread(_alembic, "upgrade", "head", url=str(engine.url))
    else:
        async with engine.begin() as conn:
            await migrate_sqlite_columns(conn)
        await asyncio.to_thread(_alembic, "stamp", "head", url=str(engine.url))


async def init_db():
    await run_schema_migration(engine)
