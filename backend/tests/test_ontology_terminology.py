"""WP4 术语种子扩充 / 白名单校验 / 术语服务与 API 测试（Spec §3.4/§4.5/§5.5，TODO T4.19–T4.23）。

覆盖：
- 种子幂等（连续加载两次统计正确、行数不增）与数量断言
  （概念≥60、同义词≥150、关系≥25、映射≥15；新增概念全部 `自建`，
  标准概念仅既有冻结 10 项）；双时态字段写入；
- 文件缺失/损坏回退内置种子；文件可解析但引用缺失抛错且零写入；
- 白名单校验：未允许体系（SNOMED/ATC）与未登记标准码（LOINC/ICD-10）
  一律拒绝并指出条目；关系/映射端点同样受白名单约束；
- 术语 API：search（同义词命中/大小写/排序/system 过滤/limit/空 q 422）、
  concept 详情 404/200 字段、maps 过滤与非法格式 422；
- seed 权限在 `DEMO_MODE=false` 下（无 token 401、member 403、
  operator/regulator 200）与审计留痕；
- `synonym_expansion` 命中同义词与映射本地别名、`resolve_term("LOINC:8480-6")`、
  OBSERVATION_LOINC 6 项映射存在、schema `term` 绑定（自由文本置空、
  仅 observation.name 用 LOINC:*、HPCV 自建 term 均在种子概念中存在）。

数据说明：全部使用内存 SQLite 夹具，不写本地/线上演示库；
种子审核元数据为占位（待实名签署），测试不视为已完成实名审核。
"""

import copy
import json
import logging
import os
import sys

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import aliased

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    AccessDenialLog,
    Base,
    Concept,
    ConceptMap,
    ConceptRelationship,
    ConceptSynonym,
)
from app.services.ontology import terminology  # noqa: E402
from app.services.ontology.schema import CDM_OBJECTS, OBSERVATION_LOINC  # noqa: E402
from app.services.ontology.terminology import (  # noqa: E402
    SeedReferenceError,
    SeedValidationError,
    get_concept_detail,
    invalidate_synonym_cache,
    list_concept_maps,
    load_seed,
    resolve_term,
    search_concepts,
    seed_terminology,
    synonym_expansion,
)

FROZEN_STANDARD = {
    ("LOINC", "8480-6"), ("LOINC", "39156-5"), ("LOINC", "4548-4"),
    ("LOINC", "2160-0"), ("LOINC", "2951-2"), ("LOINC", "718-7"),
    ("ICD-10", "C16"), ("ICD-10", "C16.0"), ("ICD-10", "K25"), ("ICD-10", "K29"),
}
REQUIRED_LOINC_MAPS = {
    ("自建", "systolic_bp", "LOINC", "8480-6"),
    ("自建", "bmi", "LOINC", "39156-5"),
    ("自建", "hba1c", "LOINC", "4548-4"),
    ("自建", "creatinine", "LOINC", "2160-0"),
    ("自建", "sodium", "LOINC", "2951-2"),
    ("自建", "hemoglobin", "LOINC", "718-7"),
}


@pytest_asyncio.fixture
async def db():
    """未灌种子的内存库会话。"""
    invalidate_synonym_cache()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    invalidate_synonym_cache()
    await engine.dispose()


@pytest_asyncio.fixture
async def seeded_db(db):
    """已灌入默认术语种子的内存库会话。"""
    await seed_terminology(db)
    invalidate_synonym_cache()
    yield db


@pytest_asyncio.fixture
async def client(seeded_db):
    async def override_get_db():
        yield seeded_db

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


async def _count(db, model) -> int:
    return (await db.execute(select(func.count()).select_from(model))).scalar_one()


def _headers(make_user_token, role: str = "operator", uid: int = 9) -> dict:
    return {"X-User-Token": make_user_token(role=role, uid=uid)}


