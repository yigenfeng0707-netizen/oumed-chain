"""WP3 变更传播图驱动化与动作目录测试（Spec §4.6 / §5.2 / §5.3，TODO T3.12–T3.17）。

覆盖：
- 规则目录（10 条）：源对象合法、relations 存在于 CDM_RELATIONS（无已删边）、
  与源对象直接相连、actions ⊆ ACTIONS、EVENT_SOURCE_OBJECT 全覆盖；
- 动作目录 3 项与字段；
- `execute_event` 规范 `source_object`（product→data_product、cohort→cohort_resident 等），
  动态注册 resolver 事件沿用旧 `prefix:ref` 且不被 CDM 校验拦截；
- dry-run 零写入（resolve 不改业务表、不写事件）；
- 4 条 HPCV 新规则（screening.positive / endoscopy.graded / label.certified /
  treatment.completed）夹具用例：源存在 → 受影响非空 → 入链 → 验链通过；
  源不存在/受影响为空 → None/404 且不写事件；
- 验链：排序键 `(seq if seq is not None else -1, created_at, id)`、篡改/删中间事件
  的 broken_at 定位、同 created_at 按 seq、无 seq 旧事件与 seq=1 混排不误报、
  `verify_chain() -> bool` 保持；
- 路由：rules 扩展字段、/actions、/events/verify、/events（新规则规范 source_object、
  非法/空受影响 404）。

说明：夹具数据只存在于测试内存库，不写本地/线上演示库。
"""

import hashlib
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
    FederatedNode,
    HpcvCohortRecord,
    HpcvConsent,
    HpcvEndoscopy,
    HpcvFollowUp,
    HpcvLabel,
    HpcvResident,
    HpcvScreeningVisit,
    HpcvTreatment,
    MedicalRecord,
    MedicationRecord,
    PaymentOrder,
    PropagationEvent,
    User,
)
from app.services.ontology import propagation  # noqa: E402
from app.services.ontology.relations import CDM_RELATIONS, relation_keys  # noqa: E402
from app.services.ontology.schema import CDM_OBJECTS  # noqa: E402

REMOVED_RELATIONS = (
    "screening_endoscopy", "screening_followup",
    "treatment_retest_screening", "condition_term", "medication_term",
)
FIXED_TS = datetime(2026, 9, 1, 10, 30, 0)


async def _fresh_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return factory, engine


async def _seed(session: AsyncSession) -> None:
    """最小夹具：患者域（传播 1–4）+ HPCV 队列（传播 5–10）。"""
    session.add(User(id=1, name="张阿姨", age=62, gender="女", city="杭州",
                     insurance_type="职工医保", employee_status="退休",
                     hospital_id=None))
    session.add(MedicalRecord(id=11, user_id=1, date=FIXED_TS,
                              hospital="A_三甲医院", department="心内科",
                              diagnosis="心力衰竭", visit_type="门诊",
                              total_cost=1200.0, reimbursed_amount=800.0))
    session.add(MedicationRecord(id=21, user_id=1,
                                 date=datetime(2026, 9, 1, 11, 0),
                                 medication_name="呋塞米", category="利尿剂",
                                 quantity=3, unit_price=12.5, is_chronic=True))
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
    session.add(DataProduct(id="prod-1", name="心衰队列", provider="A_三甲医院",
                            data_type="数据集", price=120000, status="在售"))
    session.add(DataTransaction(id="tx-1", product_id="prod-1", product_name="心衰队列",
                                buyer="研究机构", amount=120000, status="已成交"))
    session.add(PaymentOrder(order_no="OM-TEST-1", kind="marketplace", ref_id="tx-1",
                             subject="心衰队列", amount_cents=12000000, status="paid"))
    session.add(FederatedNode(id="node-2", name="目标医院节点", hospital_id=2,
                              token_hash="b" * 64, status="online"))

    # ---- HPCV 队列夹具 ----
    session.add(HpcvResident(id="HPCV000001", age=62, gender="女",
                             community_code="C01", age_group="60-64"))
    session.add(HpcvCohortRecord(id="HPCV000001", age_group="60-64",
                                 gender="女", district_code="D01",
                                 community_code="C01"))
    session.add(HpcvScreeningVisit(id="S1", resident_id="HPCV000001",
                                   batch_id="B1", org_code="O1",
                                   register_channel="门诊", test_method="C13"))
    session.add(HpcvEndoscopy(id="E1", resident_id="HPCV000001",
                              referral_no="REF-001", visit_time="2026-02-03",
                              endo_class="E3"))
    session.add(HpcvEndoscopy(id="E2", resident_id="HPCV000001",
                              referral_no="", visit_time="2026-02-04",
                              endo_class="E1"))
    session.add(HpcvFollowUp(id="F1", resident_id="HPCV000001",
                             referral_no="REF-001"))
    session.add(HpcvLabel(id="L1", resident_id="HPCV000001",
                          label_type="内镜分级", status="prelabel"))
    session.add(HpcvLabel(id="L2", resident_id="HPCV000001",
                          label_type="感染状态", status="prelabel"))
    session.add(HpcvTreatment(id="T1", resident_id="HPCV000001"))
    session.add(HpcvConsent(id=1, resident_id="HPCV000001",
                            consent_type="datause", granted=True))

    # 空受影响夹具：有内镜源对象但无标注/无随访桥键
    session.add(HpcvResident(id="HPCV000099", age=45, gender="男",
                             community_code="C09", age_group="45-49"))
    session.add(HpcvEndoscopy(id="E-EMPTY", resident_id="HPCV000099",
                              referral_no="", visit_time="2026-02-06",
                              endo_class="E2"))
    await session.commit()


