"""术语服务（P3 本体落库 + WP4 种子扩充/白名单校验/术语 API）。

设计要点：
- 种子文件：优先读取仓库根 `data/ontology/terminology_seed.json`（UTF-8），
  文件缺失或 JSON 损坏时回退内置 `_BUILTIN_SEED` 并中文日志告警（不阻塞启动）；
  文件可解析但关系/映射引用的概念不存在、或出现白名单外标准码 → 抛明确错误并
  列出具体条目（不静默跳过、不写入）；
- 种子幂等：概念按 `(system, code)`、同义词按
  `(concept_id, synonym, lang, type)`、关系按 `(source_id, target_id, relationship_id)`、
  映射按 `(source_id, target_id, map_type)` 查重，重复跳过；
- 白名单：本轮标准编码冻结既有 6 LOINC + 4 ICD-10（`data/ontology/coding_allowlist.json`），
  其余概念一律 `system="自建"`；任何未核定标准码拒绝入库；
- 同义词展开：`synonym_expansion` 追加原始命中的同义词规范名与 `concept_maps`
  本地别名对应规范名（ask.py 调用），空表/异常零副作用；
- 双时态：概念/关系/映射带 `effective_time/obsolete_time`，种子写入
  `effective_time=now(UTC)`、`obsolete_time=NULL`。
"""

from __future__ import annotations

import copy
import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models import Concept, ConceptMap, ConceptRelationship, ConceptSynonym

logger = logging.getLogger(__name__)

# 仓库根目录（backend/app/services/ontology/terminology.py → parents[4]）
_REPO_ROOT = Path(__file__).resolve().parents[4]
DATA_DIR = _REPO_ROOT / "data" / "ontology"
SEED_PATH = DATA_DIR / "terminology_seed.json"
ALLOWLIST_PATH = DATA_DIR / "coding_allowlist.json"

# 允许的编码体系：既有标准体系 + 自建；不新增 SNOMED/ATC 等其他标准码
STD_SYSTEMS = ("LOINC", "ICD-10")
LOCAL_SYSTEM = "自建"
ALLOWED_SYSTEMS = frozenset({"LOINC", "ICD-10", "自建"})
_FROZEN_STANDARD_CODES: frozenset[tuple[str, str]] = frozenset({
    ("LOINC", "8480-6"), ("LOINC", "39156-5"), ("LOINC", "4548-4"),
    ("LOINC", "2160-0"), ("LOINC", "2951-2"), ("LOINC", "718-7"),
    ("ICD-10", "C16"), ("ICD-10", "C16.0"), ("ICD-10", "K25"), ("ICD-10", "K29"),
})

# 种子：LOINC 绑定（与 schema.py OBSERVATION_LOINC 同源——落库后常量保留作降级；
# graph.py 的 observation_term 回退路径仍引用 `_LOINC_SEED`）
_LOINC_SEED = {
    "systolic_bp": ("8480-6", "收缩压", ["血压", "高压", "SBP"]),
    "bmi": ("39156-5", "体质指数", ["BMI", "体重指数"]),
    "hba1c": ("4548-4", "糖化血红蛋白", ["HbA1c", "糖化"]),
    "creatinine": ("2160-0", "肌酐", ["血肌酐", "Cr"]),
    "sodium": ("2951-2", "钠", ["血钠", "Na"]),
    "hemoglobin": ("718-7", "血红蛋白", ["血色素", "Hb"]),
}

# 种子：HPCV 专病常用 ICD-10（胃癌筛查域）
_ICD_SEED = {
    "C16": ("胃恶性肿瘤", ["胃癌", "胃恶性肿瘤"]),
    "C16.0": ("贲门恶性肿瘤", ["贲门癌"]),
    "K25": ("胃溃疡", ["胃溃疡病"]),
    "K29": ("胃炎和胃十二指肠炎", ["慢性胃炎", "浅表性胃炎", "萎缩性胃炎"]),
}

