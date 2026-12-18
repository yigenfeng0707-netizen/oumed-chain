"""P0-1 CDM 本体层测试（app/services/ontology/）：

验收标准（对标 docs/FDP对标升级改造计划.md P0-1）：
- 映射注册表覆盖 SQLAlchemy 元数据 100% 数据表（新增表未登记 → 测试红，CI 硬校验）；
- 登记条目无悬空（防改名）、目标对象已定义、kind 合法；
- 对象属性全部带权威来源；派生/外部对象 kind 正确；
- 关系边引用已定义对象、key 唯一；
- 患者跨域图谱（就诊/用药/脑电/影像/泛癌/档案/授权/参保）拼装正确；
- 邻接查询（encounter→患者+诊断、product→交易→支付）正确；
- /api/ontology 路由全端点行为。
"""

import os
import sys
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, User  # noqa: E402
from app.services.ontology import CDM_OBJECTS, graph, mapping, relations  # noqa: E402


# ---------------------------------------------------------------------------
# 映射注册表 CI 硬校验
# ---------------------------------------------------------------------------

def test_mapping_covers_100_percent_of_tables():
    """验收硬校验：模型全部表必须在映射注册表登记（新增表未登记 → 红）。"""
    tables = {t for t in Base.metadata.tables}
    assert tables, "模型元数据为空？"
    missing = mapping.missing_table_mappings(tables)
    assert not missing, f"以下表未登记 CDM 映射：{missing}"


def test_mapping_has_no_ghost_entries():
    """反向校验：登记的表必须真实存在（防改名悬空）。"""
    tables = {t for t in Base.metadata.tables}
    ghosts = mapping.ghost_mappings(tables)
    assert not ghosts, f"映射悬空条目（模型中已不存在）：{ghosts}"


def test_mapping_validation_clean():
    """全量校验：缺失/悬空/目标对象未定义/kind 非法全部为零。"""
    tables = {t for t in Base.metadata.tables}
    errors = mapping.mapping_errors(tables)
    assert errors == {}, f"映射注册表校验失败：{errors}"


def test_new_table_would_fail_ci():
    """负向演示：新增表未登记映射时，校验器必须报出（CI 机制自身有效）。"""
    tables = {t for t in Base.metadata.tables} | {"brand_new_table"}
    missing = mapping.missing_table_mappings(tables)
    assert "brand_new_table" in missing


def test_every_table_mapped_to_object_or_infrastructure():
    """42 张表：非基础设施表必须指向对象；基础设施表不得指向对象。"""
    for table, m in mapping.registry().items():
        if m.kind == "infrastructure":
            assert m.object_key is None, f"{table} 基础设施表不应指向对象"
        else:
            assert m.object_key in CDM_OBJECTS, f"{table} 指向未定义对象 {m.object_key}"


def test_external_sources_registered():
    """联邦 EHR 外部源已登记（P0-2 将经 mapper 归一为 encounter/observation）。"""
    assert "federation_ehr" in mapping.EXTERNAL_SOURCES


# ---------------------------------------------------------------------------
# 对象与关系一致性
# ---------------------------------------------------------------------------

def test_objects_have_attributes_with_source():
    """每个对象 ≥1 个属性，属性全部带权威来源（同一套定义可追溯）。"""
    for key, obj in CDM_OBJECTS.items():
        assert obj.attributes, f"对象 {key} 无属性定义"
        for a in obj.attributes:
            assert a.source, f"{key}.{a.name} 缺权威来源 source"
            assert a.dtype in {"string", "int", "float", "bool", "datetime", "json"}, \
                f"{key}.{a.name} 非法 dtype {a.dtype}"


def test_object_kinds_consistent():
    """entity 对象必须有权威源表；derived/external 对象无源表。"""
    for key, obj in CDM_OBJECTS.items():
        if obj.kind == "entity":
            assert obj.primary_tables, f"entity 对象 {key} 无权威源表"
        else:
            assert not obj.primary_tables, f"{obj.kind} 对象 {key} 不应有源表"
    assert CDM_OBJECTS["condition"].kind == "derived"
    assert CDM_OBJECTS["observation"].kind == "external"


def test_relations_reference_defined_objects():
    for r in relations.CDM_RELATIONS:
        assert r.source in CDM_OBJECTS, f"关系 {r.key} 源对象 {r.source} 未定义"
        if r.dynamic or r.target == "*":
            # 动态边（WP2）：target="*" 由实例字段解析，不做静态目标校验
            continue
        assert r.target in CDM_OBJECTS, f"关系 {r.key} 目标对象 {r.target} 未定义"
        assert r.cardinality in {"1:1", "1:N", "N:1", "N:M"}


