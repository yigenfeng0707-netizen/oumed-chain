"""P1 置信度分流测试（app/services/triage.py + routers/triage.py + 引擎置信度标注）：

验收标准（对标 docs/Agent分层决策升级计划.md P1）：
- 低置信结论 100% 进队列（阈值边界：confidence == threshold 取自动通过）；
- 队列条目含结论/置信度/时间/患者级引用（内部标识，不落姓名/原文；4 级字段加密存储）；
- 复核动作落审计（复核存证链 + 传播事件链，同一事务）；
- 阈值配置热生效（规则参数即时生效；阈值上调后已自动通过的结论回到队列）。
"""

import base64
import json
import os
import sys
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import crypto  # noqa: E402
from app.auth import issue_user_token  # noqa: E402
from app.config import settings  # noqa: E402
from app.data_classification import get_field_level  # noqa: E402
from app.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AccessDenialLog, Base, TriageItem, User  # noqa: E402
from app.services import health_engine, rule_evolution, triage  # noqa: E402
from app.services.cancer import engine as cancer_engine  # noqa: E402
from app.services.ontology import propagation  # noqa: E402

_THRESHOLD_RULE = "triage.confidence_threshold"


@pytest.fixture(autouse=True)
def _key_env(monkeypatch):
    """默认未配密钥（明文兼容）；加密用例自行 setattr + reset。"""
    monkeypatch.setattr(settings, "YIBAO_DATA_KEY", "")
    crypto.reset_key_cache()
    yield
    crypto.reset_key_cache()  # teardown 复位，保证其他测试文件不受污染


def _draft(key, confidence, subject="user_007", source="health_alert", basis="absence", **extra):
    return {"source": source, "subject_ref": subject, "hospital_id": 1,
            "conclusion_key": key, "conclusion": f"结论 {key}",
            "confidence": confidence, "basis": basis, "reason": "测试依据", **extra}


async def _items(db):
    return (await db.execute(select(TriageItem))).scalars().all()


async def _fresh_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False), engine


@pytest_asyncio.fixture
async def db():
    factory, engine = await _fresh_db()
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def client(monkeypatch):
    """应用客户端 + 内存库（生产模式，走 RBAC）；预置两家医院的患者与分流条目。"""
    factory, engine = await _fresh_db()
    async with factory() as s:
        s.add(User(id=1, name="张阿姨", age=62, gender="女", city="温州",
                   insurance_type="职工医保", employee_status="退休", hospital_id=1))
        s.add(User(id=2, name="李先生", age=45, gender="男", city="温州",
                   insurance_type="居民医保", employee_status="在职", hospital_id=2))
        s.add(User(id=3, name="王女士", age=30, gender="女", city="温州",
                   insurance_type="职工医保", employee_status="在职"))
        await s.commit()
        await triage.record(s, [_draft("med_gap:a", 0.3, subject="user_001", hospital_id=1),
                                _draft("med_gap:b", 0.4, subject="user_002", hospital_id=2),
                                _draft("annual_checkup", 0.35, subject="user_003", hospital_id=None),
                                _draft("multi_chronic", 0.9, subject="user_001", hospital_id=1,
                                       basis="presence")])

    async def override_get_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.database.async_session", factory)
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    yield TestClient(app), factory
    app.dependency_overrides.clear()
    await engine.dispose()


# ---------------------------------------------------------------------------
# 分流判定
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("confidence,threshold,expected", [
    (0.60, 0.60, "auto"), (0.6001, 0.60, "auto"), (0.5999, 0.60, "pending"),
    (0.0, 0.60, "pending"), (1.0, 0.60, "auto"), (0.35, 0.35, "auto"),
])
def test_decide_boundary(confidence, threshold, expected):
    """阈值边界：等于阈值取自动通过，低于即进队列。"""
    assert triage.decide(confidence, threshold) == expected