def _write_seed(tmp_path, data: dict, name: str = "seed.json"):
    p = tmp_path / name
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# T4.19 种子幂等 / 数量 / 兜底 / 引用缺失
# ---------------------------------------------------------------------------

async def test_seed_idempotent_counts_and_statistics(db):
    first = await seed_terminology(db)
    seed = load_seed()
    assert first["created"] == 86
    assert first["skipped"] == 0
    assert first["maps_created"] == len(seed["maps"]) >= 15
    assert first["relationships_created"] == len(seed["relationships"]) >= 25
    assert first["synonyms_created"] >= 150
    assert first["reviewed_missing"] == []

    counts_after_first = (
        await _count(db, Concept), await _count(db, ConceptSynonym),
        await _count(db, ConceptRelationship), await _count(db, ConceptMap),
    )
    assert counts_after_first == (
        first["created"], first["synonyms_created"],
        first["relationships_created"], first["maps_created"],
    )

    second = await seed_terminology(db)
    assert second["created"] == 0 and second["skipped"] == first["created"]
    assert second["synonyms_created"] == 0
    assert second["synonyms_skipped"] == first["synonyms_created"]
    assert second["relationships_created"] == 0
    assert second["relationships_skipped"] == first["relationships_created"]
    assert second["maps_created"] == 0
    assert second["maps_skipped"] == first["maps_created"]
    counts_after_second = (
        await _count(db, Concept), await _count(db, ConceptSynonym),
        await _count(db, ConceptRelationship), await _count(db, ConceptMap),
    )
    assert counts_after_second == counts_after_first


async def test_seed_quantity_and_frozen_standard_codes(db):
    await seed_terminology(db)
    concepts = (await db.execute(select(Concept))).scalars().all()
    assert len(concepts) >= 60
    assert {c.system for c in concepts} <= {"LOINC", "ICD-10", "自建"}
    std = {(c.system, c.code) for c in concepts if c.system != "自建"}
    assert std == FROZEN_STANDARD, "标准概念仅允许既有冻结 10 项（本轮不新增标准码）"
    local = [c for c in concepts if c.system == "自建"]
    assert len(local) >= 50
    # 新增概念不得引入 SNOMED/ATC 等其他体系
    assert not any(c.system in {"SNOMED", "ATC"} for c in concepts)

    synonyms = (await db.execute(select(func.count()).select_from(ConceptSynonym))).scalar_one()
    relationships = (await db.execute(
        select(func.count()).select_from(ConceptRelationship))).scalar_one()
    maps = (await db.execute(select(func.count()).select_from(ConceptMap))).scalar_one()
    assert synonyms >= 150
    assert relationships >= 25
    assert maps >= 15

    # 双时态字段：effective_time 已写入、obsolete_time 为空
    for model, ts_col in (
        (Concept, "effective_time"), (ConceptRelationship, "effective_time"),
        (ConceptMap, "effective_time"),
    ):
        rows = (await db.execute(select(model))).scalars().all()
        assert all(getattr(r, ts_col) is not None for r in rows), f"{model.__name__} 缺生效时间"
        assert all(r.obsolete_time is None for r in rows), f"{model.__name__} 废止时间应为空"


async def test_seed_missing_or_corrupt_file_falls_back_to_builtin(db, tmp_path, caplog):
    caplog.set_level(logging.WARNING, logger="app.services.ontology.terminology")
    stats = await seed_terminology(db, seed_path=tmp_path / "not_exists.json")
    assert stats["created"] == 14  # 内置兜底：6 LOINC + 4 ICD-10 + 4 症状
    builtin = load_seed(tmp_path / "not_exists.json")
    assert len(builtin["concepts"]) == 14
    assert any("回退内置" in rec.message for rec in caplog.records)

    # 损坏 JSON 同样回退内置，不抛错、不阻塞
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not valid json", encoding="utf-8")
    assert len(load_seed(corrupt)["concepts"]) == 14