@pytest_asyncio.fixture
async def db():
    factory, engine = await _fresh_db()
    async with factory() as session:
        await _seed(session)
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def client(db):
    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# T3.12 规则目录与动作目录
# ---------------------------------------------------------------------------

def test_rules_catalog_complete():
    rules = propagation.rules_catalog()
    assert len(rules) == len(propagation.PROPAGATION_RULES) >= 10
    catalog_keys = {r["event_type"] for r in rules}
    assert catalog_keys == set(propagation.EVENT_SOURCE_OBJECT)
    assert catalog_keys >= {
        "encounter.cancelled", "patient.transferred", "authorization.revoked",
        "product.delisted", "cohort.merged", "cohort.consent_withdrawn",
        "screening.positive", "endoscopy.graded", "label.certified",
        "treatment.completed",
    }
    rel_keys = set(relation_keys())
    rel_by_key = {r.key: r for r in CDM_RELATIONS}
    assert not (set(REMOVED_RELATIONS) & rel_keys), "已删除关系不得回归"

    for r in rules:
        assert r["source_object"] in CDM_OBJECTS
        assert propagation.EVENT_SOURCE_OBJECT[r["event_type"]] == r["source_object"]
        assert isinstance(r["relations"], list) and isinstance(r["actions"], list)
        for k in r["relations"]:
            assert k in rel_keys, f"{r['event_type']} 引用了未定义关系 {k}"
            assert k not in REMOVED_RELATIONS
        if r["relations"]:
            assert any(
                rel_by_key[k].source == r["source_object"]
                or rel_by_key[k].target == r["source_object"]
                for k in r["relations"]
            ), f"{r['event_type']} 的关系不与源对象直接相连"
        for a in r["actions"]:
            assert a in propagation.ACTION_KEYS, f"{r['event_type']} 引用未定义动作 {a}"

    # 新规则 7–10 仅允许 flag_review/notify
    new_rules = {r["event_type"]: r for r in rules
                 if r["event_type"] in ("screening.positive", "endoscopy.graded",
                                        "label.certified", "treatment.completed")}
    assert len(new_rules) == 4
    for r in new_rules.values():
        assert set(r["actions"]) <= {"flag_review", "notify"}