# 种子：症状同义词（自建编码，HPCV 症状因子的口语表达）
_SYMPTOM_SEED = {
    "SYM-EPIGASTRIC-PAIN": ("上腹痛", ["胃痛", "心口痛", "上腹部疼痛"]),
    "SYM-BLOATING": ("腹胀", ["肚子胀", "腹部胀满"]),
    "SYM-REFLUX": ("反酸", ["泛酸", "烧心"]),
    "SYM-NAUSEA": ("恶心", ["恶心感", "想吐"]),
}

_REVIEW_PENDING_STD = "待医学/医保顾问实名核定"
_REVIEW_PENDING_LOCAL = "待项目负责人指定内部审核人实名签署"
_REVIEWED_AT = "2026-12-18"


class SeedValidationError(ValueError):
    """种子白名单/结构校验失败（列出具体违规条目；不写入数据库）。"""


class SeedReferenceError(ValueError):
    """种子关系/映射引用完整性校验失败（列出缺失端点；不写入数据库）。"""


def _seed_from_constants() -> dict:
    """内置兜底种子（来自既有常量：6 LOINC + 4 ICD-10 + 4 自建症状）。"""
    concepts: list[dict] = []
    for _key, (code, display, synonyms) in _LOINC_SEED.items():
        concepts.append({
            "system": "LOINC", "code": code, "display": display,
            "definition": "跨院特征对齐锚（observation 数值观测）",
            "reviewed_by": _REVIEW_PENDING_STD, "reviewed_at": _REVIEWED_AT,
            "source_version": "LOINC 2.80（待复核）",
            "synonyms": [{"text": s, "lang": "zh", "type": "同义词"} for s in synonyms],
        })
    for code, (display, synonyms) in _ICD_SEED.items():
        concepts.append({
            "system": "ICD-10", "code": code, "display": display,
            "definition": "HPCV 专病常用 ICD-10（胃癌筛查域）",
            "reviewed_by": _REVIEW_PENDING_STD, "reviewed_at": _REVIEWED_AT,
            "source_version": "ICD-10-WHO 2019（待复核）",
            "synonyms": [{"text": s, "lang": "zh", "type": "同义词"} for s in synonyms],
        })
    for code, (display, synonyms) in _SYMPTOM_SEED.items():
        concepts.append({
            "system": LOCAL_SYSTEM, "code": code, "display": display,
            "definition": "HPCV 症状因子口语表达（内置兜底种子）",
            "reviewed_by": _REVIEW_PENDING_LOCAL, "reviewed_at": _REVIEWED_AT,
            "source_version": "平台自建内置兜底（内部待实名签署）",
            "synonyms": [{"text": s, "lang": "zh", "type": "同义词"} for s in synonyms],
        })
    return {"version": "builtin", "updated_at": _REVIEWED_AT,
            "concepts": concepts, "relationships": [], "maps": []}


# 内置兜底种子常量（Spec §3.4 要求保留；文件缺失/损坏时回退）
_BUILTIN_SEED: dict = _seed_from_constants()


def load_seed(path: Path | str | None = None) -> dict:
    """加载术语种子 JSON。

    - 文件缺失 / JSON 损坏 / 顶层结构非法 → 日志告警并回退 `_BUILTIN_SEED`
      （不阻塞启动）；
    - 文件可解析 → 原样返回（引用完整性与白名单由 `seed_terminology` 显式校验，
      失败抛错不静默跳过）。
    """
    seed_path = Path(path) if path is not None else SEED_PATH
    try:
        data = json.loads(seed_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("concepts"), list):
            raise ValueError("种子顶层结构非法：缺少 concepts 列表")
    except (OSError, ValueError) as e:  # JSONDecodeError 是 ValueError 子类
        logger.warning(
            "术语种子文件缺失或损坏（%s：%s），回退内置 _BUILTIN_SEED（不阻塞启动）",
            seed_path, e,
        )
        return copy.deepcopy(_BUILTIN_SEED)
    return data