async def test_seed_parseable_but_broken_reference_raises_and_writes_nothing(db, tmp_path):
    bad = copy.deepcopy(load_seed())
    bad["relationships"].append({
        "source": {"system": "自建", "code": "SYM-GHOST-NOT-EXIST"},
        "target": {"system": "自建", "code": "SYM-BLOATING"},
        "relationship_id": "相关",
    })
    bad["maps"].append({
        "source": {"system": "自建", "code": "SYM-BLOATING"},
        "target": {"system": "自建", "code": "GHOST-MAP-TARGET"},
        "map_type": "宽到窄",
    })
    p = _write_seed(tmp_path, bad)
    with pytest.raises(SeedReferenceError) as exc:
        await seed_terminology(db, seed_path=p)
    msg = str(exc.value)
    assert "SYM-GHOST-NOT-EXIST" in msg
    assert "GHOST-MAP-TARGET" in msg
    # 校验失败零写入
    assert await _count(db, Concept) == 0
    assert await _count(db, ConceptRelationship) == 0
    assert await _count(db, ConceptMap) == 0


# ---------------------------------------------------------------------------
# T4.20 白名单与引用完整性
# ---------------------------------------------------------------------------

async def test_whitelist_rejects_unknown_systems_and_unregistered_standard_codes(db, tmp_path):
    base = load_seed()
    cases = [
        ("SNOMED", "12345", "SNOMED:12345"),
        ("ATC", "A02BC01", "ATC:A02BC01"),
        ("LOINC", "9999-9", "LOINC:9999-9"),  # 合法体系但不在白名单
        ("ICD-10", "Z99", "ICD-10:Z99"),      # 合法体系但不在白名单
    ]
    for system, code, token in cases:
        bad = copy.deepcopy(base)
        bad["concepts"].append({
            "system": system, "code": code, "display": "非法编码",
            "definition": "", "reviewed_by": "x", "reviewed_at": "2026-12-18",
            "source_version": "x", "synonyms": [],
        })
        p = _write_seed(tmp_path, bad, f"bad_{system}_{code}.json")
        with pytest.raises(SeedValidationError) as exc:
            await seed_terminology(db, seed_path=p)
        assert token in str(exc.value)
    assert await _count(db, Concept) == 0


async def test_whitelist_rejects_relationship_and_map_endpoints_outside_allowlist(db, tmp_path):
    # 关系端点使用 SNOMED → 白名单纯粹拒绝
    bad_rel = copy.deepcopy(load_seed())
    bad_rel["relationships"].append({
        "source": {"system": "自建", "code": "SYM-BLOATING"},
        "target": {"system": "SNOMED", "code": "12345"},
        "relationship_id": "相关",
    })
    with pytest.raises(SeedValidationError) as exc:
        await seed_terminology(db, seed_path=_write_seed(tmp_path, bad_rel, "bad_rel.json"))
    assert "SNOMED:12345" in str(exc.value)

    # 映射端点使用未登记 LOINC → 白名单拒绝
    bad_map = copy.deepcopy(load_seed())
    bad_map["maps"].append({
        "source": {"system": "自建", "code": "systolic_bp"},
        "target": {"system": "LOINC", "code": "9999-9"},
        "map_type": "等价",
    })
    with pytest.raises(SeedValidationError) as exc2:
        await seed_terminology(db, seed_path=_write_seed(tmp_path, bad_map, "bad_map.json"))
    assert "LOINC:9999-9" in str(exc2.value)
    assert await _count(db, Concept) == 0


async def test_seed_duplicate_concept_key_rejected(db, tmp_path):
    bad = copy.deepcopy(load_seed())
    dup = copy.deepcopy(bad["concepts"][0])
    bad["concepts"].append(dup)
    with pytest.raises(SeedValidationError) as exc:
        await seed_terminology(db, seed_path=_write_seed(tmp_path, bad, "dup.json"))
    assert "重复" in str(exc.value)


