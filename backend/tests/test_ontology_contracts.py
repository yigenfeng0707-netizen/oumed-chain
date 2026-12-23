"""WP5 契约门禁测试（Spec §3.2 / §3.6 / FR-11 / T5.8–T5.13）。

四类 CI 硬门禁（任何静默漂移 → 红）：
1. 列级覆盖（T5.8）：CDM 主表物理列必须被属性 source 映射，
   除去 SYSTEM_COLUMNS 显式白名单（每项注释理由）；HPCV 七对象保持 100%；
2. 关系覆盖（T5.9）：key 唯一、总数 35、端点合法、对象无孤立、
   resolver 覆盖、resolver_type 合法、每条边被规则引用或 propagation=False；
3. 术语合法性（T5.10）：term 仅 LOINC|ICD-10|自建 且在白名单内；
   SYSTEM:* 仅有 observation.name→LOINC:* 机制；自由文本置空；
4. schema 锁（T5.11）：data/ontology/schema.lock.json 与当前定义一致；
5. 任务契约（T5.12）：TASKS 合法、feature_schema 字段完整、
   T0/T1 混排 ADS 仍抛 TrainingLeakageError、load_ads_frame 裁 T2 不 500。

运行：python -m pytest tests/test_ontology_contracts.py -q --no-cov
"""