@pytest.mark.asyncio
async def test_every_low_confidence_conclusion_is_queued(db):
    """低于阈值的结论 100% 进队列；不低于的自动通过；阈值口径随行留痕。"""
    low = [0.01, 0.2, 0.35, 0.45, 0.59, 0.5999]
    high = [0.60, 0.75, 0.9]
    states = await triage.record(
        db, [_draft(f"low-{c}", c) for c in low] + [_draft(f"high-{c}", c) for c in high])
    assert all(states[f"low-{c}"] == "pending" for c in low)
    assert all(states[f"high-{c}"] == "auto" for c in high)

    rows = await _items(db)
    queued = [r for r in rows if r.confidence < 0.60]
    assert len(queued) == len(low) and all(r.status == "pending" for r in queued)
    assert all(r.threshold == 0.60 for r in rows)


@pytest.mark.asyncio
async def test_record_is_idempotent(db):
    """同一结论键重复出现只累计次数（同一结论仅一条在队）。"""
    await triage.record(db, [_draft("med_gap:二甲双胍", 0.35)])
    states = await triage.record(db, [_draft("med_gap:二甲双胍", 0.35)])
    rows = await _items(db)
    assert len(rows) == 1 and rows[0].occurrences == 2 and rows[0].status == "pending"
    assert rows[0].last_seen_at is not None
    assert states == {"med_gap:二甲双胍": "pending"}
    # 不同患者/不同来源的同名结论互不合并
    await triage.record(db, [_draft("med_gap:二甲双胍", 0.35, subject="user_008"),
                             _draft("med_gap:二甲双胍", 0.35, source="cancer")])
    assert len(await _items(db)) == 3


@pytest.mark.asyncio
async def test_queue_item_fields(db):
    """队列条目：结论/置信度/阈值/时间/患者级引用（内部标识）。"""
    await triage.record(db, [_draft("lung:future", 0.5, source="cancer", basis="model",
                                   conclusion="肺癌未来风险 3.1%（低）", reason="就诊序列 2 次")])
    item = triage.item_to_dict((await _items(db))[0])
    assert item["conclusion"] == "肺癌未来风险 3.1%（低）"
    assert item["confidence"] == 0.5 and item["threshold"] == 0.6
    assert item["subject_ref"] == "user_007" and item["hospital_id"] == 1
    assert item["created_at"] and item["last_seen_at"]
    assert item["basis"] == "model" and item["basis_label"] == "模型自报"
    assert item["review_hash"] is None and item["reviewer_id"] == ""


# ---------------------------------------------------------------------------
# 复核：审计双链 + 终态语义
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_review_writes_audit_chains(db):
    """复核动作落审计：复核存证链 + 传播事件链，且与状态更新同一事务。"""
    await triage.record(db, [_draft("a", 0.3), _draft("b", 0.4), _draft("c", 0.9)])
    by_key = {t.conclusion_key: t for t in await _items(db)}

    approved = await triage.review(db, by_key["a"].id, "approve", "核实他院记录后成立", "user_003")
    assert approved["status"] == "approved" and approved["event_id"]
    assert approved["reviewer_id"] == "user_003"
    assert approved["review_note"] == "核实他院记录后成立"
    assert approved["review_prev_hash"] == "0" * 64 and len(approved["review_hash"]) == 64

    rejected = await triage.review(db, by_key["b"].id, "reject", "外购药已补录", "user_003")
    assert rejected["status"] == "rejected"
    assert rejected["review_prev_hash"] == approved["review_hash"]

    events = (await db.execute(select(propagation.PropagationEvent).where(
        propagation.PropagationEvent.event_type == "triage.reviewed"))).scalars().all()
    assert len(events) == 2 and propagation.verify_chain(events) is True
    assert json.loads(events[0].payload) == {
        "action": "approve", "note": "核实他院记录后成立", "reviewer": "user_003"}
    affected = json.loads(events[0].affected)
    assert affected[0]["object"] == "triage_item" and affected[0]["applied"] is True

    assert triage.verify_chain(await _items(db)) is True
    stats = await triage.stats(db)
    assert stats["by_status"] == {"approved": 1, "rejected": 1, "auto": 1}
    assert stats["review_events"] == 2 and stats["chain_valid"] is True
    assert stats["threshold"] == 0.6 and stats["auto_rate"] == pytest.approx(1 / 3, abs=1e-4)


