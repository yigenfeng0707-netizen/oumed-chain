"""WP1 本体契约与训练 API 测试（Spec §4.1–§4.3，TODO T1.14–T1.18）。

覆盖：
- 对象详情契约字段（属性时点/角色/单位/值域/术语、schema_version、关系 resolver_type）；
- /meta 版本/指纹/计数/changelog；
- /training/tasks、/{task}/preview 聚合口径（n_ads_rows=1200、全 prelabel 时
  n_rows=0、label_gap 如实披露、excluded_t2_columns 裁剪 T2 且不 500、无行级泄漏）；
- certified 夹具下 n_certified_labels>0；
- 训练清单 POST/GET：读写均限四角色（DEMO_MODE=false 下 401/403/200）、
  created_by 取登录身份（伪造 body 无效）、排序/limit/未知任务 404/422/限流 429。

数据说明：夹具 certified 标签仅存于内存测试库（模拟数据），不写线上演示库。
"""

import os
import sys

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
    HpcvCohortRecord,
    HpcvLabel,
)
from app.services.ontology import schema  # noqa: E402
from app.services.ontology.schema import (  # noqa: E402
    CDM_OBJECTS,
    SCHEMA_VERSION,
    TASKS,
    schema_fingerprint,
)

N_ADS = 1200
TRAINING_ROLES = ("doctor", "regulator", "operator", "hospital_admin")


def _seed_rows(with_certified: bool = False) -> list:
    """构造 1200 居民 ADS + 每居民一条 prelabel 标签（可选注入 1 条 certified 夹具）。"""
    rows: list = []
    for i in range(1, N_ADS + 1):
        rid = f"HPCV{i:06d}"
        rows.append(HpcvCohortRecord(
            id=rid,
            age_group="50-54",
            gender="男" if i % 2 else "女",
            district_code="330302",
            community_code=f"C{i % 38:03d}",
            cohort_batch="B1",
            test_count=1 + (i % 3),
            symptom_score=i % 100,
            first_test_month="2026-01",
            latest_method="C13",
            latest_dob_value="12.0",
            latest_dpm_value="0",
            latest_judge="P" if i % 5 == 0 else "N",
            severity_grade=str(i % 4),
            push_level=str(1 + (i % 4)),
            retest_count=i % 2,
            infection_state="S2",
            state_basis="B2",
            treatment_history="否",
            endoscopy_flag="否",
            endoscopy_class="",
            pathology_flag="否",
            cancer_flag="否",
            push_flag="否",
            respond_flag="",
            visit_status="",
            auth_complete="是",
            valid_person="是",
            dataset_version="GV1.0",
        ))
        rows.append(HpcvLabel(
            id=f"L{i:06d}",
            resident_id=rid,
            label_type="感染状态" if i % 2 else "内镜分级",
            label_value="S2" if i % 2 else "E3",
            pre_label="S2" if i % 2 else "E3",
            status="prelabel",
            label_class="C",
        ))
    if with_certified:
        # 测试夹具注入（模拟数据，仅存在于内存库，绝不写线上演示库）
        rows.append(HpcvLabel(
            id="LCERT000001",
            resident_id="HPCV000001",
            label_type="感染状态",
            label_value="S3",
            pre_label="S2",
            status="certified",
            label_class="A",
            annotator_1="RULE",
            annotator_2="doctor_a",
        ))
    return rows


async def _make_factory(with_certified: bool = False):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        session.add_all(_seed_rows(with_certified))
        await session.commit()
    return engine, factory


@pytest_asyncio.fixture
async def plain_factory():
    engine, factory = await _make_factory(False)
    yield factory
    await engine.dispose()


@pytest_asyncio.fixture
async def certified_factory():
    engine, factory = await _make_factory(True)
    yield factory
    await engine.dispose()


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    import app.routers.ontology as ontology_router

    ontology_router.reset_rate_limits()
    yield
    ontology_router.reset_rate_limits()


def _client(monkeypatch, factory):
    """TestClient + 覆盖 get_db；deps 越权审计重定向到测试内存库（避免污染本地库）。"""
    monkeypatch.setattr("app.database.async_session", factory)

    async def override_get_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app)


@pytest.fixture
def plain_client(monkeypatch, plain_factory):
    client = _client(monkeypatch, plain_factory)
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
def certified_client(monkeypatch, certified_factory):
    client = _client(monkeypatch, certified_factory)
    yield client
    app.dependency_overrides.clear()


def _headers(make_user_token, role: str = "doctor", uid: int = 7) -> dict:
    return {"X-User-Token": make_user_token(role=role, uid=uid)}


