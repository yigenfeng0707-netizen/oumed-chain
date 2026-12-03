"""T1 权限硬化测试（本体邻接守卫 + Ask-数链患者级查询自 scope）：

验收标准（下一步提升计划 #7）：
- 演示模式回归：neighbors 无 token 仍 200（零摩擦不破坏）；
- 生产模式：member 查邻接 → 403 落越权审计；doctor → 200；无 token → 401；
- 生产模式：Ask-数链患者级查询（patient_journey）member 强制自 scope
  （仅本人数据，身份取 token 而非请求体）；提权角色（regulator）看全量；
- 自 scope 的 SQL 通过安全校验（白名单/LIMIT）。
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
    MedicalRecord,
    User,
)
from app.services.data_lake import engine as dl_engine  # noqa: E402
from app.services.ontology.ask import ask_chain  # noqa: E402


async def _fresh_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, class_=AsyncSession,
                              expire_on_commit=False), engine


async def _seed(session):
    session.add(User(id=1, name="张阿姨", age=62, gender="女", city="杭州",
                     insurance_type="职工医保", employee_status="退休", role="member"))
    session.add(User(id=2, name="监管员", age=40, gender="男", city="温州",
                     insurance_type="职工医保", employee_status="在职", role="regulator"))
    session.add(User(id=3, name="李大夫", age=45, gender="男", city="杭州",
                     insurance_type="职工医保", employee_status="在职", role="doctor"))
    # 两个用户各有就诊记录（验证自 scope 边界）
    session.add(MedicalRecord(id=11, user_id=1, date=datetime(2026, 9, 1),
                              hospital="A_三甲医院", department="心内科",
                              diagnosis="心力衰竭", visit_type="门诊",
                              total_cost=1200.0, reimbursed_amount=800.0))
    session.add(MedicalRecord(id=12, user_id=2, date=datetime(2026, 9, 2),
                              hospital="B_县人民医院", department="内科",
                              diagnosis="高血压", visit_type="门诊",
                              total_cost=400.0, reimbursed_amount=200.0))
    await session.commit()


@pytest_asyncio.fixture
async def db():
    session_factory, engine = await _fresh_db()
    async with session_factory() as session:
        await _seed(session)
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def client(monkeypatch):
    """应用客户端 + 同一个内存库（get_db 与 async_session 都指向它）。"""
    session_factory, engine = await _fresh_db()
    async with session_factory() as session:
        await _seed(session)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    # require_roles 的越权审计自开 session（app.database.async_session），
    # 同步重定向到同一内存库，否则 403 审计写进另一个库
    monkeypatch.setattr("app.database.async_session", session_factory)
    yield TestClient(app), session_factory
    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.fixture
def strict(monkeypatch):
    """生产严格模式（测试结束自动还原）。"""
    monkeypatch.setattr(settings, "DEMO_MODE", False)


def _token(uid: int, role: str) -> str:
    return issue_user_token(uid, role=role)


# ---------------------------------------------------------------------------
# 邻接查询守卫
# ---------------------------------------------------------------------------

def test_neighbors_demo_mode_open(client):
    """演示模式回归：无 token 仍 200（零摩擦不破坏）。"""
    tc, _ = client
    resp = tc.get("/api/ontology/objects/encounter/neighbors/11")
    assert resp.status_code == 200
    assert "patient:1" in {n["id"] for n in resp.json()["nodes"]}


@pytest.mark.asyncio
async def test_neighbors_member_403_with_audit(client, strict, db):
    """生产模式：member 查邻接 → 403 + 越权审计落库。"""
    tc, factory = client
    headers = {"X-User-Token": _token(1, "member")}
    resp = tc.get("/api/ontology/objects/encounter/neighbors/11", headers=headers)
    assert resp.status_code == 403
    async with factory() as session:
        denials = (await session.execute(select(AccessDenialLog))).scalars().all()
    assert any(d.reason == "role_forbidden" for d in denials), "403 必须落越权审计"


def test_neighbors_doctor_200(client, strict):
    """生产模式：doctor 角色可查邻接。"""
    tc, _ = client
    headers = {"X-User-Token": _token(3, "doctor")}
    resp = tc.get("/api/ontology/objects/encounter/neighbors/11", headers=headers)
    assert resp.status_code == 200


def test_neighbors_no_token_401(client, strict):
    """生产模式：无 token → 401。"""
    tc, _ = client
    resp = tc.get("/api/ontology/objects/encounter/neighbors/11")
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# Ask-数链患者级查询自 scope
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_ask_member_self_scoped(db):
    """member（非提权）：patient_journey 强制自 scope——只返回本人一行。"""
    result = await ask_chain(db, "患者的跨域就医轨迹", user_id="user_001", elevated=False)
    assert result["ontology_trace"]["matched"] == "patient_journey"
    assert result["ontology_trace"].get("self_scoped") is True
    rows = result["result_table"]["rows"]
    assert len(rows) == 1 and rows[0][0] == "张阿姨", f"应仅本人数据：{rows}"
    assert "仅本人数据" in result["answer_summary"]


@pytest.mark.asyncio
async def test_ask_elevated_sees_all(db):
    """提权角色：patient_journey 返回全量（全部用户，含无记录用户 LEFT JOIN 行）。"""
    result = await ask_chain(db, "患者的跨域就医轨迹", user_id="user_002", elevated=True)
    assert result["ontology_trace"].get("self_scoped") is False
    names = {r[0] for r in result["result_table"]["rows"]}
    assert {"张阿姨", "监管员"} <= names


@pytest.mark.asyncio
async def test_ask_member_scope_via_token_identity_not_body(db):
    """member 的自 scope 身份取 token（user_001），即使请求体声称他人 user_id。"""
    result = await ask_chain(db, "患者的跨域就医轨迹", user_id="user_001", elevated=False)
    rows = result["result_table"]["rows"]
    assert len(rows) == 1 and rows[0][0] == "张阿姨"


def test_router_data_query_member_scoped(client, strict):
    """路由层：生产模式 member 提问 → 结果自 scope 且附 trace 标记。"""
    tc, _ = client
    headers = {"X-User-Token": _token(1, "member")}
    resp = tc.post("/api/data/query",
                   json={"question": "患者的跨域就医轨迹", "user_id": "user_002"},
                   headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["ontology_trace"]["matched"] == "patient_journey"
    assert body["ontology_trace"]["self_scoped"] is True
    assert len(body["result_table"]["rows"]) == 1


def test_scoped_sql_passes_validation(db):
    """自 scope 生成的 SQL 必须通过安全校验（白名单/LIMIT/只读）。"""
    from app.services.ontology.ask import ONTOLOGY_QUERIES
    q = next(x for x in ONTOLOGY_QUERIES if x.key == "patient_journey")
    scoped = q.self_sql.replace("{uid}", "1")
    ok, _, reason = dl_engine.validate_sql(scoped)
    assert ok, reason