def _load_allowlist() -> set[tuple[str, str]]:
    """读取 `coding_allowlist.json` 的标准码白名单；文件异常回退内置冻结 10 项。"""
    try:
        raw = json.loads(ALLOWLIST_PATH.read_text(encoding="utf-8"))
        items = raw.get("items") or []
        allow = {
            (str(it["system"]), str(it["code"]))
            for it in items
            if isinstance(it, dict) and it.get("system") and it.get("code")
            and str(it.get("system")) in STD_SYSTEMS
        }
        if not allow:
            raise ValueError("白名单为空")
        return allow
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "标准编码白名单读取失败（%s），回退内置冻结白名单（6 LOINC + 4 ICD-10）", e
        )
        return set(_FROZEN_STANDARD_CODES)


def validate_seed_whitelist(seed: dict) -> None:
    """校验种子概念结构的合法性 + 标准码白名单（违规聚合报错，不写入）。"""
    allow = _load_allowlist()
    errors: list[str] = []
    seen: set[tuple[str, str]] = set()
    for idx, c in enumerate(seed.get("concepts") or []):
        if not isinstance(c, dict):
            errors.append(f"第 {idx + 1} 个概念不是对象")
            continue
        system = str(c.get("system") or "").strip()
        code = str(c.get("code") or "").strip()
        display = str(c.get("display") or "").strip()
        if not system or not code or not display:
            errors.append(f"第 {idx + 1} 个概念缺少 system/code/display")
            continue
        if system not in ALLOWED_SYSTEMS:
            errors.append(
                f"概念 {system}:{code} 使用未允许的编码体系（仅允许 LOINC/ICD-10/自建）"
            )
            continue
        if system in STD_SYSTEMS and (system, code) not in allow:
            errors.append(
                f"标准概念 {system}:{code}（{display}）不在 coding_allowlist.json 白名单内，拒绝入库"
            )
        key = (system, code)
        if key in seen:
            errors.append(f"概念重复：{system}:{code}")
        seen.add(key)
        syns = c.get("synonyms") or []
        if not isinstance(syns, list):
            errors.append(f"概念 {system}:{code} 的 synonyms 必须为列表")
            continue
        for j, syn in enumerate(syns):
            if not isinstance(syn, dict) or not str(syn.get("text") or "").strip():
                errors.append(f"概念 {system}:{code} 第 {j + 1} 条同义词缺少 text")

    # 关系/映射端点同样纳入白名单校验：不允许引用未登记标准码（SNOMED/ATC/白名单外 LOINC/ICD）
    def _check_endpoint(kind: str, idx: int, ref: object) -> None:
        esys, ecode = _parse_endpoint(ref)
        if not esys or not ecode:
            errors.append(f"第 {idx + 1} 条{kind}端点缺少 system/code")
            return
        if esys not in ALLOWED_SYSTEMS:
            errors.append(
                f"第 {idx + 1} 条{kind}端点 {esys}:{ecode} 使用未允许的编码体系"
                f"（仅允许 LOINC/ICD-10/自建）"
            )
            return
        if esys in STD_SYSTEMS and (esys, ecode) not in allow:
            errors.append(
                f"第 {idx + 1} 条{kind}端点 {esys}:{ecode} 不在 "
                f"coding_allowlist.json 白名单内，拒绝入库"
            )

    for idx, rel in enumerate(seed.get("relationships") or []):
        if not isinstance(rel, dict):
            errors.append(f"第 {idx + 1} 条关系不是对象")
            continue
        _check_endpoint("关系", idx, rel.get("source"))
        _check_endpoint("关系", idx, rel.get("target"))
    for idx, mp in enumerate(seed.get("maps") or []):
        if not isinstance(mp, dict):
            errors.append(f"第 {idx + 1} 条映射不是对象")
            continue
        _check_endpoint("映射", idx, mp.get("source"))
        _check_endpoint("映射", idx, mp.get("target"))
    if errors:
        raise SeedValidationError("术语种子白名单校验失败：" + "；".join(errors))