def test_default_seed_references_and_required_maps():
    """正常种子全部通过白名单/引用校验，且包含 OBSERVATION_LOINC 6 项映射。"""
    seed = load_seed()
    terminology.validate_seed_whitelist(seed)
    keys = {
        (c["system"].strip(), c["code"].strip())
        for c in seed["concepts"]
    }
    terminology.validate_seed_references(seed, keys)
    maps = {
        (m["source"]["system"], m["source"]["code"],
         m["target"]["system"], m["target"]["code"])
        for m in seed["maps"]
    }
    assert REQUIRED_LOINC_MAPS <= maps
    # 映射端点限于既有 10 个标准概念 ∪ 自建概念
    endpoints = set()
    for m in seed["maps"]:
        for side in ("source", "target"):
            ep = (m[side]["system"], m[side]["code"])
            endpoints.add(ep)
            if ep[0] != "自建":
                assert ep in FROZEN_STANDARD
    assert endpoints <= keys
    # 6 项映射与 schema.OBSERVATION_LOINC 同源
    assert set(OBSERVATION_LOINC) == {row[1] for row in REQUIRED_LOINC_MAPS}
    for key, loinc in OBSERVATION_LOINC.items():
        assert ("自建", key, "LOINC", loinc) in maps


async def test_db_maps_cover_observation_loinc(db):
    await seed_terminology(db)
    src, tgt = aliased(Concept), aliased(Concept)
    rows = (await db.execute(
        select(src, tgt)
        .select_from(ConceptMap)
        .join(src, src.id == ConceptMap.source_concept_id)
        .join(tgt, tgt.id == ConceptMap.target_concept_id)
    )).all()
    pairs = {(s.system, s.code, t.system, t.code) for s, t in rows}
    assert REQUIRED_LOINC_MAPS <= pairs
    loinc_maps = {p for p in pairs if p[2] == "LOINC"}
    assert loinc_maps == REQUIRED_LOINC_MAPS, "LOINC 映射仅允许既有 6 项特征锚点"


# ---------------------------------------------------------------------------
# T4.21 术语 API
# ---------------------------------------------------------------------------

def test_api_search_hits_synonym_rank_and_system_filter(client):
    r = client.get("/api/ontology/terminology/search", params={"q": "胃痛"})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] >= 1
    first = body["items"][0]
    assert first["code"] == "SYM-EPIGASTRIC-PAIN"
    assert first["display"] == "上腹痛"
    assert "胃痛" in first["synonyms"]

    # 大小写不敏感 + 排序：编码精确（自建:bmi）优先于同义词精确（LOINC 39156-5 的 BMI）
    r = client.get("/api/ontology/terminology/search", params={"q": "BMI"})
    items = r.json()["items"]
    assert [it["code"] for it in items[:2]] == ["bmi", "39156-5"]
    assert items[0]["system"] == "自建" and items[1]["system"] == "LOINC"

    # system 过滤
    r = client.get("/api/ontology/terminology/search",
                   params={"q": "胃炎", "system": "ICD-10"})
    items = r.json()["items"]
    assert items and all(it["system"] == "ICD-10" for it in items)
    assert "K29" in {it["code"] for it in items}
    r = client.get("/api/ontology/terminology/search",
                   params={"q": "胃炎", "system": "自建"})
    items = r.json()["items"]
    assert items and all(it["system"] == "自建" for it in items)
    assert "K29" not in {it["code"] for it in items}


def test_api_search_limit_and_validation(client):
    full = client.get("/api/ontology/terminology/search", params={"q": "胃"}).json()
    assert full["total"] > 2
    limited = client.get("/api/ontology/terminology/search",
                         params={"q": "胃", "limit": 2}).json()
    assert len(limited["items"]) == 2
    assert limited["total"] == full["total"]  # total 为截断前命中数
    assert limited["items"] == full["items"][:2]

    for params in ({"q": ""}, {"q": "   "}, {}):
        assert client.get("/api/ontology/terminology/search",
                          params=params).status_code == 422
    assert client.get("/api/ontology/terminology/search",
                      params={"q": "胃", "limit": 0}).status_code == 422
    assert client.get("/api/ontology/terminology/search",
                      params={"q": "胃", "limit": 101}).status_code == 422
    assert client.get("/api/ontology/terminology/search",
                      params={"q": "胃", "limit": 100}).status_code == 200