def test_actions_catalog():
    actions = propagation.actions_catalog()
    assert len(actions) == 3
    by_key = {a["key"]: a for a in actions}
    assert set(by_key) == {"update", "flag_review", "notify"}
    for key, item in by_key.items():
        assert item["label"] and item["description"]
        assert isinstance(item["requires_review"], bool)
    assert by_key["flag_review"]["requires_review"] is True
    assert by_key["update"]["requires_review"] is False
    assert by_key["notify"]["requires_review"] is False
    assert all(isinstance(a, propagation.ActionSpec) for a in propagation.ACTIONS)


def test_event_source_object_mapping():
    assert len(propagation.EVENT_SOURCE_OBJECT) == 10
    assert all(v in CDM_OBJECTS for v in propagation.EVENT_SOURCE_OBJECT.values())
    assert propagation.EVENT_SOURCE_OBJECT["product.delisted"] == "data_product"
    assert propagation.EVENT_SOURCE_OBJECT["cohort.merged"] == "cohort_resident"
    assert propagation.EVENT_SOURCE_OBJECT["cohort.consent_withdrawn"] == "cohort_resident"


# ---------------------------------------------------------------------------
# T3.13 目录事件规范 source_object + 动态 resolver 兼容
# ---------------------------------------------------------------------------