def _parse_endpoint(ref: object) -> tuple[str, str]:
    if not isinstance(ref, dict):
        return "", ""
    return str(ref.get("system") or "").strip(), str(ref.get("code") or "").strip()


def validate_seed_references(seed: dict, known_keys: set[tuple[str, str]]) -> None:
    """校验关系/映射端点均在已知概念（同批种子 ∪ 库内概念）中。"""
    errors: list[str] = []
    for idx, rel in enumerate(seed.get("relationships") or []):
        if not isinstance(rel, dict):
            errors.append(f"第 {idx + 1} 条关系不是对象")
            continue
        sk = _parse_endpoint(rel.get("source"))
        tk = _parse_endpoint(rel.get("target"))
        rid = str(rel.get("relationship_id") or "").strip()
        if not rid:
            errors.append(f"第 {idx + 1} 条关系缺少 relationship_id")
        if sk not in known_keys:
            errors.append(f"关系 {sk[0]}:{sk[1]} -{rid or '?'}-> 源概念不存在")
        if tk not in known_keys:
            errors.append(f"关系 {sk[0]}:{sk[1]} -{rid or '?'}-> {tk[0]}:{tk[1]} 目标概念不存在")
    for idx, mp in enumerate(seed.get("maps") or []):
        if not isinstance(mp, dict):
            errors.append(f"第 {idx + 1} 条映射不是对象")
            continue
        sk = _parse_endpoint(mp.get("source"))
        tk = _parse_endpoint(mp.get("target"))
        mt = str(mp.get("map_type") or "").strip()
        if not mt:
            errors.append(f"第 {idx + 1} 条映射缺少 map_type")
        if sk not in known_keys:
            errors.append(f"映射 {sk[0]}:{sk[1]} → {tk[0]}:{tk[1]} 源概念不存在")
        if tk not in known_keys:
            errors.append(f"映射 {sk[0]}:{sk[1]} → {tk[0]}:{tk[1]} 目标概念不存在")
    if errors:
        raise SeedReferenceError("术语种子引用完整性校验失败：" + "；".join(errors))