def _walk_keys(node, found: set[str]):
    if isinstance(node, dict):
        for k, v in node.items():
            found.add(str(k))
            _walk_keys(v, found)
    elif isinstance(node, list):
        for item in node:
            _walk_keys(item, found)
    return found


# ---------------------------------------------------------------------------
# T1.14 / T1.15 对象详情契约与 /meta
# ---------------------------------------------------------------------------

def test_object_detail_contract_fields(plain_client):
    resp = plain_client.get("/api/ontology/objects/cohort_label")
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema_version"] == SCHEMA_VERSION
    attrs = {a["name"]: a for a in body["attributes"]}
    st = attrs["status"]
    assert st["role"] == "neither" and st["value_domain"] == ""
    assert "certified" in st["description"]
    for f in ("time_point", "role", "unit", "value_domain", "term"):
        assert f in st
    enc_detail = plain_client.get("/api/ontology/objects/encounter").json()
    assert "resolver_type" in enc_detail["relations_out"][0]
    assert "dynamic" in enc_detail["relations_out"][0]
    assert "resolver_type" in enc_detail["relations_in"][0]

    obs = plain_client.get("/api/ontology/objects/observation").json()
    obs_attrs = {a["name"]: a for a in obs["attributes"]}
    assert obs_attrs["name"]["term"] == "LOINC:*"

    enc = plain_client.get("/api/ontology/objects/encounter").json()
    enc_attrs = {a["name"]: a for a in enc["attributes"]}
    assert enc_attrs["diagnosis"]["term"] == ""
    cond = plain_client.get("/api/ontology/objects/condition").json()
    cond_attrs = {a["name"]: a for a in cond["attributes"]}
    assert cond_attrs["description"]["term"] == ""


def test_meta_contract(plain_client):
    resp = plain_client.get("/api/ontology/meta")
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema_version"] == SCHEMA_VERSION == "3.0"
    assert body["fingerprint"].startswith("sha256:")
    assert body["fingerprint"] == schema_fingerprint()
    assert body["counts"]["objects"] == len(CDM_OBJECTS)
    assert body["counts"]["attributes"] == sum(len(o.attributes) for o in CDM_OBJECTS.values())
    from app.services.ontology import relations
    assert body["counts"]["relations"] == len(relations.CDM_RELATIONS)
    versions = [c["version"] for c in body["changelog"]]
    assert "3.0" in versions
    assert schema.SCHEMA_CHANGELOG[-1][0] == "3.0"


# ---------------------------------------------------------------------------
# T1.16 / T1.17 训练任务与预览契约
# ---------------------------------------------------------------------------

def test_training_tasks_catalog(plain_client):
    resp = plain_client.get("/api/ontology/training/tasks")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ontology_version"] == "3.0"
    keys = [t["key"] for t in body["tasks"]]
    assert keys == list(TASKS)
    assert len(body["tasks"]) == 3
    risk = next(t for t in body["tasks"] if t["key"] == "gastric_risk_t0t1")
    assert risk["title"] == TASKS["gastric_risk_t0t1"]["title"]
    assert risk["feature_time_points"] == ["T0", "T1"]
    assert risk["label_types"] == ["感染状态"]
    assert "test_judge" in risk["exclude_features"]


def test_training_preview_real_path_no_certified(plain_client, make_user_token):
    resp = plain_client.get("/api/ontology/training/tasks/gastric_risk_t0t1/preview",
                            headers=_headers(make_user_token))
    assert resp.status_code == 200
    body = resp.json()
    assert body["task"] == "gastric_risk_t0t1"
    assert body["ontology_version"] == "3.0"
    assert body["feature_contract_hash"].startswith("sha256:")
    from app.services.hpcv.training import feature_contract_hash
    assert body["feature_contract_hash"] == feature_contract_hash("gastric_risk_t0t1")
    assert body["n_ads_rows"] == N_ADS
    assert body["n_rows"] == 0  # 全 prelabel：不可训练，禁止写成 1200
    assert body["n_certified_labels"] == 0
    assert body["label_status_counts"] == {"prelabel": N_ADS, "annotated": 0,
                                           "arbitrating": 0, "certified": 0}
    assert "prelabel" in body["label_gap"] and "0/" in body["label_gap"]
    assert body["leakage_check"] == "passed"
    assert body["n_features"] == len(body["feature_schema"]) > 0
    for item in body["feature_schema"]:
        assert set(item) == {"name", "time_point", "role", "unit",
                             "value_domain", "term"}
        assert item["role"] == "feature"
    # T0/T1 任务裁剪 T2 特征列且不 500
    assert set(body["excluded_t2_columns"]) == {
        "treatment_history", "endoscopy_flag", "pathology_flag"}

    # 严禁泄漏行级数据 / 标签明文 / resident_id 列表
    keys = _walk_keys(body, set())
    for forbidden in ("X", "y", "resident_id", "label_value", "label_id",
                      "pre_label", "annotator_2"):
        assert forbidden not in keys
    assert "HPCV000001" not in resp.text
    assert "S3" not in str(body["label_status_counts"])