CATALOG_CASES = [
    ("encounter.cancelled", "11", "encounter:11", None),
    ("patient.transferred", "1", "patient:1", {"to_hospital_id": 2}),
    ("authorization.revoked", "41", "authorization:41", None),
    ("product.delisted", "prod-1", "data_product:prod-1", None),
    ("cohort.merged", "HPCV000001", "cohort_resident:HPCV000001", None),
    ("cohort.consent_withdrawn", "1", "cohort_resident:1", None),
    ("screening.positive", "S1", "screening_visit:S1", None),
    ("endoscopy.graded", "E1", "endoscopy_exam:E1", None),
    ("label.certified", "L1", "cohort_label:L1", None),
    ("treatment.completed", "T1", "eradication_treatment:T1", None),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("event_type,source_ref,expected_source,payload", CATALOG_CASES)
async def test_catalog_events_source_object_canonical(
        db, event_type, source_ref, expected_source, payload):
    result = await propagation.execute_event(db, event_type, source_ref, payload)
    assert result is not None, f"{event_type} 应可执行（夹具源对象存在）"
    assert result["source_object"] == expected_source
    assert result["source_object"].split(":", 1)[0] in CDM_OBJECTS
    assert result["source_cdm"] is True
    assert result["affected_count"] == len(result["affected"]) >= 1
    # 事件持久化且链连续
    rows = (await db.execute(
        select(PropagationEvent).where(PropagationEvent.event_type == event_type))).scalars().all()
    assert len(rows) == 1
    assert rows[0].source_object == expected_source
    assert propagation.verify_chain(rows) is True


@pytest.mark.asyncio
async def test_dynamic_resolver_event_not_blocked_by_cdm(db, monkeypatch):
    """动态注册 resolver 事件（conflict/triage/rule 等）不因 CDM 断言被打断。"""
    stub_key = "conflict.adjudicated"
    calls: list[tuple[str, bool]] = []

    async def _stub(db_, ref, payload, apply):
        calls.append((str(ref), bool(apply)))
        return [propagation._affected("patient", 1, "notify", "动态事件兼容")]

    monkeypatch.setitem(propagation._RESOLVERS, stub_key, _stub)
    result = await propagation.execute_event(db, stub_key, "conf-123",
                                             {"action": "keep_a"})
    assert result is not None
    assert result["source_object"] == "conflict:conf-123"
    assert result["source_cdm"] is False
    # 先 dry-run 再 apply
    assert calls == [("conf-123", False), ("conf-123", True)]
    assert propagation.verify_chain([
        (await db.execute(select(PropagationEvent))).scalars().one()]) is True


@pytest.mark.asyncio
async def test_registered_dynamic_resolvers_present(db):
    # 既有模块在导入时向 propagation._RESOLVERS 注册动态 resolver
    from app.services import conflict, rule_evolution, triage  # noqa: F401

    for key in ("conflict.adjudicated", "triage.reviewed",
                "rule.activated", "rule.retired", "rule.rejected"):
        assert key in propagation._RESOLVERS, f"动态 resolver 缺失：{key}"
        assert key not in propagation.EVENT_SOURCE_OBJECT


@pytest.mark.asyncio
async def test_legacy_event_read_keeps_old_prefix(db):
    """历史上 product:/cohort: 前缀事件读取不报错、不被改写。"""
    db.add(PropagationEvent(
        id="legacy-1", event_type="product.delisted",
        source_object="product:prod-1", payload="{}", affected="[]",
        affected_count=0, status="executed",
        prev_hash="0" * 64, event_hash="a" * 64, seq=1,
        created_at=datetime(2026, 1, 1, 0, 0, 0),
    ))
    await db.commit()
    row = await db.get(PropagationEvent, "legacy-1")
    payload = propagation.event_to_dict(row)
    assert payload["source_object"] == "product:prod-1"
    assert payload["source_cdm"] is False
    assert payload["event_type"] == "product.delisted"


# ---------------------------------------------------------------------------
# T3.14 dry-run 零写入
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_resolve_is_pure_dry_run(db):
    before_events = len((await db.execute(select(PropagationEvent))).scalars().all())
    before_user = (await db.get(User, 1)).hospital_id
    before_product = (await db.get(DataProduct, "prod-1")).status
    before_consent = (await db.get(HpcvConsent, 1)).granted

    for event_type, source_ref, _expected, payload in CATALOG_CASES:
        resolved = await propagation.resolve(db, event_type, source_ref, payload)
        assert resolved, f"{event_type} dry-run 应有受影响对象"
        for a in resolved:
            assert a["action"] in propagation.ACTION_KEYS
            if a["action"] != "update":
                assert a["applied"] is False
        # _run_resolver(apply=False) 同样零写入
        rerun = await propagation._run_resolver(db, event_type, source_ref,
                                                payload, apply=False)
        assert isinstance(rerun, list) and rerun

    await db.rollback()
    assert len((await db.execute(select(PropagationEvent))).scalars().all()) == before_events
    assert (await db.get(User, 1)).hospital_id == before_user
    assert (await db.get(DataProduct, "prod-1")).status == before_product
    assert (await db.get(HpcvConsent, 1)).granted is before_consent


# ---------------------------------------------------------------------------
# T3.15 四条 HPCV 新规则
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_screening_positive_rule(db):
    affected = await propagation.resolve(db, "screening.positive", "S1")
    assert {(a["object"], str(a["ref"]), a["action"]) for a in affected} == {
        ("cohort_resident", "HPCV000001", "flag_review"),
        ("cohort_resident", "HPCV000001", "notify"),
    }
    assert all("无直接桥键" in a["note"] for a in affected)
    ev = await propagation.execute_event(db, "screening.positive", "S1")
    assert ev is not None and ev["source_object"] == "screening_visit:S1"
    rows = (await db.execute(select(PropagationEvent))).scalars().all()
    assert len(rows) == 1 and propagation.verify_chain(rows) is True
    # 源不存在：None 且不写事件
    assert await propagation.resolve(db, "screening.positive", "S-NONE") == []
    assert await propagation.execute_event(db, "screening.positive", "S-NONE") is None
    assert len((await db.execute(select(PropagationEvent))).scalars().all()) == 1


@pytest.mark.asyncio
async def test_endoscopy_graded_rule(db):
    affected = await propagation.resolve(db, "endoscopy.graded", "E1")
    by = {(a["object"], str(a["ref"]), a["action"]) for a in affected}
    # 同居民内镜分级标注 L1 命中，感染状态标注 L2 不命中；REF-001 关联随访 F1 命中
    assert ("cohort_label", "L1", "flag_review") in by
    assert ("cohort_label", "L2", "flag_review") not in by
    assert ("referral_followup", "F1", "flag_review") in by
    assert all(a["action"] == "flag_review" for a in affected)
    # 无 referral_no 的内镜：仅内镜分级标注，无随访
    affected_no_ref = await propagation.resolve(db, "endoscopy.graded", "E2")
    by2 = {(a["object"], str(a["ref"])) for a in affected_no_ref}
    assert by2 == {("cohort_label", "L1")}
    # 并入链
    ev = await propagation.execute_event(db, "endoscopy.graded", "E1")
    assert ev is not None and ev["source_object"] == "endoscopy_exam:E1"
    rows = (await db.execute(select(PropagationEvent))).scalars().all()
    assert propagation.verify_chain(rows) is True
    # 源不存在
    assert await propagation.execute_event(db, "endoscopy.graded", "E-NONE") is None
    # 源存在但无任何受影响对象 → 拒绝写事件（404 语义）
    assert await propagation.resolve(db, "endoscopy.graded", "E-EMPTY") == []
    assert await propagation.execute_event(db, "endoscopy.graded", "E-EMPTY") is None
    assert len((await db.execute(select(PropagationEvent))).scalars().all()) == 1


@pytest.mark.asyncio
async def test_label_certified_rule(db):
    affected = await propagation.resolve(db, "label.certified", "L1")
    by = {(a["object"], str(a["ref"]), a["action"]) for a in affected}
    assert ("hpcv_cohort", "HPCV000001", "flag_review") in by
    assert ("cohort_resident", "HPCV000001", "notify") in by
    assert ("endoscopy_exam", "E1", "notify") in by
    assert ("endoscopy_exam", "E2", "notify") in by
    assert set(a["action"] for a in affected) <= {"flag_review", "notify"}
    # 非内镜分级标注：不通知内镜
    affected2 = await propagation.resolve(db, "label.certified", "L2")
    objs2 = {(a["object"], a["action"]) for a in affected2}
    assert objs2 == {("hpcv_cohort", "flag_review"), ("cohort_resident", "notify")}
    ev = await propagation.execute_event(db, "label.certified", "L1")
    assert ev is not None and ev["source_object"] == "cohort_label:L1"
    rows = (await db.execute(select(PropagationEvent))).scalars().all()
    assert propagation.verify_chain(rows) is True
    assert await propagation.execute_event(db, "label.certified", "L-NONE") is None
    assert len((await db.execute(select(PropagationEvent))).scalars().all()) == 1


@pytest.mark.asyncio
async def test_treatment_completed_rule(db):
    affected = await propagation.resolve(db, "treatment.completed", "T1")
    assert {(a["object"], str(a["ref"]), a["action"]) for a in affected} == {
        ("cohort_resident", "HPCV000001", "flag_review"),
        ("cohort_resident", "HPCV000001", "notify"),
    }
    assert all("不直接圈筛查记录" in a["note"] for a in affected)
    ev = await propagation.execute_event(db, "treatment.completed", "T1")
    assert ev is not None and ev["source_object"] == "eradication_treatment:T1"
    rows = (await db.execute(select(PropagationEvent))).scalars().all()
    assert propagation.verify_chain(rows) is True
    assert await propagation.execute_event(db, "treatment.completed", "T-NONE") is None
    assert len((await db.execute(select(PropagationEvent))).scalars().all()) == 1


# ---------------------------------------------------------------------------
# T3.16 验链排序与破损定位
# ---------------------------------------------------------------------------

def _sha(prev: str, tag: str) -> str:
    return hashlib.sha256((prev + tag).encode()).hexdigest()


def _fake_event(eid: str, seq: int | None, prev_hash: str, event_hash: str,
                created_at: datetime) -> PropagationEvent:
    return PropagationEvent(
        id=eid, event_type="test.event", source_object="encounter:1",
        payload="{}", affected="[]", affected_count=0, status="executed",
        prev_hash=prev_hash, event_hash=event_hash, seq=seq,
        created_at=created_at,
    )


@pytest.mark.asyncio
async def test_verify_chain_reports_tamper_and_deletion(db):
    await propagation.execute_event(db, "screening.positive", "S1")
    await propagation.execute_event(db, "treatment.completed", "T1")
    await propagation.execute_event(db, "label.certified", "L1")
    events = list((await db.execute(
        select(PropagationEvent).order_by(PropagationEvent.seq.asc()))).scalars().all())
    assert len(events) == 3

    ok = propagation.verify_chain_report(events)
    assert ok == {"valid": True, "count": 3, "broken_at": None}
    assert propagation.verify_chain(events) is True

    # 篡改中间事件 event_hash：下一事件 prev_hash 对不上 → broken_at 指向下一事件
    saved = events[1].event_hash
    events[1].event_hash = "f" * 64
    bad = propagation.verify_chain_report(events)
    assert bad["valid"] is False and bad["broken_at"] == events[2].id
    assert propagation.verify_chain(events) is False
    events[1].event_hash = saved
    assert propagation.verify_chain(events) is True

    # 篡改 event_hash 为非法格式 → 本事件即断裂点
    events[1].event_hash = "tampered"
    bad = propagation.verify_chain_report(events)
    assert bad["valid"] is False and bad["broken_at"] == events[1].id
    events[1].event_hash = saved

    # 篡改 prev_hash → 本事件断裂点
    saved_prev = events[1].prev_hash
    events[1].prev_hash = "e" * 64
    bad = propagation.verify_chain_report(events)
    assert bad["valid"] is False and bad["broken_at"] == events[1].id
    events[1].prev_hash = saved_prev

    # 删除中间事件 → 后续事件 prev_hash 不匹配 → broken_at 指向后续事件
    bad = propagation.verify_chain_report([events[0], events[2]])
    assert bad["valid"] is False and bad["broken_at"] == events[2].id
    # 删除首条 → 新首条 prev_hash != 0*64 → broken_at 指向新首条
    bad = propagation.verify_chain_report([events[1], events[2]])
    assert bad["valid"] is False and bad["broken_at"] == events[1].id

    # 空链有效
    assert propagation.verify_chain_report([]) == {
        "valid": True, "count": 0, "broken_at": None}


def test_verify_chain_sort_seq_created_at_id():
    t = datetime(2026, 3, 1, 12, 0, 0)
    h1 = _sha("0" * 64, "1")
    h2 = _sha(h1, "2")
    h3 = _sha(h2, "3")
    e1 = _fake_event("b-first", 1, "0" * 64, h1, t)
    e2 = _fake_event("a-second", 2, h1, h2, t)  # 同 created_at，id 更小但 seq 在后
    e3 = _fake_event("c-third", 3, h2, h3, t)
    # 乱序输入仍按 seq 排序，不误报
    assert propagation.verify_chain([e3, e1, e2]) is True
    report = propagation.verify_chain_report([e3, e1, e2])
    assert report == {"valid": True, "count": 3, "broken_at": None}


def test_verify_chain_legacy_no_seq_first():
    later = datetime(2026, 3, 1, 12, 0, 0)
    earlier = datetime(2026, 3, 1, 11, 0, 0)
    h_old = _sha("0" * 64, "old")
    h_new = _sha(h_old, "new")
    # 无 seq 旧事件 created_at 反而更晚；seq=1 事件 created_at 更早。
    legacy = _fake_event("old-0", None, "0" * 64, h_old, later)
    seq1 = _fake_event("seq-1", 1, h_old, h_new, earlier)
    # 排序键：无 seq 排最前（-1），随后 seq=1 → 链连续
    assert propagation.verify_chain([seq1, legacy]) is True
    report = propagation.verify_chain_report([seq1, legacy])
    assert report["valid"] is True and report["count"] == 2
    # 若按旧 created_at 排序则会先 seq1 后 legacy 误报断链；此处确认新口径不误报
    assert propagation.verify_chain([legacy, seq1]) is True


# ---------------------------------------------------------------------------
# T3.11 / T3.8–T3.10 路由
# ---------------------------------------------------------------------------

def test_router_rules_actions_extended(client):
    resp = client.get("/api/ontology/propagation/rules")
    assert resp.status_code == 200
    rules = resp.json()
    assert len(rules) == 10
    by = {r["event_type"]: r for r in rules}
    for r in rules:
        assert "label" in r and "description" in r
        assert isinstance(r["relations"], list) and isinstance(r["actions"], list)
    assert by["screening.positive"]["source_object"] == "screening_visit"
    assert by["screening.positive"]["relations"] == ["cohort_resident_screening_visit"]
    assert by["screening.positive"]["actions"] == ["flag_review", "notify"]
    assert by["endoscopy.graded"]["relations"] == ["endoscopy_label", "followup_endoscopy"]
    assert by["label.certified"]["relations"] == [
        "cohort_label_ads", "cohort_resident_label", "endoscopy_label"]
    assert by["treatment.completed"]["relations"] == ["cohort_resident_treatment"]
    removed = set(REMOVED_RELATIONS)
    assert not any(removed & set(r["relations"]) for r in rules)

    actions_resp = client.get("/api/ontology/actions")
    assert actions_resp.status_code == 200
    actions = actions_resp.json()["actions"]
    assert [a["key"] for a in actions] == ["update", "flag_review", "notify"]
    assert all("label" in a and "description" in a
               and isinstance(a["requires_review"], bool) for a in actions)


def test_router_execute_new_rule_and_verify(client):
    resp = client.post("/api/ontology/propagation/events",
                       json={"event_type": "screening.positive", "source_ref": "S1"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source_object"] == "screening_visit:S1"
    assert body["source_cdm"] is True
    assert body["affected_count"] == 2

    resp2 = client.post("/api/ontology/propagation/events",
                        json={"event_type": "treatment.completed", "source_ref": "T1"})
    assert resp2.status_code == 200
    assert resp2.json()["source_object"] == "eradication_treatment:T1"

    verify = client.get("/api/ontology/propagation/events/verify")
    assert verify.status_code == 200, verify.text
    assert verify.json() == {"valid": True, "count": 2, "broken_at": None}

    listing = client.get("/api/ontology/propagation/events")
    assert listing.status_code == 200
    assert len(listing.json()) == 2


def test_router_execute_404_cases(client):
    # 未知事件
    assert client.post("/api/ontology/propagation/events",
                       json={"event_type": "nope.event", "source_ref": "1"}).status_code == 404
    # 源对象不存在
    assert client.post("/api/ontology/propagation/events",
                       json={"event_type": "screening.positive",
                             "source_ref": "S-NONE"}).status_code == 404
    # 受影响为空（内镜存在但无标注/无随访桥键）
    empty = client.post("/api/ontology/propagation/events",
                        json={"event_type": "endoscopy.graded",
                              "source_ref": "E-EMPTY"})
    assert empty.status_code == 404
    # 均未写事件
    assert client.get("/api/ontology/propagation/events").json() == []


@pytest_asyncio.fixture
async def broken_client():
    """预置断裂链（e1.event_hash 被篡改 → e2 处断裂）的客户端。"""
    factory, engine = await _fresh_db()
    async with factory() as session:
        await _seed(session)
        session.add_all([
            PropagationEvent(
                id="e1", event_type="screening.positive",
                source_object="screening_visit:S1", payload="{}", affected="[]",
                affected_count=0, status="executed", seq=1,
                prev_hash="0" * 64, event_hash="a" * 64,
                created_at=datetime(2026, 3, 1, 10, 0, 0)),
            PropagationEvent(
                id="e2", event_type="treatment.completed",
                source_object="eradication_treatment:T1", payload="{}", affected="[]",
                affected_count=0, status="executed", seq=2,
                prev_hash="a" * 64, event_hash="b" * 64,
                created_at=datetime(2026, 3, 1, 10, 1, 0)),
        ])
        await session.commit()
        e1 = await session.get(PropagationEvent, "e1")
        e1.event_hash = "c" * 64  # 篡改 → e2.prev_hash 与 e1.event_hash 不一致
        await session.commit()

        async def override_get_db():
            yield session

        app.dependency_overrides[get_db] = override_get_db
        yield TestClient(app)
    app.dependency_overrides.clear()
    await engine.dispose()


def test_router_verify_broken_chain(broken_client):
    resp = broken_client.get("/api/ontology/propagation/events/verify")
    assert resp.status_code == 200
    body = resp.json()
    assert body["valid"] is False
    assert body["count"] == 2
    assert body["broken_at"] == "e2"