async def seed_terminology(db: AsyncSession, seed_path: Path | str | None = None) -> dict:
    """幂等写入术语种子（概念/同义词/关系/映射），返回统计。

    先完成白名单与引用完整性校验（失败抛错、零写入），再按幂等键逐项写入；
    成功提交后清理同义词/映射别名缓存。
    """
    seed = load_seed(seed_path)
    validate_seed_whitelist(seed)

    existing_rows = (await db.execute(select(Concept.system, Concept.code))).all()
    known_keys = {(str(s), str(c)) for s, c in existing_rows}
    known_keys |= {
        (str(c.get("system") or "").strip(), str(c.get("code") or "").strip())
        for c in seed.get("concepts") or [] if isinstance(c, dict)
    }
    validate_seed_references(seed, known_keys)

    stats = {
        "created": 0, "skipped": 0,
        "synonyms_created": 0, "synonyms_skipped": 0,
        "relationships_created": 0, "relationships_skipped": 0,
        "maps_created": 0, "maps_skipped": 0,
    }
    reviewed_missing: list[str] = []
    now = datetime.now(UTC)
    concept_ids: dict[tuple[str, str], int] = {}
    # 库内既有概念也允许作为关系/映射端点（T4.4：同批种子 ∪ 库内概念）
    existing_ids = {
        (str(s), str(c)): int(cid)
        for cid, s, c in (await db.execute(
            select(Concept.id, Concept.system, Concept.code)
        )).all()
    }

    def _cid(key: tuple[str, str]) -> int:
        cid = concept_ids.get(key) or existing_ids.get(key)
        if cid is None:
            raise SeedReferenceError(
                f"术语种子引用完整性校验失败：端点 {key[0]}:{key[1]} 在种子与库内均不存在"
            )
        return cid

    try:
        for item in seed.get("concepts") or []:
            system = str(item["system"]).strip()
            code = str(item["code"]).strip()
            display = str(item["display"]).strip()
            if not item.get("reviewed_by") or not item.get("reviewed_at"):
                reviewed_missing.append(f"{system}:{code}")
            existing = (await db.execute(
                select(Concept).where(Concept.system == system, Concept.code == code)
            )).scalar_one_or_none()
            if existing is not None:
                stats["skipped"] += 1
                concept = existing
            else:
                concept = Concept(
                    system=system, code=code, display=display,
                    definition=str(item.get("definition") or ""),
                    effective_time=now, obsolete_time=None,
                )
                db.add(concept)
                await db.flush()
                stats["created"] += 1
            concept_ids[(system, code)] = concept.id

            # 同义词幂等键 (concept_id, synonym, lang, type)
            seen_syn: set[tuple[int, str, str, str]] = set()
            for syn in item.get("synonyms") or []:
                text = str(syn.get("text") or "").strip()
                if not text:
                    continue
                lang = str(syn.get("lang") or "zh")
                typ = str(syn.get("type") or "同义词")
                key = (concept.id, text, lang, typ)
                if key in seen_syn:
                    stats["synonyms_skipped"] += 1
                    continue
                seen_syn.add(key)
                existing_syn = (await db.execute(
                    select(ConceptSynonym.id).where(
                        ConceptSynonym.concept_id == concept.id,
                        ConceptSynonym.synonym == text,
                        ConceptSynonym.lang == lang,
                        ConceptSynonym.type == typ,
                    )
                )).first()
                if existing_syn is not None:
                    stats["synonyms_skipped"] += 1
                    continue
                db.add(ConceptSynonym(
                    concept_id=concept.id, synonym=text, lang=lang, type=typ,
                ))
                stats["synonyms_created"] += 1
            await db.flush()

        # 关系幂等键 (source_id, target_id, relationship_id)
        for rel in seed.get("relationships") or []:
            sk = _parse_endpoint(rel.get("source"))
            tk = _parse_endpoint(rel.get("target"))
            rid = str(rel.get("relationship_id") or "").strip()
            source_id, target_id = _cid(sk), _cid(tk)
            existing_rel = (await db.execute(
                select(ConceptRelationship.id).where(
                    ConceptRelationship.source_id == source_id,
                    ConceptRelationship.target_id == target_id,
                    ConceptRelationship.relationship_id == rid,
                )
            )).first()
            if existing_rel is not None:
                stats["relationships_skipped"] += 1
                continue
            db.add(ConceptRelationship(
                source_id=source_id, target_id=target_id, relationship_id=rid,
                effective_time=now, obsolete_time=None,
            ))
            stats["relationships_created"] += 1

        # 映射幂等键 (source_id, target_id, map_type)
        for mp in seed.get("maps") or []:
            sk = _parse_endpoint(mp.get("source"))
            tk = _parse_endpoint(mp.get("target"))
            map_type = str(mp.get("map_type") or "").strip()
            source_id, target_id = _cid(sk), _cid(tk)
            existing_map = (await db.execute(
                select(ConceptMap.id).where(
                    ConceptMap.source_concept_id == source_id,
                    ConceptMap.target_concept_id == target_id,
                    ConceptMap.map_type == map_type,
                )
            )).first()
            if existing_map is not None:
                stats["maps_skipped"] += 1
                continue
            db.add(ConceptMap(
                source_concept_id=source_id, target_concept_id=target_id,
                map_type=map_type, effective_time=now, obsolete_time=None,
            ))
            stats["maps_created"] += 1

        await db.commit()
    except Exception:
        await db.rollback()
        raise

    invalidate_synonym_cache()
    stats["reviewed_missing"] = reviewed_missing
    logger.info(
        "术语种子完成：concepts +%d/%d，synonyms +%d/%d，relationships +%d/%d，maps +%d/%d",
        stats["created"], stats["skipped"],
        stats["synonyms_created"], stats["synonyms_skipped"],
        stats["relationships_created"], stats["relationships_skipped"],
        stats["maps_created"], stats["maps_skipped"],
    )
    return stats