def test_relations_catalog_total_35_and_removed_keys_absent():
    """WP2 关系口径：总数 35；已删除的 5 条无桥键/未核定边不得再加入。"""
    keys = {r.key for r in relations.CDM_RELATIONS}
    assert len(relations.CDM_RELATIONS) == 35
    removed = {"screening_endoscopy", "screening_followup",
               "treatment_retest_screening", "condition_term", "medication_term"}
    assert keys.isdisjoint(removed), f"已删除关系不得回归：{sorted(keys & removed)}"
    for added in ("followup_endoscopy", "endoscopy_label", "cohort_label_ads",
                  "patient_governed_record", "product_exchange_app",
                  "observation_term", "propagation_event_source"):
        assert added in keys, f"缺少 WP2 新增关系 {added}"


def test_relation_keys_unique():
    keys = relations.relation_keys()
    assert len(keys) == len(set(keys)), "关系 key 重复"


def test_patient_relations_complete():
    """患者对象的出边覆盖全部 10 个患者归属域。"""
    outs = {r.target for r in relations.relations_from("patient")}
    for target in ("encounter", "medication", "coverage", "authorization", "eeg_session",
                   "imaging_study", "cancer_assessment", "archive_document",
                   "archive_record", "archive_attachment"):
        assert target in outs, f"patient 缺少到 {target} 的关系边"


# ---------------------------------------------------------------------------
# 图谱查询（内存库）
# ---------------------------------------------------------------------------

async def _fresh_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, class_=AsyncSession,
                              expire_on_commit=False)(), engine


async def _seed(session):
    from app.models import (
        BodyArchiveFile,
        BodyDocument,
        BodyRecord,
        CancerPredictionRecord,
        DataAuthorization,
        DataProduct,
        DataTransaction,
        EEGRecord,
        ImagingRecord,
        InsuranceRecord,
        MedicalRecord,
        MedicationRecord,
        PaymentOrder,
    )

    session.add(User(id=1, name="张阿姨", age=62, gender="女", city="杭州",
                     insurance_type="职工医保", employee_status="退休"))
    await session.commit()

    session.add(MedicalRecord(id=11, user_id=1, date=datetime(2026, 9, 1),
                              hospital="A_三甲医院", department="心内科",
                              diagnosis="心力衰竭", visit_type="门诊",
                              total_cost=1200.0, reimbursed_amount=800.0))
    session.add(MedicationRecord(id=21, user_id=1, date=datetime(2026, 9, 2),
                                 medication_name="呋塞米", category="利尿剂",
                                 quantity=3, unit_price=12.5, is_chronic=True))
    session.add(InsuranceRecord(id=31, user_id=1, year=2026, month=9,
                                base_amount=5000.0, personal_amount=500.0, company_amount=1000.0))
    session.add(DataAuthorization(id=41, user_id=1, data_type="用药记录",
                                  authorized_agent="健康卫士Agent",
                                  authorized_at=datetime(2026, 9, 1),
                                  expires_at=datetime(2027, 9, 1, tzinfo=UTC),
                                  is_active=True))
    session.add(EEGRecord(id=51, user_id=1, session_id="sess-eeg-1",
                          mental_state="calm", mental_state_label="平静",
                          avg_band_powers="{}", metrics="{}", alert_count=1))
    session.add(ImagingRecord(id=61, user_id=1, study_id="study-ct-1",
                              study_type="CT", findings="[]"))
    session.add(CancerPredictionRecord(id=71, user_id=1, result="{}"))
    doc = BodyDocument(id=81, user_id=1, filename="出院记录.pdf", doc_kind="病历文本",
                       extracted_text="出院记录原文")
    session.add(doc)
    session.add(BodyRecord(id=82, user_id=1, organ="心脏", description="活动后胸闷",
                           source_type="upload", source_label="病历文本",
                           document_id=81))
    session.add(BodyArchiveFile(id=83, user_id=1, stored_name="f83.pdf",
                                filename="报告.pdf", mime_type="application/pdf",
                                size_bytes=1024, content=b"%PDF-fake"))
    session.add(DataProduct(id="prod-1", name="心衰队列", provider="A_三甲医院",
                            data_type="数据集", price=120000))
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