@pytest.mark.asyncio
async def test_review_rejections(db):
    await triage.record(db, [_draft("a", 0.3), _draft("auto-one", 0.9)])
    by_key = {t.conclusion_key: t for t in await _items(db)}
    with pytest.raises(ValueError, match="invalid_action"):
        await triage.review(db, by_key["a"].id, "defer", "", "user_003")
    with pytest.raises(ValueError, match="triage_not_found"):
        await triage.review(db, "no-such-id", "approve", "", "user_003")
    # 高置信自动通过的条目不在队列里，不可复核
    with pytest.raises(ValueError, match="triage_not_pending"):
        await triage.review(db, by_key["auto-one"].id, "approve", "", "user_003")
    await triage.review(db, by_key["a"].id, "approve", "", "user_003")
    with pytest.raises(ValueError, match="triage_not_pending"):
        await triage.review(db, by_key["a"].id, "reject", "", "user_003")
    # 被拒的复核不留半截审计
    events = (await db.execute(select(propagation.PropagationEvent).where(
        propagation.PropagationEvent.event_type == "triage.reviewed"))).scalars().all()
    assert len(events) == 1


@pytest.mark.asyncio
async def test_reviewed_conclusion_is_terminal(db):
    """复核结论对后续同名结论持续生效：不重新入队，也不因置信度变化翻案。"""
    await triage.record(db, [_draft("med_gap:x", 0.35), _draft("ok", 0.35)])
    by_key = {t.conclusion_key: t for t in await _items(db)}
    await triage.review(db, by_key["med_gap:x"].id, "reject", "", "user_003")
    await triage.review(db, by_key["ok"].id, "approve", "", "user_003")

    states = await triage.record(db, [_draft("med_gap:x", 0.10), _draft("ok", 0.10)])
    assert states == {"med_gap:x": "rejected", "ok": "approved"}
    states = await triage.record(db, [_draft("med_gap:x", 0.99)])
    assert states["med_gap:x"] == "rejected"
    rows = {t.conclusion_key: t for t in await _items(db)}
    assert rows["med_gap:x"].occurrences == 3 and rows["ok"].occurrences == 2


# ---------------------------------------------------------------------------
# 阈值热生效
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_threshold_takes_effect_immediately(db):
    """规则参数传入即生效；阈值上调后已自动通过的结论回到队列。"""
    assert (await triage.record(db, [_draft("k", 0.70)]))["k"] == "auto"
    raised = {_THRESHOLD_RULE: {"threshold": 0.80}}
    assert (await triage.record(db, [_draft("k", 0.70)], rules=raised))["k"] == "pending"
    row = (await _items(db))[0]
    assert row.status == "pending" and row.threshold == 0.80 and row.occurrences == 2
    # 阈值回调低也不自动放行待复核条目——离开队列须经人工复核
    lowered = {_THRESHOLD_RULE: {"threshold": 0.50}}
    assert (await triage.record(db, [_draft("k", 0.70)], rules=lowered))["k"] == "pending"


# ---------------------------------------------------------------------------
# 引擎置信度标注
# ---------------------------------------------------------------------------

def _profile(name="张阿姨", age=62, chronic=None, meds=None, visit_6m=3):
    return {"found": True, "user_id": 1, "name": name, "age": age,
            "chronic_diseases": chronic or [], "medications": meds or [],
            "visit_count_6m": visit_6m, "recent_visits": visit_6m}


