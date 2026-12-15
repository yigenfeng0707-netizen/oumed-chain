"""术语服务（P3 本体落库）：种子的幂等写入 + 术语解析 + 同义词展开。

设计要点：
- 种子幂等：按 (system, code) 查重，重复跳过——重启/多次调用无副作用；
- 种子内容：schema.py 的 LOINC 绑定（6 项，跨院特征对齐的锚）+ HPCV 专病
  常用 ICD-10 + 症状同义词（Ask-数链意图匹配的数据源）；
- 同义词展开：消息里的同义词替换为规范名后再做关键词命中（ask.py 调用），
  解决「同义词缺失直接降低意图命中率」的问题；
- 双时态：概念/关系带 effective_time/obsolete_time，可回答「T 时刻的定义」。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Concept, ConceptRelationship, ConceptSynonym

logger = logging.getLogger(__name__)

# 种子：LOINC 绑定（与 schema.py OBSERVATION_LOINC 同源——落库后常量保留作降级）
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
    "K29": ("慢性胃炎", ["浅表性胃炎", "萎缩性胃炎"]),
}

# 种子：症状同义词（自建编码，HPCV 症状因子的口语表达）
_SYMPTOM_SEED = {
    "SYM-EPIGASTRIC-PAIN": ("上腹痛", ["胃痛", "心口痛", "上腹部疼痛"]),
    "SYM-BLOATING": ("腹胀", ["肚子胀", "腹部胀满"]),
    "SYM-REFLUX": ("反酸", ["泛酸", "烧心"]),
    "SYM-NAUSEA": ("恶心", ["恶心感", "想吐"]),
}


async def seed_terminology(db: AsyncSession) -> dict:
    """幂等写入种子术语（按 system+code 查重）。返回统计。"""
    created = skipped = 0

    async def _ensure(system: str, code: str, display: str,
                      synonyms: list[str], definition: str = "") -> None:
        nonlocal created, skipped
        existing = (
            await db.execute(
                select(Concept).where(Concept.system == system, Concept.code == code)
            )
        ).scalar_one_or_none()
        if existing is not None:
            skipped += 1
            return
        concept = Concept(
            system=system, code=code, display=display, definition=definition,
            effective_time=datetime.now(UTC),
        )
        db.add(concept)
        await db.flush()  # 拿 concept.id
        for syn in synonyms:
            db.add(ConceptSynonym(concept_id=concept.id, synonym=syn, lang="zh", type="同义词"))
        created += 1

    for key, (code, display, synonyms) in _LOINC_SEED.items():
        await _ensure("LOINC", code, display, synonyms,
                      definition="跨院特征对齐锚（observation 数值观测）")
    for code, (display, synonyms) in _ICD_SEED.items():
        await _ensure("ICD-10", code, display, synonyms)
    for code, (display, synonyms) in _SYMPTOM_SEED.items():
        await _ensure("自建", code, display, synonyms, definition="HPCV 症状因子口语表达")

    await db.commit()
    logger.info("术语种子完成：新增 %d，已存在跳过 %d", created, skipped)
    return {"created": created, "skipped": skipped}


async def resolve_term(db: AsyncSession, text: str) -> list[Concept]:
    """按规范名/同义词解析术语（精确优先，含子串兜底）。"""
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
    contains = (
        await db.execute(
            select(Concept).where(Concept.display.contains(text)).limit(5)
        )
    ).scalars().all()
    return list(contains)


_synonym_map_cache: dict[str, str] | None = None


async def synonym_expansion(message: str, db: AsyncSession) -> str:
    """把消息中的同义词追加为规范名（ask.py 关键词命中增强）。

    返回「原消息 + 空格 + 命中的规范名列表」——追加而非替换，保留原语义；
    同义词表为空（未种子化）时原样返回，零副作用。
    """
    global _synonym_map_cache
    if _synonym_map_cache is None:
        rows = (
            await db.execute(select(ConceptSynonym.synonym, Concept.display)
                             .join(Concept, Concept.id == ConceptSynonym.concept_id))
        ).all()
        _synonym_map_cache = {syn: display for syn, display in rows}
    hits = {canonical for syn, canonical in _synonym_map_cache.items() if syn in message}
    if not hits:
        return message
    return message + " " + " ".join(sorted(hits))


def invalidate_synonym_cache() -> None:
    """种子写入后调用（同进程内刷新缓存）。"""
    global _synonym_map_cache
    _synonym_map_cache = None
