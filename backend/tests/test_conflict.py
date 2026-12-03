"""T5 治理冲突裁定测试（app/services/conflict.py + conflicts 路由 + 双链留痕）：

验收标准（下一步提升计划 #9）：
- 检测：重复（同原文指纹）与矛盾（同患者性别冲突）可发现；幂等（重跑不重复登记）；
- 台账存证链：登记哈希 prev/event 串联可验证；
- 仲裁：keep_a/keep_b 撤下落选治理产物（status=withdrawn）；
  dismiss 仅结案不改数据；重复仲裁 409；
- 仲裁动作经传播事件链留痕（conflict.adjudicated，affected=落选产物）；
- RBAC：生产模式 member 仲裁 → 403 落越权审计；regulator → 200；
- 湖仓映射：governance_conflicts 进入 WAREHOUSE_TABLES（Ask-数链可查）。
"""

import os
import sys
from datetime import datetime

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.auth import issue_user_token  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    AccessDenialLog,
    Base,
    GovernanceConflict,
    GovernedRecord,
)
from app.services import conflict  # noqa: E402
from app.services.data_lake import engine as dl_engine  # noqa: E402
from app.services.ontology import propagation  # noqa: E402


def _rec(rid, uid, note_hash, sex, engine="rule"):
    return GovernedRecord(
        id=rid, user_id=str(uid), source_note_hash=note_hash,
        structured='{"patient": {"sex": "%s", "age": 50}, "diagnoses": ["高血压"]}' % sex,
        engine=engine, status="ready")


async def _seed(session):
    # u7：同一原文指纹两条（重复）+ 另一原文性别矛盾（女 vs 男）
    session.add(_rec("r1", 7, "h" * 64, "男"))
    session.add(_rec("r2", 7, "h" * 64, "男", engine="llm"))
    session.add(_rec("r3", 7, "i" * 64, "女"))
    session.add(_rec("r4", 8, "j" * 64, "男"))  # 无冲突用户
    await session.commit()


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(engine, class_=AsyncSession,
                                 expire_on_commit=False)()
    await _seed(session)
    yield session
    await session.close()
    await engine.dispose()