def test_api_concept_detail_200_and_404(client):
    sid = client.get("/api/ontology/terminology/search",
                     params={"q": "胃痛"}).json()["items"][0]["id"]
    r = client.get(f"/api/ontology/terminology/concepts/{sid}")
    assert r.status_code == 200
    d = r.json()
    assert d["system"] == "自建" and d["code"] == "SYM-EPIGASTRIC-PAIN"
    assert d["display"] == "上腹痛" and d["definition"]
    assert d["effective_time"] and d["obsolete_time"] is None
    assert {"id", "system", "code", "display", "definition", "effective_time",
            "obsolete_time", "synonyms", "relationships_out", "relationships_in",
            "maps_out", "maps_in"} <= set(d)
    assert any(s["synonym"] == "胃痛" for s in d["synonyms"])
    assert all({"synonym", "lang", "type"} <= set(s) for s in d["synonyms"])
    assert any(rel["relationship_id"] == "part-of"
               and rel["target"]["code"] == "SYM-GROUP-UPPER-GI"
               for rel in d["relationships_out"])
    assert any(m["map_type"] == "宽到窄" and m["target"]["code"] == "K29"
               for m in d["maps_out"])

    # 标准锚点 LOINC:8480-6：入映射含 systolic_bp、同义词含血压
    lid = client.get("/api/ontology/terminology/search",
                     params={"q": "8480-6"}).json()["items"][0]["id"]
    ld = client.get(f"/api/ontology/terminology/concepts/{lid}").json()
    assert ld["system"] == "LOINC" and ld["code"] == "8480-6"
    assert any(m["source"]["code"] == "systolic_bp" for m in ld["maps_in"])
    assert any(s["synonym"] == "血压" for s in ld["synonyms"])
    assert ld["relationships_in"] == [] and ld["relationships_out"] == []

    assert client.get("/api/ontology/terminology/concepts/99999999").status_code == 404


def test_api_maps_filter_and_invalid_format(client):
    r = client.get("/api/ontology/terminology/maps")
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) >= 15
    pairs = {(i["source"]["system"], i["source"]["code"],
              i["target"]["system"], i["target"]["code"]) for i in items}
    assert REQUIRED_LOINC_MAPS <= pairs

    r = client.get("/api/ontology/terminology/maps",
                   params={"source": "自建:systolic_bp"})
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["target"]["code"] == "8480-6"
    assert items[0]["map_type"] == "等价"

    r = client.get("/api/ontology/terminology/maps",
                   params={"target": "ICD-10:K29"})
    items = r.json()["items"]
    assert items and all(i["target"]["code"] == "K29" for i in items)
    assert any(i["source"]["code"] == "SYM-EPIGASTRIC-PAIN" for i in items)

    r = client.get("/api/ontology/terminology/maps",
                   params={"source": "自建:SYM-EPIGASTRIC-PAIN", "target": "ICD-10:K29"})
    assert len(r.json()["items"]) == 1

    for bad in ("LOINC", "LOINC:", ":8480-6", "LOINC:8480-6:extra", "LOINC 8480-6"):
        assert client.get("/api/ontology/terminology/maps",
                          params={"source": bad}).status_code == 422
        assert client.get("/api/ontology/terminology/maps",
                          params={"target": bad}).status_code == 422