@pytest.mark.asyncio
async def test_patient_graph_cross_domain(db):
    """患者图谱：跨域节点齐备 + 患者主干边 + 派生边 + 文档-条目边。"""
    g = await graph.patient_graph(db, "1")
    assert g["patient"]["name"] == "张阿姨"
    objs = g["counts"]
    for expected in ("patient", "encounter", "condition", "medication", "coverage",
                     "authorization", "eeg_session", "imaging_study", "cancer_assessment",
                     "archive_document", "archive_record", "archive_attachment"):
        assert objs.get(expected, 0) >= 1, f"图谱缺 {expected} 节点"
    rels = set(g["relations_used"])
    for r in ("patient_encounter", "encounter_condition", "patient_medication",
              "patient_coverage", "patient_authorization", "patient_eeg",
              "patient_imaging", "patient_cancer", "patient_archive_document",
              "document_record", "archive_record_condition", "patient_archive_attachment"):
        assert r in rels, f"图谱缺关系边 {r}"
    # 患者主干：patient → encounter:11
    assert any(e["source"] == "patient:1" and e["target"] == "encounter:11"
               for e in g["edges"])


@pytest.mark.asyncio
async def test_patient_graph_unknown_user(db):
    assert await graph.patient_graph(db, "999") == {}
    assert await graph.patient_graph(db, "not-a-number") == {}


@pytest.mark.asyncio
async def test_neighbors_encounter(db):
    g = await graph.neighbors(db, "encounter", "11")
    targets = {n["id"] for n in g["nodes"]}
    assert "patient:1" in targets
    assert any(n["object"] == "condition" for n in g["nodes"])
    assert "patient_encounter" in g["relations_used"]


@pytest.mark.asyncio
async def test_neighbors_data_product_chain(db):
    g = await graph.neighbors(db, "data_product", "prod-1")
    targets = {n["id"] for n in g["nodes"]}
    assert "transaction:tx-1" in targets
    assert "payment_order:OM-TEST-1" in targets
    assert "product_transaction" in g["relations_used"]
    assert "transaction_payment" in g["relations_used"]


@pytest.mark.asyncio
async def test_object_counts(db):
    rows = await graph.object_counts(db)
    by_key = {r["key"]: r for r in rows}
    assert len(rows) == len(CDM_OBJECTS)
    assert by_key["encounter"]["count"] == 1
    assert by_key["federation_job"]["count"] == 0
    assert by_key["patient"]["count"] == 1


@pytest.mark.asyncio
async def test_object_counts_covers_exchange_and_propagation(db):
    """对象目录计数必须覆盖 exchange_applications / propagation_events（防漏登记 _COUNT_TABLEs）。"""
    from app.models import ExchangeApplication, PropagationEvent

    db.add(ExchangeApplication(id="app-1", app_name="测试应用", provider="A_三甲医院",
                               status="certified"))
    db.add(PropagationEvent(id="evt-1", event_type="encounter.cancelled",
                            source_object="encounter:1", status="executed"))
    await db.commit()
    by_key = {r["key"]: r for r in await graph.object_counts(db)}
    assert by_key["exchange_app"]["count"] == 1
    assert by_key["propagation_event"]["count"] == 1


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


def test_router_objects_catalog(client):
    resp = client.get("/api/ontology/objects")
    assert resp.status_code == 200
    body = resp.json()
    keys = {o["key"] for o in body["objects"]}
    assert {"patient", "encounter", "federation_job"} <= keys
    assert body["relation_count"] == len(relations.CDM_RELATIONS)


def test_router_object_detail(client):
    resp = client.get("/api/ontology/objects/encounter")
    assert resp.status_code == 200
    body = resp.json()
    attrs = {a["name"] for a in body["attributes"]}
    assert {"encounter_id", "patient_id", "diagnosis"} <= attrs
    assert any(r["key"] == "encounter_condition" for r in body["relations_out"])


def test_router_object_detail_404(client):
    assert client.get("/api/ontology/objects/nope").status_code == 404


def test_router_mappings(client):
    resp = client.get("/api/ontology/mappings")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["mappings"]) == 47  # P3 术语四表 + WP1 训练清单表入册
    assert body["validation"] == {}
    assert "federation_ehr" in body["external_sources"]


def test_router_relations(client):
    resp = client.get("/api/ontology/relations")
    assert resp.status_code == 200
    keys = {r["key"] for r in resp.json()}
    assert "patient_encounter" in keys


def test_router_patient_graph(client):
    resp = client.get("/api/ontology/patients/1/graph")
    assert resp.status_code == 200
    g = resp.json()
    assert g["patient"]["name"] == "张阿姨"
    assert g["counts"].get("encounter") == 1


def test_router_patient_graph_404(client):
    assert client.get("/api/ontology/patients/999/graph").status_code == 404


def test_router_neighbors(client):
    resp = client.get("/api/ontology/objects/encounter/neighbors/11")
    assert resp.status_code == 200
    assert "patient:1" in {n["id"] for n in resp.json()["nodes"]}


def test_router_neighbors_unknown_object(client):
    assert client.get("/api/ontology/objects/nope/neighbors/1").status_code == 404