def test_training_preview_outcome_and_t2_tasks(plain_client, make_user_token):
    h = _headers(make_user_token)
    outcome = plain_client.get(
        "/api/ontology/training/tasks/gastric_outcome_t0t1/preview", headers=h)
    assert outcome.status_code == 200
    ob = outcome.json()
    assert ob["n_certified_labels"] == 0 and ob["n_rows"] == 0
    assert set(ob["excluded_t2_columns"]) == {
        "treatment_history", "endoscopy_flag", "pathology_flag"}

    t2 = plain_client.get(
        "/api/ontology/training/tasks/endo_assist_t2/preview", headers=h)
    assert t2.status_code == 200
    tb = t2.json()
    assert tb["excluded_t2_columns"] == []
    assert tb["n_ads_rows"] == N_ADS and tb["n_rows"] == 0
    names = {f["name"] for f in tb["feature_schema"]}
    assert {"treatment_history", "endoscopy_flag", "pathology_flag"} <= names
    assert tb["n_features"] == len(names) > len(
        plain_client.get("/api/ontology/training/tasks/gastric_risk_t0t1/preview",
                         headers=h).json()["feature_schema"])


def test_training_preview_certified_fixture(certified_client, make_user_token):
    resp = certified_client.get(
        "/api/ontology/training/tasks/gastric_risk_t0t1/preview",
        headers=_headers(make_user_token))
    assert resp.status_code == 200
    body = resp.json()
    assert body["n_certified_labels"] == 1
    assert body["n_rows"] == 1  # 仅 HPCV000001 有 certified 标签可训练
    assert body["label_status_counts"]["certified"] == 1
    assert body["label_status_counts"]["prelabel"] == N_ADS
    assert "HPCV000001" not in resp.text


def test_training_preview_unknown_task_404(plain_client, make_user_token):
    resp = plain_client.get("/api/ontology/training/tasks/no_such_task/preview",
                            headers=_headers(make_user_token))
    assert resp.status_code == 404
    assert resp.json()["detail"] == "未知训练任务：no_such_task"


def test_training_preview_strict_mode_roles(plain_client, strict_mode, make_user_token):
    path = "/api/ontology/training/tasks/gastric_risk_t0t1/preview"
    assert plain_client.get(path).status_code == 401
    assert plain_client.get(path, headers=_headers(make_user_token, "member", 2)
                            ).status_code == 403
    # 四角色均可预览；未知任务 404
    for uid, role in enumerate(TRAINING_ROLES, start=10):
        resp = plain_client.get(
            "/api/ontology/training/tasks/endo_assist_t2/preview",
            headers=_headers(make_user_token, role, uid))
        assert resp.status_code == 200, f"{role} 应可预览"
    assert plain_client.get(
        "/api/ontology/training/tasks/nope/preview",
        headers=_headers(make_user_token, "doctor", 10)).status_code == 404


# ---------------------------------------------------------------------------
# T1.18 训练清单：写/读权限、created_by、排序、限流、持久化
# ---------------------------------------------------------------------------

def test_manifest_strict_mode_read_write_four_roles(plain_client, strict_mode,
                                                    make_user_token):
    # 未登录 401；普通 member 读写均 403
    assert plain_client.post("/api/ontology/training/manifests",
                             json={"task": "gastric_risk_t0t1"}).status_code == 401
    assert plain_client.get("/api/ontology/training/manifests").status_code == 401
    member = _headers(make_user_token, "member", 2)
    assert plain_client.post("/api/ontology/training/manifests",
                             json={"task": "gastric_risk_t0t1"},
                             headers=member).status_code == 403
    assert plain_client.get("/api/ontology/training/manifests",
                            headers=member).status_code == 403

    # 四角色写 201 且读 200
    for uid, role in enumerate(TRAINING_ROLES, start=20):
        h = _headers(make_user_token, role, uid)
        created = plain_client.post(
            "/api/ontology/training/manifests",
            json={"task": "gastric_risk_t0t1", "dataset_version": "GV1.0"},
            headers=h)
        assert created.status_code == 201, f"{role} 应可创建清单"
        listed = plain_client.get("/api/ontology/training/manifests", headers=h)
        assert listed.status_code == 200
        assert listed.json()["items"]