@pytest_asyncio.fixture
async def client(monkeypatch):
    """应用客户端 + 同一个内存库（get_db 与 async_session 都指向它）。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, class_=AsyncSession,
                                         expire_on_commit=False)
    async with session_factory() as session:
        await _seed(session)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.database.async_session", session_factory)
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    yield TestClient(app), session_factory
    app.dependency_overrides.clear()
    await engine.dispose()


# ---------------- 检测 ----------------

@pytest.mark.asyncio
async def test_detect_duplicate_and_contradiction(db):
    rep = await conflict.run_detection(db)
    assert rep["duplicates"] == 1
    assert rep["contradictions"] == 1
    assert rep["new_conflicts"] == 2

    rows = (await db.execute(select(GovernanceConflict)
                             .order_by(GovernanceConflict.created_at))).scalars().all()
    dup = next(c for c in rows if c.conflict_type == "duplicate")
    assert dup.subject_key == "h" * 64
    assert dup.status == "open"
    assert "2 次" in dup.detail
    # 快照含 record_id（仲裁撤下的对象）
    assert dup.payload_a_json["record_id"] == "r1"
    assert dup.payload_b_json["record_id"] == "r2"

    con = next(c for c in rows if c.conflict_type == "contradiction")
    assert con.subject_key == "user:7:sex"
    assert "男" in con.detail and "女" in con.detail


@pytest.mark.asyncio
async def test_detection_idempotent(db):
    first = await conflict.run_detection(db)
    assert first["new_conflicts"] == 2
    second = await conflict.run_detection(db)
    assert second["new_conflicts"] == 0
    assert second["duplicates"] == 1  # 草稿仍可发现，但不重复登记
    rows = (await db.execute(select(GovernanceConflict))).scalars().all()
    assert len(rows) == 2


@pytest.mark.asyncio
async def test_registration_chain_verifiable(db):
    await conflict.run_detection(db)
    rows = (await db.execute(select(GovernanceConflict))).scalars().all()
    assert conflict.verify_chain(rows) is True
    # 登记哈希覆盖行状态（sha256 链与 propagation 同款）
    assert all(c.prev_hash and c.event_hash for c in rows)


# ---------------- 仲裁 ----------------

@pytest.mark.asyncio
async def test_adjudicate_keep_a_withdraws_loser(db):
    await conflict.run_detection(db)
    dup = (await db.execute(select(GovernanceConflict).where(
        GovernanceConflict.conflict_type == "duplicate"))).scalars().one()

    res = await conflict.adjudicate(db, dup.id, "keep_a", "以最早登记为准", "regulator_001")
    assert res["status"] == "adjudicated"
    assert res["resolution"]["action"] == "keep_a"
    assert res["resolution"]["adjudication_event_id"]

    loser = await db.get(GovernedRecord, "r2")
    winner = await db.get(GovernedRecord, "r1")
    assert loser.status == "withdrawn"
    assert winner.status == "ready"

    # 仲裁动作入传播事件链（conflict.adjudicated）
    events = (await db.execute(select(propagation.PropagationEvent).where(
        propagation.PropagationEvent.event_type == "conflict.adjudicated"))).scalars().all()
    assert len(events) == 1
    assert propagation.verify_chain(events) is True
    affected = events[0].affected_json if hasattr(events[0], "affected_json") else \
        __import__("json").loads(events[0].affected)
    assert affected[0]["id"] == "r2" and affected[0]["action"] == "withdraw"

    # 撤下后重跑检测：重复不再出现（幂等 + 状态收口）
    rep = await conflict.run_detection(db)
    assert rep["duplicates"] == 0
    assert rep["new_conflicts"] == 0


@pytest.mark.asyncio
async def test_adjudicate_keep_b_and_dismiss(db):
    await conflict.run_detection(db)
    rows = (await db.execute(select(GovernanceConflict))).scalars().all()
    dup = next(c for c in rows if c.conflict_type == "duplicate")
    con = next(c for c in rows if c.conflict_type == "contradiction")

    await conflict.adjudicate(db, dup.id, "keep_b", "以最新引擎为准", "regulator_001")
    assert (await db.get(GovernedRecord, "r1")).status == "withdrawn"
    assert (await db.get(GovernedRecord, "r2")).status == "ready"

    # dismiss 仅结案，不改治理产物
    res = await conflict.adjudicate(db, con.id, "dismiss", "转人工核实", "regulator_001")
    assert res["status"] == "dismissed"
    assert (await db.get(GovernedRecord, "r3")).status == "ready"


@pytest.mark.asyncio
async def test_adjudicate_rejections(db):
    await conflict.run_detection(db)
    dup = (await db.execute(select(GovernanceConflict).where(
        GovernanceConflict.conflict_type == "duplicate"))).scalars().one()

    with pytest.raises(ValueError, match="invalid_action"):
        await conflict.adjudicate(db, dup.id, "merge", "", "x")
    await conflict.adjudicate(db, dup.id, "keep_a", "", "regulator_001")
    with pytest.raises(ValueError, match="conflict_not_open"):
        await conflict.adjudicate(db, dup.id, "dismiss", "", "regulator_001")
    with pytest.raises(ValueError, match="conflict_not_found"):
        await conflict.adjudicate(db, "no-such-id", "dismiss", "", "regulator_001")


# ---------------- 路由 + RBAC ----------------

@pytest.mark.asyncio
async def test_routes_and_rbac(client):
    tc, factory = client
    regulator = issue_user_token(2, role="regulator")
    member = issue_user_token(1, role="member")

    # member 无权检测/查看/仲裁 → 403 落越权审计
    for method, path, body in (
            ("post", "/api/governance/conflicts/detect", None),
            ("get", "/api/governance/conflicts", None),
            ("post", "/api/governance/conflicts/x/adjudicate",
             {"action": "dismiss"})):
        kwargs = {"headers": {"X-User-Token": member}}
        if body is not None:
            kwargs["json"] = body
        r = getattr(tc, method)(path, **kwargs)
        assert r.status_code == 403, (path, r.status_code)
    async with factory() as s:
        denials = (await s.execute(select(AccessDenialLog))).scalars().all()
    assert len(denials) == 3

    # regulator：检测 → 台账 → 仲裁 → 统计
    r = tc.post("/api/governance/conflicts/detect",
                headers={"X-User-Token": regulator})
    assert r.status_code == 200, r.text
    assert r.json()["new_conflicts"] == 2

    r = tc.get("/api/governance/conflicts?status=open",
               headers={"X-User-Token": regulator})
    assert r.status_code == 200 and r.json()["total"] == 2
    dup = next(i for i in r.json()["items"]
               if i["conflict_type"] == "duplicate")

    r = tc.post(f"/api/governance/conflicts/{dup['id']}/adjudicate",
                json={"action": "keep_a", "note": "以最早登记为准"},
                headers={"X-User-Token": regulator})
    assert r.status_code == 200 and r.json()["status"] == "adjudicated"

    r = tc.get("/api/governance/conflicts/stats",
               headers={"X-User-Token": regulator})
    assert r.status_code == 200
    stats = r.json()
    assert stats["by_status"] == {"adjudicated": 1, "open": 1}
    assert stats["adjudication_events"] == 1
    assert stats["chain_valid"] is True

    # 非法动作 → 409
    r = tc.post("/api/governance/conflicts/x/adjudicate",
                json={"action": "merge"}, headers={"X-User-Token": regulator})
    assert r.status_code == 409


@pytest.mark.asyncio
async def test_lake_table_registered():
    """governance_conflicts 进入湖仓目录（Ask-数链可查）。"""
    assert "governance_conflicts" in dl_engine.WAREHOUSE_TABLES
    assert "治理冲突" in dl_engine.WAREHOUSE_TABLES["governance_conflicts"]["label"]