import json
import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models import Base  # noqa: E402
from app.services.ontology import CDM_OBJECTS, relations  # noqa: E402
from app.services.ontology.schema import (  # noqa: E402
    SYSTEM_COLUMNS,
    SCHEMA_VERSION,
    TASKS,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
LOCK_PATH = _REPO_ROOT / "data" / "ontology" / "schema.lock.json"
SEED_PATH = _REPO_ROOT / "data" / "ontology" / "terminology_seed.json"
ALLOWLIST_PATH = _REPO_ROOT / "data" / "ontology" / "coding_allowlist.json"

_HPCV_SEVEN = [
    ("cohort_resident", "HpcvResident"),
    ("screening_visit", "HpcvScreeningVisit"),
    ("endoscopy_exam", "HpcvEndoscopy"),
    ("eradication_treatment", "HpcvTreatment"),
    ("referral_followup", "HpcvFollowUp"),
    ("cohort_label", "HpcvLabel"),
    ("hpcv_cohort", "HpcvCohortRecord"),
]


def _model(table: str):
    for mapper in Base.registry.mappers:
        if mapper.class_.__tablename__ == table:
            return mapper.class_
    return None


def _sourced_columns(obj, table: str) -> set[str]:
    """属性 source 中指向该表的物理列（source 可含多表，如 job_id）。"""
    sourced: set[str] = set()
    for a in obj.attributes:
        for tbl, col in re.findall(r"([a-z_][a-z_0-9]*)\.([a-z_][a-z_0-9]*)", a.source):
            if tbl == table:
                sourced.add(col)
    return sourced


def _whitelist(table: str) -> set[str]:
    w = dict(SYSTEM_COLUMNS.get("*", {}))
    w.update(SYSTEM_COLUMNS.get(table, {}))
    return set(w)


# ---------------------------------------------------------------------------
# T5.8 列级覆盖
# ---------------------------------------------------------------------------

def test_column_level_coverage_all_cdm_tables():
    """T5.8：CDM 主表物理列 = 属性映射 ∪ SYSTEM_COLUMNS 白名单（逐项有理由）。"""
    gaps = []
    for obj_key, obj in CDM_OBJECTS.items():
        for table in obj.primary_tables:
            model = _model(table)
            assert model is not None, f"{obj_key}: 权威源表 {table} 无对应模型"
            physical = {c.name for c in model.__table__.columns}
            missing = physical - _sourced_columns(obj, table) - _whitelist(table)
            if missing:
                gaps.append(f"{obj_key} ({table}): {sorted(missing)}")
    assert not gaps, f"列级覆盖缺口（补映射或加 SYSTEM_COLUMNS 并注理由）：{gaps}"


def test_system_columns_whitelist_only_known_tables():
    """白名单条目的表必须真实存在（防改名后白名单悬空失效）。"""
    all_tables = set(Base.metadata.tables)
    ghost = set(SYSTEM_COLUMNS) - all_tables - {"*"}
    assert not ghost, f"SYSTEM_COLUMNS 指向不存在的表：{ghost}"


def test_system_columns_reasons_present():
    """白名单每项必须写理由（空字符串视为未说明）。"""
    for table, cols in SYSTEM_COLUMNS.items():
        for col, reason in cols.items():
            assert reason.strip(), f"SYSTEM_COLUMNS[{table!r}][{col!r}] 缺理由说明"


def test_hpcv_seven_objects_cover_all_physical_columns():
    """T5.8：HPCV 七对象保持物理列 100% 覆盖（训练契约完整性，防再退化）。"""
    import app.models as models

    for obj_key, model_name in _HPCV_SEVEN:
        obj = CDM_OBJECTS[obj_key]
        model = getattr(models, model_name)
        table = model.__tablename__
        sourced = {a.source.split(".")[-1] for a in obj.attributes
                   if a.source.startswith(f"{table}.")}
        physical = {c.name for c in model.__table__.columns} - {"created_at"}
        missing = physical - sourced
        assert not missing, f"{obj_key} 缺训练列: {sorted(missing)}"


# ---------------------------------------------------------------------------
# T5.9 关系覆盖
# ---------------------------------------------------------------------------

def test_relations_catalog_total_and_unique():
    """T5.9：key 唯一、总数 35（Spec §3.3 修正口径）。"""
    keys = [r.key for r in relations.CDM_RELATIONS]
    assert len(keys) == len(set(keys)), "关系 key 重复"
    assert len(keys) == 35, f"关系边总数应为 35，实际 {len(keys)}"


def test_relation_endpoints_defined_except_dynamic():
    """T5.9：非动态边端点必须在 CDM_OBJECTS（dynamic/target='*' 跳过）。"""
    for r in relations.CDM_RELATIONS:
        if r.dynamic or r.target == "*":
            continue
        assert r.source in CDM_OBJECTS, f"{r.key}.source 未定义: {r.source}"
        assert r.target in CDM_OBJECTS, f"{r.key}.target 未定义: {r.target}"


def test_no_isolated_objects():
    """T5.9：每个对象有入边或出边，或在 ISOLATED_EXEMPT 豁免（附原因）。"""
    for key in CDM_OBJECTS:
        has_edge = any(r.source == key or r.target == key
                       for r in relations.CDM_RELATIONS)
        if not has_edge:
            assert key in relations.ISOLATED_EXEMPT, f"孤立对象: {key}"
            assert relations.ISOLATED_EXEMPT[key].strip(), f"{key} 豁免缺原因"


def test_neighbor_resolver_coverage():
    """T5.9：非动态边必须有 resolver 实现或列入 NEIGHBOR_UNSUPPORTED。"""
    from app.services.ontology import graph

    for r in relations.CDM_RELATIONS:
        if r.dynamic or r.target == "*":
            continue
        supported = (r.source in graph.NEIGHBOR_RESOLVERS
                     or r.source in relations.NEIGHBOR_UNSUPPORTED)
        assert supported, f"{r.key}: 源对象 {r.source} 无邻接 resolver 且未豁免"


def test_resolver_type_legal():
    """T5.9：resolver_type ∈ {fk, soft, dynamic}。"""
    for r in relations.CDM_RELATIONS:
        assert r.resolver_type in ("fk", "soft", "dynamic"), \
            f"{r.key}: 非法 resolver_type {r.resolver_type!r}"
        if r.dynamic:
            assert r.resolver_type == "dynamic", f"{r.key}: dynamic 边须标 dynamic"


def test_every_edge_referenced_by_rule_or_non_propagating():
    """T5.9：每条边被传播规则引用，或 propagation=False（仅查询边）。"""
    from app.services.ontology.propagation import PROPAGATION_RULES

    referenced = {rk for rule in PROPAGATION_RULES for rk in rule.relations}
    for r in relations.CDM_RELATIONS:
        if r.key in referenced:
            continue
        assert not r.propagation, \
            f"{r.key}: 未被任何规则引用且参与传播（须接规则或标 propagation=False）"
        assert r.description.strip(), \
            f"{r.key}: propagation=False 查询边须在 description 说明用途"


# ---------------------------------------------------------------------------
# T5.10 术语合法性
# ---------------------------------------------------------------------------

def _seed_concepts() -> set[tuple[str, str]]:
    data = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    return {(c["system"], c["code"]) for c in data["concepts"]}


def _allowlist() -> set[tuple[str, str]]:
    data = json.loads(ALLOWLIST_PATH.read_text(encoding="utf-8"))
    return {(i["system"], i["code"]) for i in data["items"]}


def test_terms_format_system_and_existence():
    """T5.10：非空 term 匹配 SYSTEM:CODE / SYSTEM:*，体系合法且存在+白名单。"""
    concepts = _seed_concepts()
    allow = _allowlist()
    for obj_key, obj in CDM_OBJECTS.items():
        for a in obj.attributes:
            if not a.term:
                continue
            m = re.fullmatch(r"([A-Za-z一-鿿]+):(\*|[A-Za-z0-9.\-]+)", a.term)
            assert m, f"{obj_key}.{a.name}: term 格式非法 {a.term!r}"
            system, code = m.group(1), m.group(2)
            assert system in ("LOINC", "ICD-10", "自建"), \
                f"{obj_key}.{a.name}: 非法编码体系 {system!r}"
            if code == "*":
                continue
            assert (system, code) in concepts, \
                f"{obj_key}.{a.name}: term {a.term} 不在术语种子中"
            if system != "自建":
                assert (system, code) in allow, \
                    f"{obj_key}.{a.name}: 标准码 {a.term} 不在 coding_allowlist"


def test_system_wildcard_only_observation_name():
    """T5.10：SYSTEM:* 多态绑定仅 observation.name→LOINC:*（有 OBSERVATION_LOINC 机制）。"""
    from app.services.ontology.schema import OBSERVATION_LOINC

    for obj_key, obj in CDM_OBJECTS.items():
        for a in obj.attributes:
            if a.term.endswith(":*"):
                assert (obj_key, a.name) == ("observation", "name"), \
                    f"{obj_key}.{a.name}: 不允许 SYSTEM:* 绑定"
    assert len(OBSERVATION_LOINC) == 6


def test_free_text_terms_left_empty():
    """T5.10：自由文本诊断/描述不得伪造 ICD-10 绑定（term 置空）。"""
    assert CDM_OBJECTS["encounter"].attribute("diagnosis").term == ""
    assert CDM_OBJECTS["condition"].attribute("description").term == ""


# ---------------------------------------------------------------------------
# T5.11 schema 锁
# ---------------------------------------------------------------------------

def test_schema_lock_matches():
    """T5.11：锁文件与当前定义一致（防静默改定义不升版本/不记 changelog）。"""
    from app.services.ontology.schema import schema_fingerprint

    assert LOCK_PATH.exists(), f"锁文件缺失：{LOCK_PATH}"
    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    assert lock.get("schema_version") == SCHEMA_VERSION, \
        f"锁版本 {lock.get('schema_version')!r} != 当前 {SCHEMA_VERSION!r}"
    current = schema_fingerprint()
    assert lock.get("fingerprint") == current, \
        f"锁指纹与当前定义不一致：{lock.get('fingerprint')} != {current}"
    assert lock.get("updated_at"), "锁文件缺 updated_at"


# ---------------------------------------------------------------------------
# T5.12 任务契约
# ---------------------------------------------------------------------------

def test_tasks_registry_valid():
    """T5.12：TASKS 每个任务 time_point/label_types 合法。"""
    valid_points = {"T0", "T1", "T2"}
    assert len(TASKS) == 3
    for task, cfg in TASKS.items():
        assert cfg["feature_time_points"], f"{task}: feature_time_points 为空"
        assert set(cfg["feature_time_points"]) <= valid_points, \
            f"{task}: 非法时点 {cfg['feature_time_points']}"
        assert cfg["label_types"], f"{task}: label_types 为空"


def test_task_feature_schema_fields_complete():
    """T5.12：特征 schema 字段全部有 time_point/role（训练契约五元组完整）。"""
    from app.services.hpcv.training import _feature_schema, _task_feature_columns

    for task in TASKS:
        schema = _feature_schema(_task_feature_columns(task))
        assert schema, f"{task}: 特征 schema 为空"
        for f in schema:
            assert f["time_point"] in ("T0", "T1", "T2"), \
                f"{task}.{f['name']}: 缺 time_point"
            assert f["role"] in ("feature", "label", "neither"), \
                f"{task}.{f['name']}: 非法 role"
            # T0/T1 预测类任务的特征列不得含 T2（防泄漏的契约面）
            if "T2" not in TASKS[task]["feature_time_points"]:
                assert f["time_point"] != "T2", \
                    f"{task}: T2 特征 {f['name']} 未被裁剪"


def test_task_contract_hash_stable_and_sensitive():
    """T5.12：feature_contract_hash 同 schema 稳定、定义变化即变化。"""
    from app.services.hpcv.training import feature_contract_hash

    h1 = feature_contract_hash("gastric_risk_t0t1")
    h2 = feature_contract_hash("gastric_risk_t0t1")
    assert h1 == h2 and h1.startswith("sha256:")
    assert feature_contract_hash("endo_assist_t2") != h1


@pytest.mark.asyncio
async def test_t0t1_mixed_ads_still_raises_leakage():
    """T5.12：T0/T1 任务喂混排 T2 宽表仍严格抛 TrainingLeakageError（原语义不变）。"""
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    from app.models import Base, HpcvCohortRecord
    from app.services.hpcv.training import TrainingLeakageError, build_training_dataset

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with factory() as db:
            db.add(HpcvCohortRecord(id="HPCV000001", age_group="50-54", gender="男",
                                    symptom_score=35, test_count=1))
            await db.commit()
            rows = (await db.execute(
                __import__("sqlalchemy").select(HpcvCohortRecord))).scalars().all()
            import pandas as pd

            from app.services.hpcv.training import load_ads_frame

            df, _ = await load_ads_frame(db, "gastric_risk_t0t1")
            # 手工塞回 T2 列 → 混排宽表 → 必须抛错
            mixed = df.copy()
            mixed["treatment_history"] = [1] * len(rows)
            with pytest.raises(TrainingLeakageError, match="treatment_history"):
                build_training_dataset("gastric_risk_t0t1", mixed, None)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_load_ads_frame_trims_t2_no_error():
    """T5.12：load_ads_frame 裁剪 T2 列后 API 预览链路不 500（裁剪而非抛错）。"""
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    from app.models import Base, HpcvCohortRecord
    from app.services.hpcv import training

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with factory() as db:
            db.add(HpcvCohortRecord(id="HPCV000001", age_group="50-54", gender="男",
                                    symptom_score=35, test_count=1))
            await db.commit()
            assert (await db.execute(select(HpcvCohortRecord))).scalars().all()
            df, excluded = await training.load_ads_frame(db, "gastric_risk_t0t1")
            assert set(excluded) == {"treatment_history", "endoscopy_flag", "pathology_flag"}
            for col in excluded:
                assert col not in df.columns
            ds = training.build_training_dataset("gastric_risk_t0t1", df, None)
            assert ds["n_rows"] == 1  # labels=None 保持全量行口径；y 为空
            assert ds["y"].empty
    finally:
        await engine.dispose()
