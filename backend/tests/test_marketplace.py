"""数据要素市场单元测试（产品种子 / 交易分成 / 存证链连续性 / 监管统计）。"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.models import DataProduct, DataTransaction  # noqa: E402

REVENUE_SPLIT = {"provider": 0.7, "platform": 0.2, "contributor": 0.1}


async def _fresh_db():
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    from app.database import init_db  # noqa: F401  确保模型导入
    from app.models import Base

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)()


async def _seed(session):
    from app.routers.marketplace import SEED_PRODUCTS, _append_chain

    for p in SEED_PRODUCTS:
        session.add(DataProduct(id=p["name"][:36], **p))
    await session.commit()
    txs = []
    from sqlalchemy import select

    products = (await session.execute(select(DataProduct))).scalars().all()
    for i, prod in enumerate(products[:3]):
        tx = DataTransaction(
            id=f"tx-test-{i}", product_id=prod.id, product_name=prod.name,
            buyer=f"测试买方{i}", amount=prod.price, status="已成交",
            revenue_provider=round(prod.price * 0.7),
            revenue_contributor=round(prod.price * 0.1),
            revenue_platform=0,  # 生产逻辑：平台取余数，保证分成之和恒等于交易额
            purpose="单元测试",
        )
        tx.revenue_platform = tx.amount - tx.revenue_provider - tx.revenue_contributor
        session.add(tx)
        await _append_chain(session, tx)
        await session.commit()
        txs.append(tx)
    return products, txs


def test_revenue_split_math():
    price = 80000
    assert int(price * 0.7) == 56000
    assert int(price * 0.2) == 16000
    assert int(price * 0.1) == 8000
    assert int(price * 0.7) + int(price * 0.2) + int(price * 0.1) == price


def test_seed_six_products():
    async def run():
        session = await _fresh_db()
        from sqlalchemy import func, select

        from app.routers.marketplace import SEED_PRODUCTS, _seed_if_empty

        await _seed_if_empty(session)
        return (await session.execute(
            select(func.count()).select_from(DataProduct))).scalar(), len(SEED_PRODUCTS)

    n, expect = asyncio.run(run())
    assert n == expect == 6


def test_audit_chain_links():
    async def run():
        session = await _fresh_db()
        _, txs = await _seed(session)
        return txs

    txs = asyncio.run(run())
    assert len(txs) == 3
    assert txs[0].prev_hash == "0" * 64
    for prev, cur in zip(txs, txs[1:]):
        assert cur.prev_hash == prev.event_hash
        assert cur.event_hash != prev.event_hash
    assert all(len(t.event_hash) == 64 for t in txs)


def test_transaction_totals_consistent():
    async def run():
        session = await _fresh_db()
        products, txs = await _seed(session)
        return products, txs

    products, txs = asyncio.run(run())
    assert sum(t.amount for t in txs) == sum(p.price for p in products[:3])
    for t in txs:
        assert t.revenue_provider + t.revenue_platform + t.revenue_contributor == t.amount


def test_purchase_writes_authorization_when_user_given():
    """购买即授权：传 authorized_user_id 时写授权台账（授权后可消费）。"""

    async def run():
        from datetime import UTC, datetime

        from sqlalchemy import select

        session = await _fresh_db()
        from app.models import DataAuthorization, User
        from app.routers.marketplace import PurchaseRequest, _seed_if_empty, purchase

        session.add(User(id=9, name="数据集团队", age=30, gender="女", city="杭州",
                         insurance_type="职工医保", employee_status="在职"))
        await session.commit()
        await _seed_if_empty(session)
        products = (await session.execute(select(DataProduct))).scalars().all()
        target = next(p for p in products if "HPCV" in p.name)
        req = PurchaseRequest(product_id=target.id, buyer="数据集团队",
                              purpose="专病数据集封装", authorized_user_id=9)
        tx = await purchase(req, session, _session="anonymous")
        auths = (await session.execute(select(DataAuthorization))).scalars().all()
        return tx, auths

    from datetime import UTC, datetime

    import asyncio

    tx, auths = asyncio.run(run())
    assert tx["status"] == "已成交"
    assert "已写授权台账" in tx["authorization"]
    assert len(auths) == 1
    assert "HPCV" in auths[0].data_type
    assert auths[0].authorized_agent == "数据集团队"
    # SQLite 读回 naive 时间（UTC 墙钟），与 naive now 比较（见 oumed-chain-datetime-pitfalls）
    assert auths[0].expires_at > datetime.now(UTC).replace(tzinfo=None)
