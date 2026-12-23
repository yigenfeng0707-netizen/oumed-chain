"""WP2 关系图补全、邻接全覆盖与居民图加固测试（Spec §3.3/§4.4/§5.1，TODO T2.14–T2.18）。

覆盖：
- 关系目录完整性（总数 35、动态边跳过、无孤立对象、无未支持关系、observation_term 不传播）；
- 全对象 neighbors 参数化（supported/reason/notes、未注册兜底、空关联说明、旧结构兼容）；
- HPCV 多跳链（cohort_resident → referral_followup → endoscopy_exam → cohort_label → hpcv_cohort）
  与软关联口径（referral_no 非空、内镜分级、归一化 user_id、product_id、LOINC 6 项）；
- resident_graph 安全加固（strict 模式 401/403/200、operator 403、datause 403（含 DEMO）、
  followup 未授权过滤、成功审计落库、审计失败 500、30 次/分 429、字段最小化、耗时基准）；
- 去重与悬空边过滤。

数据说明：夹具数据仅存在于测试内存库，不写本地/线上演示库；审计写入经
``monkeypatch`` 重定向/依赖注入到内存库，避免污染本地 ``yibao.db``。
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
    AccessDenialLog,
    Base,
    BodyArchiveFile,
    BodyDocument,
    BodyRecord,
    CancerPredictionRecord,
    Concept,
    DataAuthorization,
    DataProduct,
    DataTransaction,
    DistributedJob,
    DistributedUpdate,
    EEGRecord,
    ExchangeApplication,
    FederatedNode,
    FederationJob,
    GovernedRecord,
    Hospital,
    HpcvCohortRecord,
    HpcvConsent,
    HpcvEndoscopy,
    HpcvFollowUp,
    HpcvLabel,
    HpcvResident,
    HpcvScreeningVisit,
    HpcvTreatment,
    ImagingRecord,
    InsuranceRecord,
    MedicalRecord,
    MedicationRecord,
    PaymentOrder,
    PolicyDocument,
    PropagationEvent,
    User,
)
from app.services.hpcv import training  # noqa: E402
from app.services.ontology import graph, relations  # noqa: E402
from app.services.ontology.schema import CDM_OBJECTS, OBSERVATION_LOINC  # noqa: E402

# 敏感哨兵值：字段最小化断言用（不得出现在居民图响应中）
SECRET_AGE = 98765
SECRET_GENDER = "SECRETGENDER"
SECRET_COMMUNITY = "COMMUNITY_SECRET_XYZ"
SECRET_DISTRICT = "DIST999"
SECRET_DIAG = "DIAGNOSIS_SECRET_TEXT"
SECRET_PATH = "PATHOLOGY_SECRET_TEXT"
SECRET_REGIMEN = "REGIMEN_SECRET_TEXT"
SECRET_LABEL_VALUE = "LABEL_SECRET_VALUE"


async def _create_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return engine, factory


def _seed_rows() -> list:
    now = datetime(2026, 3, 1, 8, 30, 0, tzinfo=UTC)
    rows: list = []

    # ---- 患者域（neighbors 全对象覆盖用） ----
    rows.append(User(id=1, name="张阿姨", age=62, gender="女", city="杭州",
                     insurance_type="职工医保", employee_status="退休"))
    rows.append(Hospital(id=1, name="A_三甲医院", code="H001"))
    rows.append(MedicalRecord(id=11, user_id=1, date=datetime(2026, 9, 1),
                              hospital="A_三甲医院", department="心内科",
                              diagnosis="心力衰竭", visit_type="门诊",
                              total_cost=1200.0, reimbursed_amount=800.0))
    rows.append(MedicationRecord(id=21, user_id=1, date=datetime(2026, 9, 2),
                                 medication_name="呋塞米", category="利尿剂",
                                 quantity=3, unit_price=12.5, is_chronic=True))
    rows.append(InsuranceRecord(id=31, user_id=1, year=2026, month=9,
                                base_amount=5000.0, personal_amount=500.0,
                                company_amount=1000.0))
    rows.append(DataAuthorization(id=41, user_id=1, data_type="用药记录",
                                  authorized_agent="健康卫士Agent",
                                  authorized_at=datetime(2026, 9, 1),
                                  expires_at=datetime(2027, 9, 1, tzinfo=UTC),
                                  is_active=True))
    rows.append(EEGRecord(id=51, user_id=1, session_id="sess-eeg-1",
                          mental_state="calm", mental_state_label="平静",
                          avg_band_powers="{}", metrics="{}", alert_count=1,
                          policy_link_count=2))
    rows.append(ImagingRecord(id=61, user_id=1, study_id="study-ct-1",
                              study_type="CT", findings="[]", policy_link_count=1))
    rows.append(CancerPredictionRecord(id=71, user_id=1, result="{}"))
    rows.append(BodyDocument(id=81, user_id=1, filename="出院记录.pdf",
                             doc_kind="病历文本", extracted_text="出院记录原文"))
    rows.append(BodyRecord(id=82, user_id=1, organ="心脏", description="活动后胸闷",
                           source_type="upload", source_label="病历文本",
                           document_id=81))
    rows.append(BodyArchiveFile(id=83, user_id=1, stored_name="f83.pdf",
                                filename="报告.pdf", mime_type="application/pdf",
                                size_bytes=1024, content=b"%PDF-fake"))

    # ---- 政策 / 数据要素 / 联邦 ----
    rows.append(PolicyDocument(id=1, title="演示政策", content="演示政策正文"))
    rows.append(DataProduct(id="prod-1", name="心衰队列", provider="A_三甲医院",
                            data_type="数据集", price=120000))
    rows.append(DataTransaction(id="tx-1", product_id="prod-1", product_name="心衰队列",
                                buyer="研究机构", amount=120000, status="已成交"))
    rows.append(PaymentOrder(order_no="OM-TEST-1", kind="marketplace", ref_id="tx-1",
                             subject="心衰队列", amount_cents=12000000, status="paid"))
    rows.append(ExchangeApplication(id="app-1", app_name="心衰预测应用",
                                    provider="A_三甲医院", product_id="prod-1",
                                    status="certified"))
    rows.append(GovernedRecord(id="gov-1", user_id="user_1",
                               source_note_hash="a" * 64, status="done"))
    rows.append(PropagationEvent(id="evt-1", event_type="encounter.cancelled",
                                 source_object="encounter:11", status="executed"))
    rows.append(FederatedNode(id="node-1", name="A院节点", hospital_id=1,
                              token_hash="b" * 64, status="online"))
    rows.append(FederationJob(id="fjob-1", task="risk", rounds=2, status="done"))
    rows.append(DistributedJob(id="djob-1", task="risk", rounds=2,
                               hospital_id=1, status="running"))
    rows.append(DistributedUpdate(id=1, job_id="djob-1", node_id="node-1",
                                  round_idx=1, kind="upload", payload_enc="x"))

    # ---- 术语（LOINC 种子用于 observation_term 命中） ----
    rows.append(Concept(id=101, system="LOINC", code=OBSERVATION_LOINC["systolic_bp"],
                        display="收缩压"))
    rows.append(Concept(id=102, system="LOINC", code="99999-9", display="未绑定概念"))

    # ---- HPCV 专病队列 ----
    for rid in ("HPCV000001", "HPCV000002"):
        rows.append(HpcvResident(id=rid, age=SECRET_AGE, gender=SECRET_GENDER,
                                 community_code=SECRET_COMMUNITY, age_group="60-64",
                                 created_at=now))

    # 居民 1：datause 授权 + followup 授权，含完整多跳链
    rows.append(HpcvCohortRecord(id="HPCV000001", age_group="60-64",
                                 gender=SECRET_GENDER, district_code=SECRET_DISTRICT,
                                 community_code=SECRET_COMMUNITY, dataset_version="GV1.0"))
    rows.append(HpcvScreeningVisit(id="S1", resident_id="HPCV000001",
                                   batch_id="B1", org_code="O1", register_channel="门诊",
                                   test_method="C13", created_at=now))
    rows.append(HpcvEndoscopy(id="E1", resident_id="HPCV000001", referral_no="REF-001",
                              visit_time="2026-02-03", endo_class="E3",
                              diagnosis_text=SECRET_DIAG, pathology_text=SECRET_PATH,
                              created_at=now))
    rows.append(HpcvEndoscopy(id="E1B", resident_id="HPCV000001", referral_no="",
                              visit_time="2026-02-04", endo_class="E1",
                              created_at=now))
    rows.append(HpcvTreatment(id="T1", resident_id="HPCV000001",
                              regimen=SECRET_REGIMEN, start_date="2026-03-01",
                              created_at=now))
    rows.append(HpcvFollowUp(id="F1", resident_id="HPCV000001", referral_no="REF-001",
                             visit_status="到诊", created_at=now))
    rows.append(HpcvLabel(id="L1", resident_id="HPCV000001", label_type="内镜分级",
                          label_value=SECRET_LABEL_VALUE, pre_label="E2",
                          status="prelabel", created_at=now))
    rows.append(HpcvLabel(id="L2", resident_id="HPCV000001", label_type="感染状态",
                          label_value=SECRET_LABEL_VALUE, pre_label="S2",
                          status="arbitrating", created_at=now))
    rows.append(HpcvConsent(resident_id="HPCV000001", consent_type="datause",
                            granted=True))
    rows.append(HpcvConsent(resident_id="HPCV000001", consent_type="followup",
                            granted=True))

    # 居民 2：datause 已授权、followup 明确未授权（过滤随访节点）
    rows.append(HpcvCohortRecord(id="HPCV000002", age_group="60-64",
                                 gender=SECRET_GENDER, district_code=SECRET_DISTRICT,
                                 community_code=SECRET_COMMUNITY, dataset_version="GV1.0"))
    rows.append(HpcvEndoscopy(id="E2", resident_id="HPCV000002", referral_no="REF-002",
                              visit_time="2026-02-05", endo_class="E4",
                              diagnosis_text=SECRET_DIAG, pathology_text=SECRET_PATH,
                              created_at=now))
    rows.append(HpcvFollowUp(id="F2", resident_id="HPCV000002", referral_no="REF-002",
                             created_at=now))
    rows.append(HpcvLabel(id="L3", resident_id="HPCV000002", label_type="内镜分级",
                          label_value=SECRET_LABEL_VALUE, status="prelabel",
                          created_at=now))
    rows.append(HpcvConsent(resident_id="HPCV000002", consent_type="datause",
                            granted=True))
    rows.append(HpcvConsent(resident_id="HPCV000002", consent_type="followup",
                            granted=False))

    # 居民 3：datause 明确未授权
    rows.append(HpcvResident(id="HPCV000003", age=SECRET_AGE, gender=SECRET_GENDER,
                             community_code=SECRET_COMMUNITY, age_group="60-64",
                             created_at=now))
    rows.append(HpcvConsent(resident_id="HPCV000003", consent_type="datause",
                            granted=False))
    rows.append(HpcvConsent(resident_id="HPCV000003", consent_type="followup",
                            granted=True))
    # 居民 4：无 datause 记录（视为未授权）
    rows.append(HpcvResident(id="HPCV000004", age=SECRET_AGE, gender=SECRET_GENDER,
                             community_code=SECRET_COMMUNITY, age_group="60-64",
                             created_at=now))
    return rows


async def _build_factory():
    engine, factory = await _create_factory()
    async with factory() as session:
        session.add_all(_seed_rows())
        await session.commit()
    return engine, factory


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    import app.routers.ontology as ontology_router

    ontology_router.reset_rate_limits()
    yield
    ontology_router.reset_rate_limits()


@pytest_asyncio.fixture
async def graph_factory():
    engine, factory = await _build_factory()
    yield factory
    await engine.dispose()


@pytest_asyncio.fixture
async def db(graph_factory):
    async with graph_factory() as session:
        yield session


@pytest.fixture
def client(monkeypatch, graph_factory, strict_mode):
    """严格模式 TestClient（DEMO_MODE=false）；审计写库重定向到内存库。"""
    monkeypatch.setattr("app.database.async_session", graph_factory)

    async def override_get_db():
        async with graph_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def demo_client(monkeypatch, graph_factory):
    """演示模式 TestClient（DEMO_MODE=true）：datause/审计/限流仍须生效。"""
    from app.config import settings

    monkeypatch.setattr(settings, "DEMO_MODE", True)
    monkeypatch.setattr("app.database.async_session", graph_factory)

    async def override_get_db():
        async with graph_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def _auth(make_user_token, role: str = "doctor", uid: int = 7) -> dict:
    return {"X-User-Token": make_user_token(role=role, uid=uid)}


async def _audit_rows(factory) -> list[AccessDenialLog]:
    async with factory() as session:
        return list((await session.execute(
            select(AccessDenialLog)
            .where(AccessDenialLog.reason.like("resident_graph%"))
            .order_by(AccessDenialLog.id)
        )).scalars().all())


# ---------------------------------------------------------------------------
# T2.14 关系目录完整性与连通性
# ---------------------------------------------------------------------------

def test_relations_total_and_removed_absent():
    assert len(relations.CDM_RELATIONS) == 35
    keys = {r.key for r in relations.CDM_RELATIONS}
    assert len(keys) == 35
    for removed in ("screening_endoscopy", "screening_followup",
                    "treatment_retest_screening", "condition_term",
                    "medication_term"):
        assert removed not in keys, f"已删除关系不得回归：{removed}"


def test_relations_non_dynamic_endpoints_defined():
    for r in relations.CDM_RELATIONS:
        assert r.source in CDM_OBJECTS, f"关系 {r.key} 源对象未定义"
        assert r.cardinality in {"1:1", "1:N", "N:1", "N:M"}
        if r.dynamic or r.target == "*":
            assert r.resolver_type == "dynamic"
            continue
        assert r.target in CDM_OBJECTS, f"关系 {r.key} 目标对象未定义"


def test_every_object_has_relation_or_exempt():
    for key in CDM_OBJECTS:
        outs = relations.relations_from(key)
        ins = relations.relations_to(key)
        if not outs and not ins:
            assert key in relations.ISOLATED_EXEMPT and relations.ISOLATED_EXEMPT[key], \
                f"对象 {key} 无入边/出边且未列入 ISOLATED_EXEMPT"
    assert relations.ISOLATED_EXEMPT == {}


def test_every_non_dynamic_relation_has_resolver_or_unsupported():
    supported = graph.NEIGHBOR_SUPPORTED_RELATIONS
    keys = relations.relation_keys()
    assert supported <= set(keys), f"邻接支持表含未声明关系：{supported - set(keys)}"
    for r in relations.CDM_RELATIONS:
        if r.dynamic:
            continue
        assert r.key in supported or r.key in relations.NEIGHBOR_UNSUPPORTED, \
            f"关系 {r.key} 既无 resolver 也未列入 NEIGHBOR_UNSUPPORTED"
    assert relations.NEIGHBOR_UNSUPPORTED == {}
    non_dynamic = {r.key for r in relations.CDM_RELATIONS if not r.dynamic}
    assert supported == non_dynamic


def test_observation_term_not_propagated():
    rel = next(r for r in relations.CDM_RELATIONS if r.key == "observation_term")
    assert rel.propagation is False
    assert rel.soft is True and rel.resolver_type == "soft"
    # WP5 契约门禁：每条边要么被传播规则引用（propagation=True），
    # 要么是仅查询边（propagation=False 且 description 说明用途）——
    # 全量校验在 tests/test_ontology_contracts.py::test_every_edge_referenced_by_rule_or_non_propagating
    from app.services.ontology.propagation import PROPAGATION_RULES

    referenced = {rk for rule in PROPAGATION_RULES for rk in rule.relations}
    for r in relations.CDM_RELATIONS:
        if r.propagation:
            assert r.key in referenced, f"{r.key} 参与传播但未被任何规则引用"
    dyn = next(r for r in relations.CDM_RELATIONS if r.key == "propagation_event_source")
    assert dyn.dynamic is True and dyn.target == "*"


def test_all_objects_registered_and_no_unsupported():
    assert set(graph.NEIGHBOR_RESOLVERS) == set(CDM_OBJECTS)
    assert len(CDM_OBJECTS) == 31


# ---------------------------------------------------------------------------
# T2.15 / T2.16 / T2.18 neighbors 全覆盖、空结果与结构兼容
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("object_key", sorted(CDM_OBJECTS))
async def test_neighbors_all_objects_shape(db, object_key):
    g = await graph.neighbors(db, object_key, "NOPE_999999")
    assert g["supported"] is True, f"{object_key} 应已实现邻接解析"
    assert g["reason"] == ""
    assert g["nodes"] == [] and g["edges"] == []
    assert isinstance(g["notes"], list) and g["notes"], \
        f"{object_key} 空结果必须有 notes 说明"
    for k in ("nodes", "edges", "counts", "relations_used",
              "supported", "reason", "notes"):
        assert k in g
    assert isinstance(g["counts"], dict)
    assert isinstance(g["relations_used"], list)


@pytest.mark.asyncio
async def test_neighbors_unregistered_fallback(db, monkeypatch):
    resolvers = dict(graph.NEIGHBOR_RESOLVERS)
    resolvers.pop("hospital")
    monkeypatch.setattr(graph, "NEIGHBOR_RESOLVERS", resolvers)
    g = await graph.neighbors(db, "hospital", "1")
    assert g["supported"] is False
    assert g["reason"] == "邻接解析尚未实现"
    assert g["nodes"] == [] and g["edges"] == []
    assert g["notes"] == []


@pytest.mark.asyncio
async def test_neighbors_unknown_object_returns_empty(db):
    assert await graph.neighbors(db, "not_an_object", "1") == {}


@pytest.mark.asyncio
async def test_neighbors_legacy_structure_snapshot(db):
    """T2.18：邻接旧响应结构字段/类型快照（仅新增 supported/reason/notes）。"""
    g = await graph.neighbors(db, "encounter", "11")
    assert set(g) >= {"nodes", "edges", "counts", "relations_used",
                      "supported", "reason", "notes"}
    assert isinstance(g["nodes"], list) and isinstance(g["edges"], list)
    assert isinstance(g["counts"], dict) and isinstance(g["relations_used"], list)
    assert isinstance(g["supported"], bool) and isinstance(g["reason"], str)
    assert isinstance(g["notes"], list)
    for n in g["nodes"]:
        assert set(n) >= {"id", "object", "object_label", "ref",
                          "label", "summary", "date"}
        assert all(isinstance(n[k], str) for k in
                   ("id", "object", "object_label", "ref", "label", "summary", "date"))
    for e in g["edges"]:
        assert set(e) == {"source", "target", "relation"}
    ids = {n["id"] for n in g["nodes"]}
    assert "patient:1" in ids
    assert any(n["object"] == "condition" for n in g["nodes"])
    assert all(e["source"] in ids and e["target"] in ids for e in g["edges"])
    assert "patient_encounter" in g["relations_used"]


def test_finalize_dedups_nodes_edges_and_drops_dangling():
    nodes = [
        graph._node("encounter", 1, "就诊1"),
        graph._node("encounter", 1, "就诊重复"),
        graph._node("patient", 1, "患者"),
        graph._node("condition", "e1", "诊断"),
    ]
    edges = [
        graph._edge("patient:1", "encounter:1", "patient_encounter"),
        graph._edge("patient:1", "encounter:1", "patient_encounter"),  # 重复边
        graph._edge("encounter:1", "condition:e1", "encounter_condition"),
        graph._edge("encounter:1", "medication:999", "dangling"),  # 悬空目标
        graph._edge("condition:ghost", "encounter:1", "dangling2"),  # 悬空源
    ]
    g = graph._finalize("patient", "1", nodes, edges)
    assert [n["id"] for n in g["nodes"]] == ["encounter:1", "patient:1", "condition:e1"]
    assert g["nodes"][0]["label"] == "就诊1"  # 首次出现保留
    assert len(g["edges"]) == 2
    assert g["counts"] == {"patient": 1, "encounter": 1, "condition": 1}
    assert g["relations_used"] == ["encounter_condition", "patient_encounter"]


@pytest.mark.asyncio
async def test_neighbors_max_nodes_per_type(db):
    for i in range(1, 60):
        db.add(MedicalRecord(id=1000 + i, user_id=1, date=datetime(2026, 8, 1),
                             hospital="A_三甲医院", department="内科",
                             diagnosis="随访", visit_type="门诊",
                             total_cost=100.0, reimbursed_amount=10.0))
    await db.commit()
    g = await graph.neighbors(db, "patient", "1")
    assert g["counts"]["encounter"] == graph.MAX_NODES_PER_TYPE == 50


@pytest.mark.asyncio
async def test_neighbors_hpcv_multihop_chain(db):
    """HPCV 多跳：居民→随访→内镜→标注→导出档案（均经真实桥键）。"""
    res = await graph.neighbors(db, "cohort_resident", "HPCV000001")
    assert res["supported"] is True
    ids = {n["id"] for n in res["nodes"]}
    assert {"cohort_resident:HPCV000001", "screening_visit:S1",
            "endoscopy_exam:E1", "endoscopy_exam:E1B", "eradication_treatment:T1",
            "referral_followup:F1", "cohort_label:L1", "cohort_label:L2",
            "hpcv_cohort:HPCV000001"} <= ids
    for rel_key in ("cohort_resident_screening_visit",
                    "cohort_resident_endoscopy",
                    "cohort_resident_treatment",
                    "cohort_resident_followup",
                    "cohort_resident_label",
                    "cohort_resident_cohort"):
        assert rel_key in res["relations_used"]

    # referral_followup → endoscopy_exam（followup_endoscopy，referral_no 非空且匹配）
    fu = await graph.neighbors(db, "referral_followup", "F1")
    assert any(e["source"] == "referral_followup:F1"
               and e["target"] == "endoscopy_exam:E1"
               and e["relation"] == "followup_endoscopy" for e in fu["edges"])
    assert "cohort_resident:HPCV000001" in {n["id"] for n in fu["nodes"]}

    # endoscopy_exam → 内镜分级 label（仅 label_type=内镜分级）+ 随访入边
    endo = await graph.neighbors(db, "endoscopy_exam", "E1")
    assert any(e["source"] == "endoscopy_exam:E1"
               and e["target"] == "cohort_label:L1"
               and e["relation"] == "endoscopy_label" for e in endo["edges"])
    assert not any(e["target"] == "cohort_label:L2" for e in endo["edges"])
    assert any(e["source"] == "referral_followup:F1"
               and e["target"] == "endoscopy_exam:E1"
               and e["relation"] == "followup_endoscopy" for e in endo["edges"])

    # 内镜无 referral_no 时 notes 说明且无随访边
    endo_no = await graph.neighbors(db, "endoscopy_exam", "E1B")
    assert endo_no["supported"] is True
    assert any("referral_no" in n for n in endo_no["notes"])
    assert "followup_endoscopy" not in endo_no["relations_used"]
    assert any(e["source"] == "endoscopy_exam:E1B"
               and e["target"] == "cohort_label:L1"
               and e["relation"] == "endoscopy_label" for e in endo_no["edges"])

    # cohort_label → 居民入边 + 内镜入边（仅内镜分级）+ ADS 出边
    lab = await graph.neighbors(db, "cohort_label", "L1")
    assert any(e["source"] == "endoscopy_exam:E1"
               and e["target"] == "cohort_label:L1"
               and e["relation"] == "endoscopy_label" for e in lab["edges"])
    assert any(e["source"] == "cohort_label:L1"
               and e["target"] == "hpcv_cohort:HPCV000001"
               and e["relation"] == "cohort_label_ads" for e in lab["edges"])

    lab2 = await graph.neighbors(db, "cohort_label", "L2")
    assert "endoscopy_label" not in lab2["relations_used"]
    assert any("内镜分级" in n for n in lab2["notes"])
    assert "cohort_label_ads" in lab2["relations_used"]

    # hpcv_cohort → 居民入边 + 标注入边
    coh = await graph.neighbors(db, "hpcv_cohort", "HPCV000001")
    ids = {n["id"] for n in coh["nodes"]}
    assert {"cohort_resident:HPCV000001", "cohort_label:L1", "cohort_label:L2"} <= ids
    assert "cohort_resident_cohort" in coh["relations_used"]
    assert "cohort_label_ads" in coh["relations_used"]


@pytest.mark.asyncio
async def test_neighbors_soft_rules_and_terms(db):
    """软关联口径：归一化 user_id、product_id、LOINC 6 项与未命中说明。"""
    # patient_governed_record：governed_records.user_id="user_1" 归一化匹配患者 1
    gov = await graph.neighbors(db, "governed_record", "gov-1")
    assert "patient:1" in {n["id"] for n in gov["nodes"]}
    assert any(e["source"] == "patient:1" and e["target"] == "governed_record:gov-1"
               and e["relation"] == "patient_governed_record" for e in gov["edges"])

    # product_exchange_app：exchange_applications.product_id == data_products.id
    prod = await graph.neighbors(db, "data_product", "prod-1")
    assert "exchange_app:app-1" in {n["id"] for n in prod["nodes"]}
    assert "product_exchange_app" in prod["relations_used"]
    assert "transaction_payment" in prod["relations_used"]
    app = await graph.neighbors(db, "exchange_app", "app-1")
    assert "data_product:prod-1" in {n["id"] for n in app["nodes"]}
    assert "product_exchange_app" in app["relations_used"]

    # observation_term：仅 6 项 LOINC（命中库内 Concept / 未种子回退 / 别名归一化）
    obs = await graph.neighbors(db, "observation", "encounter:11:systolic_bp")
    assert "terminology:101" in {n["id"] for n in obs["nodes"]}
    assert any(e["relation"] == "observation_term" for e in obs["edges"])
    assert "encounter:11" in {n["id"] for n in obs["nodes"]}
    assert "encounter_observation" in obs["relations_used"]
    for alias in ("SBP", "血压"):
        g2 = await graph.neighbors(db, "observation", f"e11:{alias}")
        assert any(e["relation"] == "observation_term" for e in g2["edges"])

    # 未命中 OBSERVATION_LOINC → 空 + notes（supported 仍 true）
    miss = await graph.neighbors(db, "observation", "encounter:11:blood_pressure_unknown")
    assert miss["supported"] is True
    assert "observation_term" not in miss["relations_used"]
    assert any("OBSERVATION_LOINC" in n for n in miss["notes"])

    # terminology：按 observation_term 返回被绑定 observation；未绑定则 notes
    term = await graph.neighbors(db, "terminology", "101")
    assert any(e["relation"] == "observation_term" for e in term["edges"])
    assert "observation" in {n["object"] for n in term["nodes"]}
    term_unbound = await graph.neighbors(db, "terminology", "102")
    assert term_unbound["supported"] is True
    assert term_unbound["nodes"] == []
    assert any("observation_term" in n for n in term_unbound["notes"])


@pytest.mark.asyncio
async def test_neighbors_condition_medication_no_term_edges(db):
    cond = await graph.neighbors(db, "condition", "e11")
    assert "patient:1" in {n["id"] for n in cond["nodes"]}
    assert "encounter:11" in {n["id"] for n in cond["nodes"]}
    assert cond["supported"] is True
    assert "condition_term" not in cond["relations_used"]
    assert any("术语" in n or "condition_term" in n for n in cond["notes"])

    med = await graph.neighbors(db, "medication", "21")
    assert "patient:1" in {n["id"] for n in med["nodes"]}
    assert "medication_term" not in med["relations_used"]
    assert any("medication_term" in n or "术语" in n for n in med["notes"])


@pytest.mark.asyncio
async def test_neighbors_policy_and_federation_dynamic(db):
    pol = await graph.neighbors(db, "policy", "1")
    assert "eeg_policy" in pol["relations_used"]
    assert "imaging_policy" in pol["relations_used"]
    assert "eeg_session:51" in {n["id"] for n in pol["nodes"]}

    job = await graph.neighbors(db, "federation_job", "djob-1")
    assert "hospital_job" in job["relations_used"]
    assert "node_job" in job["relations_used"]
    assert {"hospital:1", "federated_node:node-1"} <= {n["id"] for n in job["nodes"]}

    node = await graph.neighbors(db, "federated_node", "node-1")
    assert {"hospital:1", "federation_job:djob-1"} <= {n["id"] for n in node["nodes"]}

    ev = await graph.neighbors(db, "propagation_event", "evt-1")
    assert any(e["source"] == "propagation_event:evt-1"
               and e["target"] == "encounter:11"
               and e["relation"] == "propagation_event_source" for e in ev["edges"])


@pytest.mark.asyncio
async def test_neighbors_policy_empty_and_unknown_dynamic_source(db):
    pol_none = await graph.neighbors(db, "policy", "999")
    assert pol_none["supported"] is True
    assert pol_none["nodes"] == []
    assert pol_none["notes"]

    db.add(PropagationEvent(id="evt-2", event_type="x.y", source_object="unknown:1",
                            status="executed"))
    await db.commit()
    ev2 = await graph.neighbors(db, "propagation_event", "evt-2")
    assert ev2["supported"] is True
    assert ev2["nodes"] == []
    assert any("未归一" in n for n in ev2["notes"])


# ---------------------------------------------------------------------------
# T2.17 居民专病链图：权限 / 授权 / 审计 / 限流 / 字段最小化 / 耗时
# ---------------------------------------------------------------------------

def test_resident_graph_requires_auth_and_role(client, make_user_token):
    # 未带 token → 401
    assert client.get("/api/ontology/residents/HPCV000001/graph").status_code == 401

    # member / operator → 403（operator 不在允许角色中）
    for role in ("member", "operator"):
        r = client.get("/api/ontology/residents/HPCV000001/graph",
                       headers=_auth(make_user_token, role=role))
        assert r.status_code == 403, f"角色 {role} 不应可读居民专病图"

    # doctor / regulator / hospital_admin → 200
    for role in ("doctor", "regulator", "hospital_admin"):
        r = client.get("/api/ontology/residents/HPCV000001/graph",
                       headers=_auth(make_user_token, role=role))
        assert r.status_code == 200, f"角色 {role} 应可读居民专病图：{r.text}"


def test_resident_graph_not_found(client, make_user_token):
    r = client.get("/api/ontology/residents/HPCV999999/graph",
                   headers=_auth(make_user_token, role="doctor"))
    assert r.status_code == 404


def test_resident_graph_datause_unauthorized_403(client, make_user_token):
    """datause 未授权（granted=false 或无记录）→ 403 固定文案。"""
    for rid in ("HPCV000003", "HPCV000004"):
        r = client.get(f"/api/ontology/residents/{rid}/graph",
                       headers=_auth(make_user_token, role="doctor"))
        assert r.status_code == 403
        assert r.json()["detail"] == "居民未授权数据使用，禁止查询"


def test_resident_graph_datause_enforced_in_demo_mode(demo_client):
    """DEMO_MODE=true 时 datause 授权校验依然生效（匿名演示身份也读不到未授权居民）。"""
    for rid in ("HPCV000003", "HPCV000004"):
        r = demo_client.get(f"/api/ontology/residents/{rid}/graph")
        assert r.status_code == 403
        assert r.json()["detail"] == "居民未授权数据使用，禁止查询"


def test_resident_graph_ok_contains_only_real_edges(client, make_user_token):
    r = client.get("/api/ontology/residents/HPCV000001/graph",
                   headers=_auth(make_user_token, role="doctor"))
    assert r.status_code == 200
    g = r.json()
    ids = {n["id"] for n in g["nodes"]}
    assert {"cohort_resident:HPCV000001", "screening_visit:S1",
            "endoscopy_exam:E1", "endoscopy_exam:E1B",
            "eradication_treatment:T1", "referral_followup:F1",
            "cohort_label:L1", "cohort_label:L2",
            "hpcv_cohort:HPCV000001"} <= ids
    rels = set(g["relations_used"])
    assert {"cohort_resident_screening_visit", "cohort_resident_endoscopy",
            "cohort_resident_treatment", "cohort_resident_followup",
            "cohort_resident_label", "cohort_resident_cohort",
            "followup_endoscopy", "endoscopy_label",
            "cohort_label_ads"} <= rels
    # 已删除关系不得出现
    for removed in ("screening_endoscopy", "screening_followup",
                    "treatment_retest_screening"):
        assert removed not in rels
    # 只保留两端都在节点集内的边 + 无重复节点/边
    assert len(ids) == len(g["nodes"])
    edge_keys = [(e["source"], e["target"], e["relation"]) for e in g["edges"]]
    assert len(edge_keys) == len(set(edge_keys))
    assert all(e["source"] in ids and e["target"] in ids for e in g["edges"])
    assert g["supported"] is True
    # 无转诊单号的 E1B 不产生 followup_endoscopy 边
    assert not any(e["source"].startswith("referral_followup:")
                   and e["target"] == "endoscopy_exam:E1B"
                   for e in g["edges"])


def test_resident_graph_followup_unauthorized_filters_nodes(client, make_user_token):
    r = client.get("/api/ontology/residents/HPCV000002/graph",
                   headers=_auth(make_user_token, role="doctor"))
    assert r.status_code == 200
    g = r.json()
    objs = {n["object"] for n in g["nodes"]}
    assert "referral_followup" not in objs
    rels = set(g["relations_used"])
    assert "cohort_resident_followup" not in rels
    assert "followup_endoscopy" not in rels
    assert "居民未授权随访数据" in g["notes"]
    assert "居民未授权随访数据" in g["notes"]
    # 其余授权数据仍可读
    assert {"cohort_resident", "endoscopy_exam", "cohort_label",
            "hpcv_cohort"} <= objs


def test_resident_graph_field_minimization(client, make_user_token):
    r = client.get("/api/ontology/residents/HPCV000001/graph",
                   headers=_auth(make_user_token, role="doctor"))
    assert r.status_code == 200
    g = r.json()
    raw = r.text
    for secret in (str(SECRET_AGE), SECRET_GENDER, SECRET_COMMUNITY,
                   SECRET_DISTRICT, SECRET_DIAG, SECRET_PATH,
                   SECRET_REGIMEN, SECRET_LABEL_VALUE):
        assert secret not in raw, f"居民图泄露敏感字段值：{secret}"
    allowed_node_keys = {"id", "object", "object_label", "ref",
                         "label", "summary", "date"}
    for n in g["nodes"]:
        assert set(n) == allowed_node_keys, f"节点字段超出最小化白名单：{set(n)}"
        for k in allowed_node_keys:
            assert isinstance(n[k], str)
    for e in g["edges"]:
        assert set(e) == {"source", "target", "relation"}
    # cohort_label 仅类型+状态，不含 label_value；summary 为固定通用文案
    labels = [n for n in g["nodes"] if n["object"] == "cohort_label"]
    assert len(labels) == 2
    for n in labels:
        assert n["label"].startswith("队列标注：")
        assert "状态：" in n["summary"]
    # 日期精度：不返回带时分秒的时间戳（visit_time 本身为日期串）
    for n in g["nodes"]:
        if n["date"]:
            assert len(n["date"]) <= 10, f"日期精度过高：{n['date']}"
    # endoscopy 分级码可返回，但诊断/病理原文不返回
    endo = next(n for n in g["nodes"] if n["id"] == "endoscopy_exam:E1")
    assert "E3" in endo["summary"]
    assert "DIAGNOSIS_SECRET_TEXT" not in endo["summary"]


@pytest.mark.asyncio
async def test_resident_graph_success_audit_written(client, make_user_token, graph_factory):
    r = client.get("/api/ontology/residents/HPCV000001/graph",
                   headers=_auth(make_user_token, role="regulator", uid=9))
    assert r.status_code == 200
    rows = await _audit_rows(graph_factory)
    assert len(rows) == 1
    row = rows[0]
    assert row.status_code == 200
    assert row.method == "GET"
    assert row.target_user_id == "user_009"
    assert row.path == "/api/ontology/residents/HPCV000001/graph"
    assert row.reason.startswith("resident_graph:regulator:")
    assert row.token_present is True
    # 审计记录无 PHI（不含敏感哨兵值）
    joined = " ".join(str(getattr(row, c)) for c in
                      ("path", "reason", "target_user_id", "method", "client_ip"))
    for secret in (str(SECRET_AGE), SECRET_GENDER, SECRET_COMMUNITY,
                   SECRET_DIAG, SECRET_PATH, SECRET_LABEL_VALUE):
        assert secret not in joined


@pytest.mark.asyncio
async def test_audit_failure_returns_500(monkeypatch, graph_factory):
    """审计写入失败必须 500（禁止无痕读取）。"""
    from fastapi import HTTPException

    import app.routers.ontology as ontology_router

    class _FailingSession:
        def add(self, obj):
            self.obj = obj

        async def commit(self):
            raise RuntimeError("disk full")

        async def rollback(self):
            return None

    req = type("Req", (), {
        "method": "GET",
        "client": type("C", (), {"host": "127.0.0.1"})(),
    })()
    actor = {"public_id": "user_007", "role": "doctor", "demo_mode": False}
    with pytest.raises(HTTPException) as exc:
        await ontology_router._audit_resident_graph(
            _FailingSession(), req, actor, "HPCV000001",
            {"nodes": [1, 2], "edges": [1]},
        )
    assert exc.value.status_code == 500


def test_resident_graph_rate_limit_429(client, make_user_token):
    headers = _auth(make_user_token, role="doctor")
    for i in range(30):
        r = client.get("/api/ontology/residents/HPCV000001/graph", headers=headers)
        assert r.status_code == 200, f"第 {i + 1} 次应放行：{r.status_code} {r.text}"
    r = client.get("/api/ontology/residents/HPCV000001/graph", headers=headers)
    assert r.status_code == 429
    assert r.json()["detail"] == "请求过于频繁，请稍后再试"


def test_resident_graph_demo_mode_also_rate_limited(demo_client):
    for i in range(30):
        r = demo_client.get("/api/ontology/residents/HPCV000001/graph")
        assert r.status_code == 200
    r = demo_client.get("/api/ontology/residents/HPCV000001/graph")
    assert r.status_code == 429


@pytest.mark.asyncio
async def test_resident_graph_timing_benchmark(graph_factory):
    """耗时基准：本地夹具库（内存）下 p95 打印并断言（演示库目标 p95 < 500ms）。"""
    import time

    from app.services.ontology import graph as graph_mod

    samples: list[float] = []
    async with graph_factory() as session:
        for _ in range(20):
            t0 = time.perf_counter()
            g = await graph_mod.resident_graph(session, "HPCV000001")
            samples.append((time.perf_counter() - t0) * 1000)
            assert g is not None and g["supported"] is True
    ordered = sorted(samples)
    p95 = ordered[max(0, int(len(ordered) * 0.95) - 1)]
    print(f"\n[WP2 基准] resident_graph 样本 {len(samples)} 次，"
          f"p50={ordered[len(ordered) // 2]:.2f}ms，p95={p95:.2f}ms")
    assert p95 < 500, f"resident_graph p95 {p95:.2f}ms 超出 500ms 目标"
