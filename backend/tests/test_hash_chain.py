"""哈希存证链共享工具测试（迭代二·C1，app/services/hash_chain.py）：

- 顺序入链：seq 递增、prev_hash 严格串联、event_hash = sha256(prev + digest)
- 并发入链：8 线程 × 4 条同一链表——seq 无重无缺、链不分叉
  （P0 回归：旧实现 created_at desc limit(1) 在 2 workers 下可分叉）
- SAVEPOINT 重试：并发撞 seq 唯一约束自动重取链尖，调用方无感

共享文件 SQLite + WAL + busy_timeout，模拟生产双 worker 真实并发。
"""

import asyncio
import hashlib
import threading
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Base, FederationJob
from app.services import hash_chain


def _digest(tag: str) -> str:
    return hashlib.sha256(tag.encode()).hexdigest()


@pytest_asyncio.fixture
async def db_engine(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'chain.db'}",
        connect_args={"timeout": 15},  # busy_timeout：并发写等待而非立即报错
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # 与迁移一致：seq 唯一索引是并发安全的安全网（create_all 不含索引）。
        # 用原生 SQL 而非 Index 对象：Index 构造会挂到全局表 metadata，
        # 每个测试重复构造会让 create_all 发出重名 CREATE INDEX
        import sqlalchemy as sa

        await conn.execute(sa.text(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_federation_jobs_seq "
            "ON federation_jobs (seq)"))
    yield engine
    await engine.dispose()


async def _append(db, tag: str):
    job = FederationJob(id=str(uuid.uuid4()), task=tag, rounds=1, status="done")
    eh = await hash_chain.append_to_chain(db, job, _digest(tag))
    return job, eh


async def test_sequential_append_links(db_engine):
    sf = async_sessionmaker(db_engine, expire_on_commit=False)
    async with sf() as db:
        j1, h1 = await _append(db, "a")
        await db.commit()
    async with sf() as db:
        j2, h2 = await _append(db, "b")
        await db.commit()
    assert j1.seq == 1 and j2.seq == 2
    assert j1.prev_hash == "0" * 64
    assert j2.prev_hash == h1
    assert h2 == hashlib.sha256((h1 + _digest("b")).encode()).hexdigest()


async def test_empty_digest_and_return_value(db_engine):
    sf = async_sessionmaker(db_engine, expire_on_commit=False)
    async with sf() as db:
        job, eh = await _append(db, "solo")
        await db.commit()
    expected = hashlib.sha256(("0" * 64 + _digest("solo")).encode()).hexdigest()
    assert eh == expected == job.event_hash
    assert job.prev_hash == "0" * 64


async def test_concurrent_appends_no_fork(db_engine):
    """P0 回归：多线程并发入链后，seq 无重无缺且 prev 严格串联成单链。"""
    sf = async_sessionmaker(db_engine, expire_on_commit=False)
    errors: list[Exception] = []

    def worker(tag: str):
        async def run():
            try:
                for k in range(4):
                    async with sf() as db:
                        await _append(db, f"{tag}-{k}")
                        await db.commit()
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        asyncio.run(run())

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, f"并发入链出错: {errors[:3]}"

    async with sf() as db:
        rows = (await db.execute(
            select(FederationJob)
            .where(FederationJob.event_hash.isnot(None))
            .order_by(FederationJob.seq)
        )).scalars().all()
    assert len(rows) == 32
    seqs = [r.seq for r in rows]
    assert sorted(seqs) == list(range(1, 33)), "seq 有重或缺号"

    by_seq = {r.seq: r for r in rows}
    prev = "0" * 64
    for s in sorted(seqs):
        assert by_seq[s].prev_hash == prev, f"链在 seq={s} 处分叉"
        prev = by_seq[s].event_hash


async def test_multi_append_same_session_sees_previous(db_engine):
    """同 session 连续入链（conflict.py 场景）：后一条能看到前一条。"""
    sf = async_sessionmaker(db_engine, expire_on_commit=False)
    async with sf() as db:
        hashes = []
        for tag in ("x", "y", "z"):
            _, eh = await _append(db, tag)
            hashes.append(eh)
        await db.commit()
    async with sf() as db:
        rows = (await db.execute(
            select(FederationJob).order_by(FederationJob.seq))).scalars().all()
    assert [r.seq for r in rows] == [1, 2, 3]
    assert rows[1].prev_hash == hashes[0]
    assert rows[2].prev_hash == hashes[1]