def test_health_alerts_carry_calibrated_confidence():
    """规则预警逐条带 confidence/basis/reason：在场证据高、数据缺失低。"""
    stale = (datetime.now(UTC) - timedelta(days=120)).isoformat()
    profile = _profile(chronic=["糖尿病", "高血压"], visit_6m=0, meds=[
        {"name": "二甲双胍", "is_chronic": True, "date": stale}])
    alerts = health_engine.scan_proactive_alerts(profile)
    assert alerts
    for a in alerts:
        assert a["triage_key"] and 0.0 < a["confidence"] < 1.0
        assert a["basis"] in triage.BASES and a["confidence_reason"]
    by_key = {a["triage_key"]: a for a in alerts}
    assert by_key["multi_chronic"]["basis"] == "presence"
    assert by_key["multi_chronic"]["confidence"] == 0.90
    assert by_key["followup_missing"]["basis"] == "absence"
    assert by_key["followup_missing"]["confidence"] == 0.35
    assert by_key["med_gap:二甲双胍"]["confidence"] == 0.35
    # 缺席类结论全部进队列，在场证据类全部自动通过
    for a in alerts:
        expected = "pending" if a["basis"] == "absence" else "auto"
        assert triage.decide(a["confidence"], 0.60) == expected, a["triage_key"]


def test_drug_interaction_confidence_discounted():
    profile = _profile(meds=[
        {"name": "阿司匹林", "is_chronic": True, "date": "2026-06-01"},
        {"name": "华法林", "is_chronic": True, "date": "2026-06-01"},
    ])
    alerts = health_engine.scan_proactive_alerts(profile)
    warning = next(a for a in alerts if a["triage_key"].startswith("drug_interaction:"))
    # 两药均在记录但未校验同期服用：低于在场证据基准，仍属可自动通过
    assert warning["confidence"] == 0.75 and "同期" in warning["confidence_reason"]


def test_drafts_use_title_not_patient_description():
    """台账结论取标题（不含姓名），不取带姓名的 description——与 governed_records 同口径。"""
    alerts = health_engine.scan_proactive_alerts(_profile(chronic=["糖尿病", "高血压"]))
    assert any("张阿姨" in a.get("description", "") for a in alerts)
    drafts = triage.drafts_from_health_alerts(alerts, subject_ref="user_001", hospital_id=3)
    assert drafts
    assert all("张阿姨" not in d["conclusion"] for d in drafts)
    assert all(d["source"] == "health_alert" and d["subject_ref"] == "user_001"
               and d["hospital_id"] == 3 for d in drafts)


def test_unannotated_alerts_are_not_triaged():
    """EEG 预警、档案完整性提醒没有置信度标注，不入分流台账。"""
    alerts = [{"level": "high", "title": "脑电异常", "source": "eeg"},
              {"level": "low", "title": "健康档案待补充", "source": "body"}]
    assert triage.drafts_from_health_alerts(alerts, subject_ref="user_001") == []


def test_cancer_cohort_fallback_is_population_baseline():
    """未加载真模型时的队列占比是人群基线：置信最低，且不归属任何患者。"""
    report = cancer_engine._cohort_fallback_report({"age": 62})
    assert all(r["basis"] == "population_baseline" and r["confidence"] == 0.20
               for r in report["risks"]["concurrent"])
    drafts = triage.drafts_from_cancer(report, subject_ref="user_001", hospital_id=2)
    assert len(drafts) == 1  # 每个时相只取首位风险；回退报告无「未来」时相
    top = report["risks"]["concurrent"][0]
    assert drafts[0]["conclusion_key"] == f"baseline:{top['cancer']}"
    assert drafts[0]["subject_ref"] == "" and drafts[0]["hospital_id"] is None
    assert "人群基线" in drafts[0]["conclusion"]


