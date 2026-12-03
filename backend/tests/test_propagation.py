"""P0-3 本体变更传播测试（app/services/ontology/propagation.py）：

验收标准（对标 docs/FDP对标升级改造计划.md P0-3）：
- 四类事件的传播闭包正确（受影响对象无遗漏、动作语义正确）；
- update 动作真实落库（转院改归属、下架改状态）；
- 事件入存证链（sha256 串联、连续可验）；
- 未知事件/源对象安全拒绝；
- /api/ontology/propagation 路由全端点行为。
"""

import os
import sys
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Base,
    DataAuthorization,
    DataProduct,
    DataTransaction,
    MedicalRecord,
    MedicationRecord,
    PaymentOrder,
    PropagationEvent,
    User,
)
from app.services.ontology import propagation  # noqa: E402


async def _fresh_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, class_=AsyncSession,
                              expire_on_commit=False)(), engine


async def _seed(session):
    session.add(User(id=1, name="张阿姨", age=62, gender="女", city="杭州",
                     insurance_type="职工医保", employee_status="退休",
                     hospital_id=None))
    # 就诊 + 同日用药 + 非同日用药 + 授权（含"就诊记录"域）
    session.add(MedicalRecord(id=11, user_id=1, date=datetime(2026, 9, 1, 10, 30),
                              hospital="A_三甲医院", department="心内科",
                              diagnosis="心力衰竭", visit_type="门诊",
                              total_cost=1200.0, reimbursed_amount=800.0))
    session.add(MedicationRecord(id=21, user_id=1, date=datetime(2026, 9, 1, 11, 0),
                                 medication_name="呋塞米", category="利尿剂",
                                 quantity=3, unit_price=12.5, is_chronic=True))
    session.add(MedicationRecord(id=22, user_id=1, date=datetime(2026, 9, 10),
                                 medication_name="美托洛尔", category="β受体阻滞剂",
                                 quantity=1, unit_price=20.0, is_chronic=True))
    session.add(DataAuthorization(id=41, user_id=1, data_type="就诊记录",
                                  authorized_agent="健康卫士Agent",
                                  authorized_at=datetime(2026, 9, 1),
                                  expires_at=datetime(2027, 9, 1, tzinfo=UTC),
                                  is_active=True))
    session.add(DataAuthorization(id=42, user_id=1, data_type="用药记录",
                                  authorized_agent="健康卫士Agent",
                                  authorized_at=datetime(2026, 9, 1),
                                  expires_at=datetime(2027, 9, 1, tzinfo=UTC),
                                  is_active=True))
    # 数据产品 + 已成交交易 + 支付
    session.add(DataProduct(id="prod-1", name="心衰队列", provider="A_三甲医院",
                            data_type="数据集", price=120000, status="在售"))
    session.add(DataTransaction(id="tx-1", product_id="prod-1", product_name="心衰队列",
                                buyer="研究机构", amount=120000, status="已成交"))
    session.add(PaymentOrder(order_no="OM-TEST-1", kind="marketplace", ref_id="tx-1",
                             subject="心衰队列", amount_cents=12000000, status="paid"))
    await session.commit()


@pytest_asyncio.fixture
async def db():
    session, engine = await _fresh_db()
    await _seed(session)
    yield session
    await session.close()
    await engine.dispose()


# ---------------------------------------------------------------------------
# 传播闭包
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_encounter_cancelled_closure(db):
    """就诊取消 → 派生诊断 + 同日用药（非同日用药排除）+ 授权通知。"""
    affected = await propagation.resolve(db, "encounter.cancelled", "11")
    by = {(a["object"], str(a["ref"])): a for a in affected}
    assert ("condition", "e11") in by
    assert by[("condition", "e11")]["action"] == "flag_review"
    # 同日用药 21 入闭包；非同日用药 22 排除
    assert ("medication", "21") in by
    assert ("medication", "22") not in by
    # "就诊记录"授权通知；"用药记录"授权不在该事件域
    assert ("authorization", "41") in by
    assert ("authorization", "42") not in by