# ---------------------------------------------------------------------------
# P0 训练契约：HPCV 七对象全列覆盖 + time_point/role 元数据完整性
# ---------------------------------------------------------------------------

def test_hpcv_objects_cover_all_physical_columns():
    """P0-2：HPCV 七对象必须覆盖物理表全部列（训练契约完整性，防再退化）。"""
    from app.models import (HpcvCohortRecord, HpcvEndoscopy, HpcvFollowUp,
                            HpcvLabel, HpcvResident, HpcvScreeningVisit,
                            HpcvTreatment)
    from app.services.ontology.schema import CDM_OBJECTS

    pairs = [("cohort_resident", HpcvResident),
             ("screening_visit", HpcvScreeningVisit),
             ("endoscopy_exam", HpcvEndoscopy),
             ("eradication_treatment", HpcvTreatment),
             ("referral_followup", HpcvFollowUp),
             ("cohort_label", HpcvLabel),
             ("hpcv_cohort", HpcvCohortRecord)]
    for obj_key, model in pairs:
        obj = CDM_OBJECTS[obj_key]
        table = model.__tablename__
        # 按「权威来源」比对：CDM 属性名可与物理列名不同（如 resident_id ← id）
        sourced = {a.source.split(".")[-1] for a in obj.attributes
                   if a.source.startswith(f"{table}.")}
        physical = {c.name for c in model.__table__.columns} - {"created_at"}
        missing = physical - sourced
        assert not missing, f"{obj_key} 缺训练列: {sorted(missing)}"


def test_hpcv_training_contract_metadata():
    """P0-1：训练关键属性必须带 time_point/role 元数据（防泄漏的语义基础）。"""
    from app.services.ontology.schema import CDM_OBJECTS

    # 真症状特征必须是 T0（B5：症状因子不得用检测严重度代理）
    symptom = CDM_OBJECTS["screening_visit"].attribute("symptom_score")
    assert symptom.time_point == "T0" and symptom.role == "feature"
    # 结局列必须是 T2 + label（B1：宽表 T2 混排的语义标记）
    cancer = CDM_OBJECTS["hpcv_cohort"].attribute("cancer_flag")
    assert cancer.time_point == "T2" and cancer.role == "label"
    endo = CDM_OBJECTS["hpcv_cohort"].attribute("endoscopy_class")
    assert endo.time_point == "T2" and endo.role == "label"
    # 检测判定必须标注 T1 + 循环警告（B7：特征-标签循环）
    judge = CDM_OBJECTS["screening_visit"].attribute("test_judge")
    assert judge.time_point == "T1" and "循环" in judge.description
    # 标签状态机进本体（B3：训练可用性门）
    status = CDM_OBJECTS["cohort_label"].attribute("status")
    assert "certified" in status.value_domain or "certified" in status.description


def test_schema_term_bindings_updated():
    """WP4 T4.16/T4.17：仅 observation.name 用 LOINC:*；自由文本置空；HPCV 可绑定属性用 自建:CODE。"""
    from app.services.ontology.schema import CDM_OBJECTS

    assert CDM_OBJECTS["observation"].attribute("name").term == "LOINC:*"
    assert CDM_OBJECTS["encounter"].attribute("diagnosis").term == ""
    assert CDM_OBJECTS["condition"].attribute("description").term == ""
    assert CDM_OBJECTS["screening_visit"].attribute("test_method").term == "自建:TEST-METHOD"
    assert CDM_OBJECTS["endoscopy_exam"].attribute("endo_class").term == "自建:ENDO-GRADE"
    assert CDM_OBJECTS["endoscopy_exam"].attribute("atrophy_type").term == "自建:ATROPHY-TYPE"
    assert CDM_OBJECTS["eradication_treatment"].attribute("regimen").term == "自建:REGIMEN-TYPE"
    assert CDM_OBJECTS["referral_followup"].attribute("visit_status").term == "自建:VISIT-STATUS"
    assert CDM_OBJECTS["hpcv_cohort"].attribute("infection_state").term == "自建:INFECT-STATE"
    # 组合值域（感染状态/内镜分级）不绑定单一 term，留空豁免
    assert CDM_OBJECTS["cohort_label"].attribute("label_type").term == ""
    assert CDM_OBJECTS["cohort_label"].attribute("label_value").term == ""


def test_ontology_schema_version():
    """P0-7 / WP5：本体自版本化（训练产物引用 ontology_version）。"""
    from app.services.ontology import schema
    assert schema.SCHEMA_VERSION == "3.0"
    assert len(schema.SCHEMA_CHANGELOG) >= 4
    assert schema.SCHEMA_CHANGELOG[-1][0] == "3.0"
    assert schema.OBSERVATION_LOINC["systolic_bp"] == "8480-6"
