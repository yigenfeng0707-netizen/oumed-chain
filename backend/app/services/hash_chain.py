"""哈希存证链共享工具（迭代二·C1）：seq 单调序取前驱，消灭并发分叉。

背景：全平台 10 条 sha256 事件链（联邦任务/数据交易/分布式任务/HPCV 门禁/
治理规则/分诊复核/治理产物/交易所申请/治理冲突/传播事件）此前各自用
`created_at desc limit(1)` 取链尖——无锁、无唯一约束，生产 uvicorn --workers 2
下两个并发事件读到同一前驱即链分叉（各 event_hash 自洽但连续性断裂）。

修法：每表加 seq 单调序列列（UNIQUE 约束），前驱按 seq 取；取号与写入在
SAVEPOINT 内 flush，撞唯一约束（两 worker 同时刻号）自动重试重新取链尖。
重试对调用方透明：SAVEPOINT 只回滚本行 INSERT，外层事务其他改动不受影响。

时间语义：链序完全由 seq 决定，created_at 仅作展示——Windows 粗时钟粒度下
同刻事件不再需要微秒递增补丁（rule_evolution/triage 的三份手写拷贝就此退役）。
"""

import hashlib
import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

EMPTY_PREV = "0" * 64  # 空链 Genesis 前驱


async def chain_head(db: AsyncSession, model, hash_attr: str = "event_hash",
                     seq_attr: str = "seq"):
    """按 seq 单调序取链尖行（无 seq 时代的旧行由迁移回填，恒有值）。"""
    return (await db.execute(
        select(model)
        .where(getattr(model, hash_attr).isnot(None))
        .order_by(getattr(model, seq_attr).desc())
        .limit(1)
    )).scalar_one_or_none()


async def append_to_chain(db: AsyncSession, row, digest: str, *,
                          hash_attr: str = "event_hash",
                          prev_attr: str = "prev_hash",
                          seq_attr: str = "seq",
                          max_retries: int = 6) -> str:
    """把一行接入哈希链并 flush（不 commit，由调用方事务统一提交）。

    row: 待入链的 ORM 对象（调用方负责其余业务字段）。
    digest: 本行内容摘要（十六进制串）；event_hash = sha256(prev_hash + digest)。
    并发撞 seq 唯一约束时自动重试（重新读链尖重新取号），重试耗尽抛最后异常。
    返回 event_hash。
    """
    model = type(row)
    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        # no_autoflush：重试路径上 row 还带着上一轮冲突的 seq（pending），
        # 若被 SELECT 的 autoflush 带出去会在 try 外再炸一次 IntegrityError
        with db.no_autoflush:
            last = await chain_head(db, model, hash_attr, seq_attr)
        prev = getattr(last, hash_attr) if last else EMPTY_PREV
        seq = ((getattr(last, seq_attr) or 0) + 1) if last else 1
        setattr(row, prev_attr, prev)
        setattr(row, seq_attr, seq)
        event_hash = hashlib.sha256((prev + digest).encode("utf-8")).hexdigest()
        setattr(row, hash_attr, event_hash)
        try:
            # SAVEPOINT：唯一约束冲突只回滚本行 INSERT，不伤调用方事务
            async with db.begin_nested():
                db.add(row)
                await db.flush()
            return event_hash
        except IntegrityError as exc:
            last_exc = exc
            logger.warning("哈希链取号冲突（第 %d 次重试，表=%s）：%s",
                           attempt, model.__tablename__, exc.orig if exc.orig else exc)
    raise last_exc if last_exc else RuntimeError("哈希链入链失败：未知错误")