def test_cancer_model_confidence_signals():
    """真模型结论按就诊序列支撑度与年龄推断偏差折算。"""
    scores = {"concurrent": {"Lung cancer": 0.12}, "future": {"Lung cancer": 0.31}}
    strong = cancer_engine._build_report(
        engine="oncoformer", mode="ehr_only", source="synthetic_visits",
        raw={"scores": scores, "n_visits": 10, "pred_age": 61.0}, profile={"age": 62},
        note="")
    assert strong["top_risk"]["confidence"] == 0.80 and strong["top_risk"]["basis"] == "model"
    weak = cancer_engine._build_report(
        engine="oncoformer", mode="ehr_only", source="synthetic_visits",
        raw={"scores": scores, "n_visits": 2, "pred_age": 40.0}, profile={"age": 62},
        note="")
    assert weak["top_risk"]["confidence"] == 0.35  # 序列不足 -0.15，年龄偏差 >10 岁 -0.30
    assert "偏差" in weak["top_risk"]["confidence_reason"]
    assert triage.decide(strong["top_risk"]["confidence"], 0.60) == "auto"
    assert triage.decide(weak["top_risk"]["confidence"], 0.60) == "pending"
    drafts = triage.drafts_from_cancer(weak, subject_ref="user_001", hospital_id=1)
    assert {d["conclusion_key"] for d in drafts} == {"Lung cancer:concurrent", "Lung cancer:future"}
    assert all(d["subject_ref"] == "user_001" and d["hospital_id"] == 1 for d in drafts)


# ---------------------------------------------------------------------------
# 存储加密与分级台账
# ---------------------------------------------------------------------------

def test_triage_conclusion_fields_are_level_4_and_encrypted_in_ledger():
    """结论类字段按管理办法判级规则 2 定为 4 级并登记已加密（台账硬校验据此执行）。"""
    for field in ("conclusion_key", "conclusion", "reason", "review_note"):
        assert get_field_level("triage_items", field) == 4, field
    for field in ("confidence", "threshold", "basis", "status", "subject_ref"):
        assert get_field_level("triage_items", field) == 1, field


@pytest.mark.asyncio
async def test_conclusion_fields_encrypted_at_rest(db):
    """配置数据密钥后：落库为密文、读取透明、确定性结论键仍可等值去重。"""
    settings.YIBAO_DATA_KEY = base64.b64encode(b"k" * 32).decode()
    crypto.reset_key_cache()
    try:
        await triage.record(db, [_draft("lung:future", 0.5, source="cancer",
                                       conclusion="肺癌未来风险 3.1%", reason="就诊序列 2 次")])
        await triage.review(db, (await _items(db))[0].id, "approve", "复核通过", "user_003")
        raw = (await db.execute(text(
            "SELECT conclusion_key, conclusion, reason, review_note FROM triage_items"
        ))).one()
        for stored, plain in zip(raw, ("lung:future", "肺癌未来风险 3.1%", "就诊序列 2 次", "复核通过")):
            assert stored.startswith("enc1:") and plain not in stored
        row = (await _items(db))[0]
        assert (row.conclusion_key, row.conclusion, row.reason, row.review_note) == (
            "lung:future", "肺癌未来风险 3.1%", "就诊序列 2 次", "复核通过")
        # 幂等去重依赖 conclusion_key 等值查找（确定性加密）
        await triage.record(db, [_draft("lung:future", 0.5, source="cancer",
                                       conclusion="肺癌未来风险 3.1%")])
        rows = await _items(db)
        assert len(rows) == 1 and rows[0].occurrences == 2
    finally:
        settings.YIBAO_DATA_KEY = ""
        crypto.reset_key_cache()