async def resolve_term(db: AsyncSession, text: str) -> list[Concept]:
    """按规范名/同义词/编码/substring 解析术语；支持 `SYSTEM:CODE` 精确查询。"""
    text = (text or "").strip()
    if not text:
        return []
    if ":" in text:
        system, code = text.split(":", 1)
        system, code = system.strip(), code.strip()
        if not system or not code:
            return []
        rows = (await db.execute(
            select(Concept).where(Concept.system == system, Concept.code == code).limit(5)
        )).scalars().all()
        return list(rows)
    exact = (
        await db.execute(
            select(Concept).where(Concept.display == text).limit(5)
        )
    ).scalars().all()
    if exact:
        return list(exact)
    by_syn = (
        await db.execute(
            select(Concept)
            .join(ConceptSynonym, ConceptSynonym.concept_id == Concept.id)
            .where(ConceptSynonym.synonym == text)
            .limit(5)
        )
    ).scalars().all()
    if by_syn:
        return list(by_syn)
    by_code = (
        await db.execute(
            select(Concept).where(Concept.code == text).limit(5)
        )
    ).scalars().all()
    if by_code:
        return list(by_code)
    contains = (
        await db.execute(
            select(Concept).where(Concept.display.contains(text)).limit(5)
        )
    ).scalars().all()
    return list(contains)


async def search_concepts(db: AsyncSession, q: str, system: str | None = None,
                          limit: int = 20) -> dict:
    """术语搜索（Spec §4.5.1 / §5.5.4）。

    匹配规范名/编码/同义词子串（大小写不敏感），可选 system 精确过滤；
    排序：规范名/编码精确（0）> 同义词精确（1）> 子串命中（2），
    同分按 `(system, code)` 升序，结果按概念去重；`total` 为截断前命中总数。
    """
    q_raw = (q or "").strip()
    if not q_raw:
        return {"total": 0, "items": []}
    ql = q_raw.lower()
    stmt = select(Concept)
    if system:
        stmt = stmt.where(Concept.system == system)
    concepts = (await db.execute(stmt)).scalars().all()
    if not concepts:
        return {"total": 0, "items": []}

    ids = [c.id for c in concepts]
    syn_rows = (await db.execute(
        select(ConceptSynonym)
        .where(ConceptSynonym.concept_id.in_(ids))
        .order_by(ConceptSynonym.id.asc())
    )).scalars().all()
    syn_map: dict[int, list[str]] = {}
    for s in syn_rows:
        syn_map.setdefault(s.concept_id, []).append(s.synonym)

    ranked: list[tuple[int, str, str, Concept, list[str]]] = []
    for c in concepts:
        syns = syn_map.get(c.id, [])
        display_l = c.display.lower()
        code_l = c.code.lower()
        if ql == display_l or ql == code_l:
            rank = 0
        elif any(ql == s.lower() for s in syns):
            rank = 1
        elif ql in display_l or ql in code_l or any(ql in s.lower() for s in syns):
            rank = 2
        else:
            continue
        ranked.append((rank, c.system, c.code, c, syns))
    ranked.sort(key=lambda item: (item[0], item[1], item[2]))
    total = len(ranked)
    safe_limit = max(0, int(limit))
    items = [
        {
            "id": c.id, "system": c.system, "code": c.code,
            "display": c.display, "definition": c.definition or "",
            "synonyms": list(syns),
        }
        for _rank, _sys, _code, c, syns in ranked[:safe_limit]
    ]
    return {"total": total, "items": items}


def _concept_brief(c: Concept) -> dict:
    return {"id": c.id, "system": c.system, "code": c.code, "display": c.display}