def test_manifest_created_by_uses_login_identity(plain_client, strict_mode,
                                                 make_user_token, plain_factory):
    h = _headers(make_user_token, "doctor", 7)
    resp = plain_client.post(
        "/api/ontology/training/manifests",
        json={"task": "gastric_risk_t0t1", "dataset_version": "GV1.0",
              "created_by": "FAKE-HACKER"},
        headers=h)
    assert resp.status_code == 201
    body = resp.json()
    assert body["created_by"] == "user_007"
    assert body["task"] == "gastric_risk_t0t1"
    assert body["ontology_version"] == "3.0"
    assert body["feature_contract_hash"].startswith("sha256:")
    assert body["n_rows"] == 0
    assert body["n_features"] == len(body["feature_schema"]) > 0
    assert body["dataset_version"] == "GV1.0"
    assert body["created_at"]
    # 不写行级数据（响应/落库均只有聚合与 schema）
    keys = _walk_keys(body, set())
    assert not ({"X", "y", "resident_id", "label_value"} & keys)

    listed = plain_client.get("/api/ontology/training/manifests", headers=h)
    assert listed.status_code == 200
    item = listed.json()["items"][0]
    assert item["id"] == body["id"]
    assert item["created_by"] == "user_007"
    assert "HPCV000001" not in str(item)
    assert "HPCV000001" not in (item["feature_schema"] or "")


def test_manifest_validation_sort_filter_limit(plain_client, strict_mode,
                                               make_user_token):
    h = _headers(make_user_token, "operator", 31)
    # 未知任务 404；缺 task 422
    r404 = plain_client.post("/api/ontology/training/manifests",
                             json={"task": "no_such_task"}, headers=h)
    assert r404.status_code == 404
    assert r404.json()["detail"] == "未知训练任务：no_such_task"
    assert plain_client.post("/api/ontology/training/manifests", json={},
                             headers=h).status_code == 422

    first = plain_client.post("/api/ontology/training/manifests",
                              json={"task": "gastric_risk_t0t1"}, headers=h).json()
    second = plain_client.post("/api/ontology/training/manifests",
                               json={"task": "endo_assist_t2"}, headers=h).json()
    assert second["id"] > first["id"]

    items = plain_client.get("/api/ontology/training/manifests", headers=h).json()["items"]
    assert [i["id"] for i in items] == [second["id"], first["id"]]
    by_task = plain_client.get(
        "/api/ontology/training/manifests?task=endo_assist_t2", headers=h).json()["items"]
    assert [i["id"] for i in by_task] == [second["id"]]
    one = plain_client.get("/api/ontology/training/manifests?limit=1", headers=h).json()
    assert len(one["items"]) == 1 and one["items"][0]["id"] == second["id"]
    assert plain_client.get("/api/ontology/training/manifests?limit=0",
                            headers=h).status_code == 422
    assert plain_client.get("/api/ontology/training/manifests?limit=101",
                            headers=h).status_code == 422


def test_training_api_rate_limits(plain_client, monkeypatch, make_user_token):
    """限流（DEMO 模式也生效）：预览与清单写超限返回 429 固定文案。"""
    import app.routers.ontology as ontology_router

    assert ontology_router._PREVIEW_RATE_LIMIT == 30
    assert ontology_router._MANIFEST_WRITE_RATE_LIMIT == 30
    monkeypatch.setattr(ontology_router, "_PREVIEW_RATE_LIMIT", 2)
    monkeypatch.setattr(ontology_router, "_MANIFEST_WRITE_RATE_LIMIT", 2)
    ontology_router.reset_rate_limits()
    h = _headers(make_user_token, "doctor", 41)
    for _ in range(2):
        assert plain_client.get(
            "/api/ontology/training/tasks/gastric_risk_t0t1/preview",
            headers=h).status_code == 200
    r = plain_client.get("/api/ontology/training/tasks/gastric_risk_t0t1/preview",
                         headers=h)
    assert r.status_code == 429 and r.json()["detail"] == "请求过于频繁，请稍后再试"

    for _ in range(2):
        assert plain_client.post("/api/ontology/training/manifests",
                                 json={"task": "gastric_risk_t0t1"},
                                 headers=h).status_code == 201
    r2 = plain_client.post("/api/ontology/training/manifests",
                           json={"task": "gastric_risk_t0t1"}, headers=h)
    assert r2.status_code == 429 and r2.json()["detail"] == "请求过于频繁，请稍后再试"


def test_meta_and_tasks_require_session_in_strict_mode(plain_client, strict_mode,
                                                       make_user_token):
    for path in ("/api/ontology/meta", "/api/ontology/training/tasks",
                 "/api/ontology/objects/patient"):
        assert plain_client.get(path).status_code == 401
        ok = plain_client.get(path, headers=_headers(make_user_token, "member", 3))
        assert ok.status_code == 200