async def test_api_seed_roles_strict_mode_and_audit(seeded_db, client, strict_mode,
                                                    make_user_token):
    # 无 token → 401（Denial 留痕）
    assert client.post("/api/ontology/terminology/seed").status_code == 401
    # member → 403
    r = client.post("/api/ontology/terminology/seed",
                    headers=_headers(make_user_token, "member", 2))
    assert r.status_code == 403
    # operator / regulator → 200 幂等重载返回统计
    for i, role in enumerate(("operator", "regulator"), start=1):
        r = client.post("/api/ontology/terminology/seed",
                        headers=_headers(make_user_token, role, 20 + i))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["created"] == 0 and body["skipped"] == 86
        assert body["synonyms_created"] == 0
        assert body["maps_skipped"] >= 15
        assert body["relationships_created"] == 0

    # 审计留痕（seed 写操作经依赖注入会话落库）：记录操作者与统计
    # 说明：401/403 拒绝日志由 deps._log_denial 经独立会话落库（全局审计路径），
    # 不在本内存会话内查询，避免触碰本地库。
    all_logs = (await seeded_db.execute(
        select(AccessDenialLog).order_by(AccessDenialLog.id.asc())
    )).scalars().all()
    seed_logs = [log for log in all_logs if log.reason.startswith("terminology_seed:")]
    assert len(seed_logs) == 2
    assert {log.target_user_id for log in seed_logs} == {"user_021", "user_022"}
    assert all(log.status_code == 200 for log in seed_logs)
    assert all(log.token_present is True for log in seed_logs)
    assert all("created=0" in log.reason and "maps=0" in log.reason for log in seed_logs)


async def test_api_seed_returns_400_on_invalid_seed(seeded_db, client, tmp_path):
    """种子文件校验失败时 POST /seed 返回 400 且不写入（monkeypatch 默认路径）。"""
    bad = copy.deepcopy(load_seed())
    bad["concepts"].append({
        "system": "SNOMED", "code": "999", "display": "非法",
        "definition": "", "reviewed_by": "x", "reviewed_at": "2026-12-18",
        "source_version": "x", "synonyms": [],
    })
    p = _write_seed(tmp_path, bad, "bad_seed.json")
    orig = terminology.SEED_PATH
    terminology.SEED_PATH = p
    try:
        r = client.post("/api/ontology/terminology/seed")
    finally:
        terminology.SEED_PATH = orig
    assert r.status_code == 400
    assert "SNOMED:999" in r.json()["detail"]
    assert await _count(seeded_db, Concept) == 86


# ---------------------------------------------------------------------------
# T4.22 同义词/映射展开、SYSTEM:CODE 解析、schema term 绑定
# ---------------------------------------------------------------------------

async def test_synonym_expansion_hits_synonyms_and_map_aliases(db):
    await seed_terminology(db)
    invalidate_synonym_cache()
    # 同义词：烧心 → 反酸
    expanded = await synonym_expansion("最近经常烧心", db)
    assert expanded.startswith("最近经常烧心")
    assert "反酸" in expanded
    # 同义词 + 映射别名：胃痛 → 上腹痛（同义词）与胃炎和胃十二指肠炎（映射目标）
    expanded2 = await synonym_expansion("我胃痛", db)
    assert "上腹痛" in expanded2
    assert "胃炎和胃十二指肠炎" in expanded2
    # 映射本地别名：自建特征 code → LOINC 规范名
    expanded3 = await synonym_expansion("systolic_bp 偏高", db)
    assert "收缩压" in expanded3


async def test_synonym_expansion_exception_zero_side_effect():
    class _BrokenDB:
        async def execute(self, *args, **kwargs):
            raise RuntimeError("boom")

    invalidate_synonym_cache()
    msg = "我胃痛"
    assert await synonym_expansion(msg, _BrokenDB()) == msg
    invalidate_synonym_cache()


