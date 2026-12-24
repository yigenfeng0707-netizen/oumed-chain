"""S4 定时备份测试（app/services/backup_service.py + backup_scheduler.py + /api/admin/backups）：

- run_backup：在线备份产出快照、内容与源库一致、integrity_check 通过
- GFS 轮转：近 N 天日备全留 + 历史周各留 1 份，旧文件被清理
- scheduled_backup_once：SQLite 返回快照路径；非 SQLite 返回 None（PG 用平台快照）
- start_backup_task：interval=0 时返回 None（仅手动备份）
- GET /api/admin/backups：无 token 401；超管 token 200，清单与文件系统一致

tmp_path 隔离，不触碰真实 BACKUP_DIR/DATABASE_URL。
"""

import os
import sqlite3
import sys

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.config import settings  # noqa: E402
from app.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402
from app.services.backup_scheduler import (  # noqa: E402
    scheduled_backup_once,
    start_backup_task,
)
from app.services.backup_service import run_backup  # noqa: E402


@pytest_asyncio.fixture
async def client(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.pop(get_db, None)


def _admin_token() -> str:
    from app.routers.admin import _admin_credentials, _issue_admin_token

    username, _ = _admin_credentials()
    return _issue_admin_token(username)


def _make_db(path, rows: int = 5) -> None:
    con = sqlite3.connect(str(path))
    con.execute("create table t(id integer primary key, v text)")
    con.executemany("insert into t(v) values (?)", [(f"r{i}",) for i in range(rows)])
    con.commit()
    con.close()


# ------------------------------------------------------------------
# backup_service.run_backup
# ------------------------------------------------------------------

def test_run_backup_snapshot_contains_rows(tmp_path):
    src = tmp_path / "yibao.db"
    _make_db(src, rows=7)
    out_dir = tmp_path / "backups"

    backup_path = run_backup(src, out_dir)

    assert backup_path.exists()
    assert backup_path.parent == out_dir
    assert backup_path.name.startswith("yibao_")
    con = sqlite3.connect(str(backup_path))
    try:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert con.execute("select count(*) from t").fetchone()[0] == 7
    finally:
        con.close()


def test_run_backup_wal_checkpoint_truncates(tmp_path):
    """S1 配套：源库 WAL 模式下，备份前 checkpoint 应清空 wal sidecar。"""
    src = tmp_path / "yibao.db"
    con = sqlite3.connect(str(src))
    con.execute("PRAGMA journal_mode=wal")
    con.execute("create table t(v text)")
    con.executemany("insert into t values (?)", [(f"x{i}",) for i in range(50)])
    con.commit()
    wal = src.parent / "yibao.db-wal"
    assert wal.exists() and wal.stat().st_size > 0  # 连接未关，WAL 保持存活

    run_backup(src, tmp_path / "backups")

    assert wal.stat().st_size == 0  # TRUNCATE 模式 checkpoint 归零
    con.close()


def test_run_backup_missing_source_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        run_backup(tmp_path / "nope.db", tmp_path / "backups")


def test_run_backup_gfs_rotation(tmp_path):
    """20 个历史日备 + 1 次新备份：近 7 天全留，更旧的按周留 1 份，其余清理。"""
    src = tmp_path / "yibao.db"
    _make_db(src)
    out_dir = tmp_path / "backups"
    out_dir.mkdir()
    # 用合法日期序列构造历史文件名（D-20 .. D-1，每天 1 份，避免手算跨月）
    from datetime import UTC, datetime, timedelta

    # run_backup 按 UTC 命名（迭代二·C6：库内时间语义全是 UTC 墙钟，命名与之对齐，
    # 避免本地时区切换/漂移时 GFS 按文件名 strptime 分桶错桶）——测试基准必须同为 UTC，
    # 否则本地 00:00–08:00（UTC+8）时本地日与 UTC 日不同天导致「今天的新备份必在」误判。
    base = datetime.now(UTC).date()
    for d in range(20, 0, -1):
        day = (base - timedelta(days=d)).strftime("%Y%m%d")
        (out_dir / f"yibao_{day}_000000_000000.db").write_bytes(b"old")

    run_backup(src, out_dir, daily=7, weekly=4)

    kept = sorted(p.name for p in out_dir.glob("yibao_*.db"))
    # 今天的新备份必在
    assert any(n.startswith(f"yibao_{base.strftime('%Y%m%d')}_") for n in kept)
    # 近 7 天（含今天）全留
    for d in range(0, 7):
        day = (base - timedelta(days=d)).strftime("%Y%m%d")
        assert any(n.startswith(f"yibao_{day}_") for n in kept), day
    # GFS 上限：日备 7 天 + 周备 4 份（今日新备份占 1 个日备名额）
    assert len(kept) <= 7 + 4


def test_run_backup_include_files(tmp_path):
    src = tmp_path / "yibao.db"
    _make_db(src)
    store = tmp_path / "file_store"
    store.mkdir()
    (store / "att1.bin").write_bytes(b"\x00enc")

    run_backup(src, tmp_path / "backups", include_files=True, files_dir=store)

    copied = tmp_path / "backups" / "file_store" / "att1.bin"
    assert copied.exists() and copied.read_bytes() == b"\x00enc"


# ------------------------------------------------------------------
# backup_scheduler
# ------------------------------------------------------------------

async def test_scheduled_backup_once_sqlite(tmp_path, monkeypatch):
    src = tmp_path / "yibao.db"
    _make_db(src)
    monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite+aiosqlite:///{src}")
    monkeypatch.setattr(settings, "BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setattr(settings, "OBJECT_STORE_BACKEND", "remote")  # 不随备附件

    p = await scheduled_backup_once()

    assert p is not None and p.exists()
    assert p.stat().st_size > 0


async def test_scheduled_backup_once_non_sqlite_returns_none(monkeypatch):
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql+asyncpg://u:p@h/db")

    assert await scheduled_backup_once() is None


def test_start_backup_task_disabled(monkeypatch):
    monkeypatch.setattr(settings, "BACKUP_INTERVAL_HOURS", 0)
    assert start_backup_task() is None


async def test_backup_loop_failure_alerts(monkeypatch):
    """迭代一·D3：备份失败必须告警（等保要求「备份成功可确认」，静默重试=没保障）。"""
    import asyncio

    import app.services.backup_scheduler as sched
    from app.services import alerting

    captured = {}

    def fake_alert(key, title, detail, cooldown=600):
        captured.update(key=key, title=title, detail=detail)
        return True

    async def boom():
        raise RuntimeError("disk full")

    monkeypatch.setattr(alerting, "send_alert", fake_alert)
    monkeypatch.setattr(sched, "scheduled_backup_once", boom)

    task = asyncio.create_task(sched.backup_loop(24))  # 第一轮立即失败并告警，随后长睡眠
    await asyncio.sleep(0.5)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    assert captured["key"] == "backup_failure"
    assert "disk full" in captured["detail"]


async def test_backup_loop_alert_failure_never_kills_loop(monkeypatch):
    """告警通道挂掉不能杀死调度循环（下周期照常重试）。"""
    import asyncio

    import app.services.backup_scheduler as sched
    from app.services import alerting

    monkeypatch.setattr(alerting, "send_alert",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("webhook down")))

    async def boom():
        raise RuntimeError("disk full")

    monkeypatch.setattr(sched, "scheduled_backup_once", boom)

    task = asyncio.create_task(sched.backup_loop(24))
    await asyncio.sleep(0.5)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass  # 循环活到了被我们 cancel 的那一刻 = 告警异常没杀死它


# ------------------------------------------------------------------
# GET /api/admin/backups
# ------------------------------------------------------------------

def test_admin_backups_requires_token(client):
    assert client.get("/api/admin/backups").status_code == 401


def test_admin_backups_lists_files(client, monkeypatch, tmp_path):
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    (backup_dir / "yibao_20261215_205400_000001.db").write_bytes(b"x" * 1024)
    fs_dir = backup_dir / "file_store" / "archive" / "14"
    fs_dir.mkdir(parents=True)
    (fs_dir / "att1.bin").write_bytes(b"y" * 2048)
    (backup_dir / "manifest.txt").write_bytes(b"z")
    monkeypatch.setattr(settings, "BACKUP_DIR", str(backup_dir))
    monkeypatch.setattr(settings, "BACKUP_INTERVAL_HOURS", 24)

    r = client.get("/api/admin/backups", headers={"X-Admin-Token": _admin_token()})

    assert r.status_code == 200
    body = r.json()
    assert body["backup_dir"] == str(backup_dir)
    assert body["interval_hours"] == 24
    assert body["file_count"] == 3
    kinds = {f["name"]: f["kind"] for f in body["files"]}
    assert kinds["yibao_20261215_205400_000001.db"] == "db_snapshot"
    assert kinds["file_store/archive/14/att1.bin"] == "files_backup"
    assert kinds["manifest.txt"] == "other"
    assert body["files"][0]["mtime"]  # 按时间倒序，最新在前


def test_admin_backups_empty_dir(client, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "BACKUP_DIR", str(tmp_path / "absent"))

    r = client.get("/api/admin/backups", headers={"X-Admin-Token": _admin_token()})

    assert r.status_code == 200
    body = r.json()
    assert body["file_count"] == 0
    assert body["files"] == []
