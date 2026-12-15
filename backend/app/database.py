from pathlib import Path
import asyncio
import logging

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

logger = logging.getLogger(__name__)

# 最近一次 schema 迁移错误（None = 无；/api/health 暴露，DEMO_MODE 带诊断详情）
_migration_error: str | None = None


def get_migration_error() -> str | None:
    return _migration_error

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


def _migrate_legacy_sqlite(url: str) -> None:
    """古董库收编（S3）：改名旧表 → Alembic 全新建 head schema → 数据拷回。

    为什么不能只补缺失列：古董库与 head 的漂移不止「缺列」——还有 Alembic
    revision 里的非空列（带默认/回填逻辑，如 ads_hpcv_gv10.symptom_score）、
    可空性变更（SQLite 无法在线 ALTER，如 body_archive_files.content）等，
    泛型 ADD COLUMN 覆盖不了（2026-12-15 双双实证）。唯一正确做法是让真正
    的 Alembic 链重建 schema，再把数据按列交集拷回。

    步骤（foreign_keys=off 须在事务外设置于同一连接）：
    1. 所有业务表改名 _s3legacy_<name>；
    2. alembic upgrade head（全新建表，含 alembic_version）；
    3. 逐表按列交集 INSERT SELECT 拷回（加密列原样搬密文）；
    4. DROP _s3legacy_*（旧表已不在 models 中的同样清除，数据留在改名副本
       已随 DROP 丢弃——如需保留请先备份库文件）。

    仅支持 SQLite；PG 古董库走 P1 的专用数据迁移（本机无同步 PG 驱动）。
    """
    from sqlalchemy import create_engine, inspect, text

    if not url.startswith("sqlite"):
        raise RuntimeError(
            "PG 古董库（无 alembic_version）暂不支持自动收编——"
            "请在 P1 切 PG 时按《存储架构演进方案》走专用数据迁移"
        )
    eng = create_engine(url.replace("sqlite+aiosqlite", "sqlite"))
    insp = inspect(eng)
    legacy_tables = [t for t in insp.get_table_names() if t != "alembic_version"]
    c = eng.connect()
    c.execute(text("PRAGMA foreign_keys=off"))
    renamed: list[str] = []
    try:
        for t in legacy_tables:
            # 索引名在 SQLite 中全局唯一且改名后仍挂旧名，必须先 drop 再让 Alembic 重建
            for idx in insp.get_indexes(t):
                c.execute(text(f'DROP INDEX IF EXISTS "{idx["name"]}"'))
            c.execute(text(f'ALTER TABLE "{t}" RENAME TO "_s3legacy_{t}"'))
            renamed.append(t)
        c.commit()
        _alembic("upgrade", "head", url=url)

        # 数据拷回：按新旧列交集 INSERT SELECT（加密列原样搬密文）
        new_tables = set(inspect(eng).get_table_names())
        copied = 0
        for t in legacy_tables:
            if t not in new_tables:
                continue
            old_cols = {r[1] for r in c.execute(text(f'PRAGMA table_info("_s3legacy_{t}")')).fetchall()}
            new_cols = [r[1] for r in c.execute(text(f'PRAGMA table_info("{t}")')).fetchall()]
            common = [col for col in new_cols if col in old_cols]
            if not common:
                continue
            collist = ", ".join(f'"{x}"' for x in common)
            c.execute(text(f'INSERT INTO "{t}" ({collist}) SELECT {collist} FROM "_s3legacy_{t}"'))
            copied += 1
        for t in legacy_tables:
            c.execute(text(f'DROP TABLE IF EXISTS "_s3legacy_{t}"'))
        c.commit()
    except Exception:
        if c.in_transaction():
            c.rollback()
        # 回滚：drop 收编产生的新表，把改名表全部还原——旧库原状恢复
        c2 = eng.connect()
        c2.execute(text("PRAGMA foreign_keys=off"))
        new_tables = set(inspect(eng).get_table_names())
        for t in legacy_tables:
            if t in new_tables:
                c2.execute(text(f'DROP TABLE IF EXISTS "{t}"'))
        for t in renamed:
            c2.execute(text(f'ALTER TABLE "_s3legacy_{t}" RENAME TO "{t}"'))
        c2.commit()
        c2.close()
        raise
    finally:
        c.close()
    eng.dispose()
    logger.info("古董库收编完成：重建 %d 张表、拷回 %d 张表数据", len(legacy_tables), copied)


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

    不再先 create_all——门禁（tests/test_schema_consistency.py）保证
    alembic head 与 models 完全一致，Alembic 即完整 schema 来源；先
    create_all 反而会让落后库上的 revision create_table 撞「已存在」。分支：
    - 库中 alembic_version 有行（常规路径）→ `alembic upgrade head` 增量；
    - 无/为空（新库 / 古董库）→ _migrate_legacy_sqlite 收编（改名旧表 →
      全量重建 → 数据拷回），此后走常规增量。
    """
    from sqlalchemy import inspect, text

    def _has_alembic_version(sync_conn) -> bool:
        # 判断「已纳管」要看行数而非表存在：空表（从未真正迁移/被清空）
        # 走收编分支，避免对存量库重放全量 baseline
        if not inspect(sync_conn).has_table("alembic_version"):
            return False
        return sync_conn.execute(text("SELECT COUNT(*) FROM alembic_version")).scalar() > 0

    async with engine.begin() as conn:
        has_alembic = await conn.run_sync(_has_alembic_version)

    if has_alembic:
        await asyncio.to_thread(_alembic, "upgrade", "head", url=str(engine.url))
    else:
        global _migration_error
        try:
            await asyncio.to_thread(_migrate_legacy_sqlite, str(engine.url))
        except Exception:
            # 收编失败已内部回滚（旧库原状恢复）；记录错误供 /api/health 暴露，
            # 应用降级起在旧 schema 上（部分新列端点 500，其余可用）
            import traceback

            _migration_error = traceback.format_exc()
            logger.error("古董库收编失败（已回滚），应用降级运行：%s", _migration_error[-500:])


async def init_db():
    await run_schema_migration(engine)