async def get_concept_detail(db: AsyncSession, concept_id: int) -> dict | None:
    """概念详情（Spec §4.5.2）：同义词/出关系/入关系/出映射/入映射。"""
    concept = await db.get(Concept, concept_id)
    if concept is None:
        return None
    synonyms = (await db.execute(
        select(ConceptSynonym)
        .where(ConceptSynonym.concept_id == concept_id)
        .order_by(ConceptSynonym.id.asc())
    )).scalars().all()

    tgt = aliased(Concept)
    rel_out_rows = (await db.execute(
        select(ConceptRelationship, tgt)
        .join(tgt, tgt.id == ConceptRelationship.target_id)
        .where(ConceptRelationship.source_id == concept_id)
        .order_by(ConceptRelationship.id.asc())
    )).all()
    src = aliased(Concept)
    rel_in_rows = (await db.execute(
        select(ConceptRelationship, src)
        .join(src, src.id == ConceptRelationship.source_id)
        .where(ConceptRelationship.target_id == concept_id)
        .order_by(ConceptRelationship.id.asc())
    )).all()

    tgt2 = aliased(Concept)
    map_out_rows = (await db.execute(
        select(ConceptMap, tgt2)
        .join(tgt2, tgt2.id == ConceptMap.target_concept_id)
        .where(ConceptMap.source_concept_id == concept_id)
        .order_by(ConceptMap.id.asc())
    )).all()
    src2 = aliased(Concept)
    map_in_rows = (await db.execute(
        select(ConceptMap, src2)
        .join(src2, src2.id == ConceptMap.source_concept_id)
        .where(ConceptMap.target_concept_id == concept_id)
        .order_by(ConceptMap.id.asc())
    )).all()

    return {
        "id": concept.id,
        "system": concept.system,
        "code": concept.code,
        "display": concept.display,
        "definition": concept.definition or "",
        "effective_time": (concept.effective_time.isoformat()
                           if concept.effective_time else None),
        "obsolete_time": (concept.obsolete_time.isoformat()
                          if concept.obsolete_time else None),
        "synonyms": [
            {"synonym": s.synonym, "lang": s.lang, "type": s.type}
            for s in synonyms
        ],
        "relationships_out": [
            {"relationship_id": r.relationship_id, "target": _concept_brief(other)}
            for r, other in rel_out_rows
        ],
        "relationships_in": [
            {"relationship_id": r.relationship_id, "source": _concept_brief(other)}
            for r, other in rel_in_rows
        ],
        "maps_out": [
            {"map_type": m.map_type, "target": _concept_brief(other)}
            for m, other in map_out_rows
        ],
        "maps_in": [
            {"map_type": m.map_type, "source": _concept_brief(other)}
            for m, other in map_in_rows
        ],
    }


_SYSTEM_CODE_RE = re.compile(r"^[^:\s]+:[^:\s]+$")


def _parse_system_code(value: str) -> tuple[str, str]:
    text = (value or "").strip()
    if not _SYSTEM_CODE_RE.match(text):
        raise ValueError(f"非法编码引用：{value!r}（应为 SYSTEM:CODE，如 LOINC:8480-6）")
    system, code = text.split(":", 1)
    return system, code


async def list_concept_maps(db: AsyncSession, source: str | None = None,
                            target: str | None = None) -> dict:
    """术语映射查询（Spec §4.5.3）：source/target 可选 `SYSTEM:CODE` 过滤。"""
    src = aliased(Concept)
    tgt = aliased(Concept)
    stmt = (
        select(ConceptMap, src, tgt)
        .join(src, src.id == ConceptMap.source_concept_id)
        .join(tgt, tgt.id == ConceptMap.target_concept_id)
    )
    if source is not None and str(source).strip() != "":
        s_sys, s_code = _parse_system_code(str(source))
        stmt = stmt.where(src.system == s_sys, src.code == s_code)
    if target is not None and str(target).strip() != "":
        t_sys, t_code = _parse_system_code(str(target))
        stmt = stmt.where(tgt.system == t_sys, tgt.code == t_code)
    rows = (await db.execute(stmt.order_by(ConceptMap.id.asc()))).all()
    return {
        "items": [
            {
                "map_type": m.map_type,
                "source": _concept_brief(s),
                "target": _concept_brief(t),
            }
            for m, s, t in rows
        ]
    }