# ---------------------------------------------------------------------------
# 路由 + RBAC + 租户 scope
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_routes_and_rbac(client):
    tc, factory = client
    regulator = issue_user_token(9, role="regulator")
    member = issue_user_token(1, role="member")

    for method, path, body in (("get", "/api/governance/triage", None),
                               ("get", "/api/governance/triage/stats", None),
                               ("post", "/api/governance/triage/x/review", {"action": "approve"})):
        kwargs = {"headers": {"X-User-Token": member}}
        if body is not None:
            kwargs["json"] = body
        assert getattr(tc, method)(path, **kwargs).status_code == 403, path
    async with factory() as s:
        assert len((await s.execute(select(AccessDenialLog))).scalars().all()) == 3

    # 默认只列待复核队列
    r = tc.get("/api/governance/triage", headers={"X-User-Token": regulator})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 3 and {i["conclusion_key"] for i in body["items"]} == {
        "med_gap:a", "med_gap:b", "annual_checkup"}
    assert all(i["confidence"] < 0.6 for i in body["items"])
    # status=all 列全部；非法 status → 422
    assert tc.get("/api/governance/triage?status=all",
                  headers={"X-User-Token": regulator}).json()["total"] == 4
    assert tc.get("/api/governance/triage?status=bogus",
                  headers={"X-User-Token": regulator}).status_code == 422

    stats = tc.get("/api/governance/triage/stats", headers={"X-User-Token": regulator}).json()
    assert stats["by_status"] == {"auto": 1, "pending": 3} and stats["threshold"] == 0.6

    target = next(i for i in body["items"] if i["conclusion_key"] == "med_gap:a")
    r = tc.post(f"/api/governance/triage/{target['id']}/review",
                json={"action": "approve", "note": "核实成立"},
                headers={"X-User-Token": regulator})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert tc.post(f"/api/governance/triage/{target['id']}/review", json={"action": "reject"},
                   headers={"X-User-Token": regulator}).status_code == 409
    assert tc.post("/api/governance/triage/nope/review", json={"action": "approve"},
                   headers={"X-User-Token": regulator}).status_code == 404
    # 跨请求（各自独立会话）连续复核第二条：复核链按库中时间取前驱并正确串联
    second = next(i for i in body["items"] if i["conclusion_key"] == "med_gap:b")
    r = tc.post(f"/api/governance/triage/{second['id']}/review", json={"action": "reject"},
                headers={"X-User-Token": regulator})
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    stats = tc.get("/api/governance/triage/stats", headers={"X-User-Token": regulator}).json()
    assert stats["review_events"] == 2 and stats["chain_valid"] is True
    assert stats["by_status"] == {"auto": 1, "approved": 1, "rejected": 1, "pending": 1}


@pytest.mark.asyncio
async def test_hospital_roles_scoped_to_own_patients(client):
    """医师/院管只见本院患者的结论，也不能复核他院条目；未绑定租户 403。"""
    tc, _factory = client
    doctor_h1 = issue_user_token(11, role="doctor", hospital_id=1)
    admin_h2 = issue_user_token(12, role="hospital_admin", hospital_id=2)
    unbound = issue_user_token(13, role="doctor")

    r = tc.get("/api/governance/triage", headers={"X-User-Token": doctor_h1})
    assert r.status_code == 200 and r.json()["scope_hospital_id"] == 1
    assert [i["conclusion_key"] for i in r.json()["items"]] == ["med_gap:a"]
    r = tc.get("/api/governance/triage?status=all", headers={"X-User-Token": admin_h2})
    assert [i["conclusion_key"] for i in r.json()["items"]] == ["med_gap:b"]

    other_item = tc.get("/api/governance/triage", headers={"X-User-Token": admin_h2}).json()["items"][0]
    assert tc.post(f"/api/governance/triage/{other_item['id']}/review", json={"action": "approve"},
                   headers={"X-User-Token": doctor_h1}).status_code == 403
    # 平台级结论（无租户归属）不在医师的复核范围内
    baseline = tc.get("/api/governance/triage?status=all",
                      headers={"X-User-Token": issue_user_token(9, role="regulator")}).json()["items"]
    pop = next(i for i in baseline if i["conclusion_key"] == "annual_checkup")
    assert tc.post(f"/api/governance/triage/{pop['id']}/review", json={"action": "approve"},
                   headers={"X-User-Token": doctor_h1}).status_code == 403

    for path in ("/api/governance/triage", "/api/governance/triage/stats"):
        assert tc.get(path, headers={"X-User-Token": unbound}).status_code == 403
    # 本院条目可复核
    own = tc.get("/api/governance/triage", headers={"X-User-Token": doctor_h1}).json()["items"][0]
    assert tc.post(f"/api/governance/triage/{own['id']}/review", json={"action": "reject"},
                   headers={"X-User-Token": doctor_h1}).status_code == 200