@pytest.mark.asyncio
async def test_patient_transferred_updates_hospital(db):
    """转院 → update 动作真实落库 + 全部授权复核 + 目标医院节点提示。"""
    affected = await propagation.execute_event(
        db, "patient.transferred", "1", {"to_hospital_id": 2})
    assert affected is not None
    updates = [a for a in affected["affected"] if a["action"] == "update"]
    assert updates and updates[0]["object"] == "patient"
    user = await db.get(User, 1)
    assert user.hospital_id == 2, "转院 update 动作必须真实落库"
    assert affected["affected_count"] == len(affected["affected"])
    # 存证链字段
    assert affected["prev_hash"] == "0" * 64
    assert len(affected["event_hash"]) == 64


@pytest.mark.asyncio
async def test_authorization_revoked_closure(db):
    """撤销授权 41 → 患者通知 + 同数据域其他授权连带（无其他 → 仅患者）。"""
    affected = await propagation.resolve(db, "authorization.revoked", "41")
    by = {(a["object"], str(a["ref"])) for a in affected}
    assert ("patient", "1") in by
    assert ("authorization", "42") not in by  # 不同数据域不连带


@pytest.mark.asyncio
async def test_product_delisted_updates_and_flags(db):
    """下架产品 → 状态 update 落库 + 已成交交易复核 + 支付通知。"""
    affected = await propagation.execute_event(db, "product.delisted", "prod-1")
    assert affected is not None
    product = await db.get(DataProduct, "prod-1")
    assert product.status == "已下架"
    objs = {(a["object"], str(a["ref"])) for a in affected["affected"]}
    assert ("transaction", "tx-1") in objs
    assert ("payment_order", "OM-TEST-1") in objs


# ---------------------------------------------------------------------------
# 存证链与安全拒绝
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_event_chain_continuous(db):
    await propagation.execute_event(db, "product.delisted", "prod-1")
    await propagation.execute_event(db, "patient.transferred", "1", {"to_hospital_id": 3})
    events = (await db.execute(select(PropagationEvent))).scalars().all()
    assert len(events) == 2
    assert propagation.verify_chain(events) is True


@pytest.mark.asyncio
async def test_unknown_event_and_missing_source(db):
    assert await propagation.resolve(db, "nope.event", "1") == []
    assert await propagation.execute_event(db, "nope.event", "1") is None
    # 源对象不存在 → 空闭包 → 拒绝执行
    assert await propagation.resolve(db, "encounter.cancelled", "999") == []
    assert await propagation.execute_event(db, "encounter.cancelled", "999") is None


@pytest.mark.asyncio
async def test_resolve_does_not_mutate(db):
    """resolve 只读：转院 resolve 后 hospital_id 不变（execute 才落库）。"""
    await propagation.resolve(db, "patient.transferred", "1", {"to_hospital_id": 5})
    assert (await db.get(User, 1)).hospital_id is None


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def client(monkeypatch, db):
    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_router_rules(client):
    resp = client.get("/api/ontology/propagation/rules")
    assert resp.status_code == 200
    rules = resp.json()
    assert {r["event_type"] for r in rules} >= {
        "encounter.cancelled", "patient.transferred",
        "authorization.revoked", "product.delisted"}


def test_router_execute_and_list(client):
    resp = client.post("/api/ontology/propagation/events",
                       json={"event_type": "product.delisted", "source_ref": "prod-1"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["affected_count"] >= 3
    assert body["status"] == "executed"

    listing = client.get("/api/ontology/propagation/events")
    assert listing.status_code == 200
    assert len(listing.json()) == 1

    detail = client.get(f"/api/ontology/propagation/events/{body['id']}")
    assert detail.status_code == 200
    assert detail.json()["event_hash"] == body["event_hash"]


def test_router_execute_unknown_event(client):
    resp = client.post("/api/ontology/propagation/events",
                       json={"event_type": "nope", "source_ref": "1"})
    assert resp.status_code == 404


def test_router_event_detail_404(client):
    assert client.get("/api/ontology/propagation/events/nope").status_code == 404