async def test_resolve_term_system_code_and_search_helpers(db):
    await seed_terminology(db)
    by_code = await resolve_term(db, "LOINC:8480-6")
    assert len(by_code) == 1 and by_code[0].display == "收缩压"
    local = await resolve_term(db, "自建:SYM-EPIGASTRIC-PAIN")
    assert len(local) == 1 and local[0].display == "上腹痛"
    assert await resolve_term(db, "LOINC:0000-0") == []
    assert await resolve_term(db, "  ") == []

    # search_concepts：同分按 (system, code) 升序、去重、q 去空白
    res = await search_concepts(db, " 胃痛 ", limit=10)
    assert res["total"] >= 1
    ids = [it["id"] for it in res["items"]]
    assert len(ids) == len(set(ids))
    res_empty = await search_concepts(db, "   ")
    assert res_empty == {"total": 0, "items": []}

    # get_concept_detail 不存在返回 None
    assert await get_concept_detail(db, 99999999) is None
    # list_concept_maps 非法格式抛 ValueError
    with pytest.raises(ValueError):
        await list_concept_maps(db, source="bad-format")
    maps = await list_concept_maps(db, source="自建:bmi")
    assert len(maps["items"]) == 1 and maps["items"][0]["target"]["code"] == "39156-5"


async def test_schema_term_bindings_match_terminology(db):
    await seed_terminology(db)
    concept_keys = {
        (s, c) for s, c in (await db.execute(
            select(Concept.system, Concept.code))).all()
    }
    # 自由文本：encounter.diagnosis / condition.description 必须置空，不绑定 ICD-10
    assert CDM_OBJECTS["encounter"].attribute("diagnosis").term == ""
    assert CDM_OBJECTS["condition"].attribute("description").term == ""
    # 仅 observation.name 使用 LOINC:*（按行值查 OBSERVATION_LOINC 6 项）
    assert CDM_OBJECTS["observation"].attribute("name").term == "LOINC:*"
    loinc_terms = [
        (key, a.name) for key, obj in CDM_OBJECTS.items() for a in obj.attributes
        if a.term.startswith("LOINC:")
    ]
    assert loinc_terms == [("observation", "name")], f"仅 observation.name 可绑定 LOINC:*：{loinc_terms}"
    icd_terms = [
        (key, a.name) for key, obj in CDM_OBJECTS.items() for a in obj.attributes
        if a.term.startswith("ICD-10")
    ]
    assert icd_terms == [], f"本轮不得绑定 ICD-10 term：{icd_terms}"

    # HPCV 可绑定属性使用 自建:CODE，且 code 必须在种子概念中存在
    expected_local = {
        ("screening_visit", "test_method"): "TEST-METHOD",
        ("endoscopy_exam", "atrophy_type"): "ATROPHY-TYPE",
        ("endoscopy_exam", "endo_class"): "ENDO-GRADE",
        ("eradication_treatment", "regimen"): "REGIMEN-TYPE",
        ("referral_followup", "visit_status"): "VISIT-STATUS",
        ("hpcv_cohort", "latest_method"): "TEST-METHOD",
        ("hpcv_cohort", "infection_state"): "INFECT-STATE",
        ("hpcv_cohort", "endoscopy_class"): "ENDO-GRADE",
        ("hpcv_cohort", "visit_status"): "VISIT-STATUS",
    }
    for (obj_key, attr_name), code in expected_local.items():
        term = CDM_OBJECTS[obj_key].attribute(attr_name).term
        assert term == f"自建:{code}", f"{obj_key}.{attr_name} 期望 自建:{code}，实际 {term!r}"
        assert ("自建", code) in concept_keys

    local_terms = [
        (key, a.name, a.term) for key, obj in CDM_OBJECTS.items() for a in obj.attributes
        if a.term.startswith("自建:")
    ]
    assert len(local_terms) == len(expected_local)
    for _key, _name, term in local_terms:
        assert ("自建", term.split(":", 1)[1]) in concept_keys
    # label_type/label_value 组合值域未单独登记术语 → term 留空豁免
    assert CDM_OBJECTS["cohort_label"].attribute("label_type").term == ""
    assert CDM_OBJECTS["cohort_label"].attribute("label_value").term == ""