@pytest.mark.asyncio
async def test_alerts_and_prediction_feed_the_queue(client):
    """健康预警与泛癌预测端点把结论写入分流台账，并把分流状态回注响应。"""
    tc, factory = client
    member = issue_user_token(1, role="member")  # 生产模式下用户作用域端点需匹配 token
    # user_001：无就诊无慢病 → 年度体检提醒（缺席类，低置信）
    r = tc.get("/api/health/user_001/alerts", headers={"X-User-Token": member})
    assert r.status_code == 200, r.text
    alerts = r.json()
    rule_alerts = [a for a in alerts if a.get("triage_key")]
    assert rule_alerts and all("triage_status" in a for a in rule_alerts)
    # 主动推送只含 high/medium：low 级的年度体检提醒不进主动推送，也不经该端点入台账
    proactive = tc.get("/api/health/user_001/proactive-alerts",
                       headers={"X-User-Token": member}).json()["alerts"]
    assert not any(a.get("triage_key") == "annual_checkup" for a in proactive)
    async with factory() as s:
        by_key = {t.conclusion_key: t
                  for t in (await s.execute(select(TriageItem))).scalars().all()
                  if t.source == "health_alert" and t.subject_ref == "user_001"}
    assert all(a["triage_key"] in by_key for a in rule_alerts)
    assert all(by_key[a["triage_key"]].status == a["triage_status"] for a in rule_alerts)

    r = tc.post("/api/cancer/user_001/predict", json={}, headers={"X-User-Token": member})
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["triage"]  # {结论键: 分流状态}
    key = next(iter(report["triage"]))
    assert report["triage"][key] == "pending"  # 队列回退=人群基线，置信 0.20
    async with factory() as s:
        cancer = [t for t in (await s.execute(select(TriageItem))).scalars().all()
                  if t.source == "cancer"]
    assert len(cancer) == 1 and cancer[0].conclusion_key == key
    assert cancer[0].subject_ref == "" and cancer[0].confidence == 0.20


@pytest.mark.asyncio
async def test_commissioner_console_shows_review_queue(client):
    tc, _factory = client
    body = tc.get("/api/admin/commissioner/overview",
                  headers={"X-User-Token": issue_user_token(9, role="regulator")}).json()
    assert body["triage"]["by_status"] == {"auto": 1, "pending": 3}
    assert body["triage"]["threshold"] == 0.6
    assert len(body["triage"]["queue"]) == 3
    assert {r["key"] for r in body["rules"]["items"]} == set(rule_evolution.RULE_CATALOG)
    assert body["rules"]["overrides_active"] == 0


@pytest.mark.asyncio
async def test_admin_console_token_can_review(client):
    """管理后台用 X-Admin-Token（超管）：治理面板的看队列 / 复核 / 一屏汇总都走得通。"""
    from app.routers.admin import _admin_credentials, _issue_admin_token

    tc, _factory = client
    username, _ = _admin_credentials()
    headers = {"X-Admin-Token": _issue_admin_token(username)}
    queue = tc.get("/api/governance/triage", headers=headers)
    assert queue.status_code == 200 and queue.json()["total"] == 3
    target = queue.json()["items"][0]
    r = tc.post(f"/api/governance/triage/{target['id']}/review",
                json={"action": "approve", "note": "超管复核"}, headers=headers)
    assert r.status_code == 200 and r.json()["reviewer_id"] == "super_admin"
    overview = tc.get("/api/admin/commissioner/overview", headers=headers).json()
    assert overview["triage"]["by_status"] == {"auto": 1, "approved": 1, "pending": 2}
    assert overview["rules"]["overrides_active"] == 0