_synonym_map_cache: dict[str, list[str]] | None = None


async def _build_alias_map(db: AsyncSession) -> dict[str, list[str]]:
    """构建 别名/同义词 → 规范名列表 映射（同义词表 + concept_maps 本地别名）。

    每个别名可对应多个规范名（如症状词既有自身规范名，也经映射补充 ICD 锚点规范名），
    用列表保留全部命中、不相互覆盖。
    """
    alias: dict[str, list[str]] = {}

    def _add(key: str, canonical: str) -> None:
        if not key or not canonical:
            return
        bucket = alias.setdefault(str(key), [])
        if canonical not in bucket:
            bucket.append(canonical)

    syn_rows = (
        await db.execute(
            select(ConceptSynonym.synonym, Concept.display)
            .join(Concept, Concept.id == ConceptSynonym.concept_id)
        )
    ).all()
    for syn, display in syn_rows:
        _add(str(syn), str(display))

    # concept_maps 本地别名：源（自建）概念 code/display 及同义词 → 目标规范名
    src_c = aliased(Concept)
    tgt_c = aliased(Concept)
    map_rows = (
        await db.execute(
            select(ConceptMap, src_c, tgt_c)
            .join(src_c, src_c.id == ConceptMap.source_concept_id)
            .join(tgt_c, tgt_c.id == ConceptMap.target_concept_id)
            .where(src_c.system == LOCAL_SYSTEM)
            .order_by(ConceptMap.id.asc())
        )
    ).all()
    if not map_rows:
        return alias
    src_targets: dict[int, list[str]] = {}
    src_codes: dict[int, tuple[str, str]] = {}
    for _m, sc, tc in map_rows:
        bucket = src_targets.setdefault(sc.id, [])
        if tc.display not in bucket:
            bucket.append(tc.display)
        src_codes[sc.id] = (sc.code, sc.display)
    for cid, (code, display) in src_codes.items():
        for tgt_display in src_targets.get(cid, []):
            _add(code, tgt_display)
            _add(display, tgt_display)
    src_syns = (
        await db.execute(
            select(ConceptSynonym.concept_id, ConceptSynonym.synonym)
            .where(ConceptSynonym.concept_id.in_(list(src_targets)))
        )
    ).all()
    for cid, syn in src_syns:
        if not syn:
            continue
        for tgt_display in src_targets.get(cid, []):
            _add(str(syn), tgt_display)
    return alias


async def synonym_expansion(message: str, db: AsyncSession) -> str:
    """把消息中的同义词/映射本地别名追加为规范名（ask.py 关键词命中增强）。

    返回「原消息 + 空格 + 命中的规范名列表」——追加而非替换，保留原语义；
    表为空或缓存构建异常时原样返回（零副作用）。
    """
    global _synonym_map_cache
    try:
        if _synonym_map_cache is None:
            _synonym_map_cache = await _build_alias_map(db)
        alias_map = _synonym_map_cache
    except Exception as e:  # noqa: BLE001
        logger.warning("同义词/映射别名缓存构建失败：%s（跳过展开）", e)
        return message
    hits: set[str] = set()
    for alias, canonicals in alias_map.items():
        if alias and alias in message:
            hits.update(canonicals)
    if not hits:
        return message
    return message + " " + " ".join(sorted(hits))


def invalidate_synonym_cache() -> None:
    """种子写入/重载后调用（同进程内刷新同义词与映射别名缓存）。"""
    global _synonym_map_cache
    _synonym_map_cache = None
