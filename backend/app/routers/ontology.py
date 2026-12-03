"""浙江电信·医疗数链平台 · CDM 本体路由（P0-1）

本体目录 / 对象详情 / 映射注册表 / 患者跨域图谱 / 邻接查询。
目录与映射为平台级信息（登录会话即可读）；患者图谱挂 ScopeDep
（生产模式强制 token 匹配目标用户，与 health 路由同款作用域规则）。
"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import ScopeDep, SessionDep, require_roles
from app.models import Base, PropagationEvent
from app.services.ontology import (
    CDM_OBJECTS,
    graph,
    mapping,
    relations,
)
from app.services.ontology import propagation
from app.services.agents_writeback import levels_catalog
from app.services import lighthouse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ontology", tags=["CDM 本体"])


class PropagationRequest(BaseModel):
    event_type: str = Field(min_length=3, max_length=50)
    source_ref: str = Field(min_length=1, max_length=120)
    payload: dict = Field(default_factory=dict)


@router.get("/objects")
async def list_objects(db: AsyncSession = Depends(get_db), _session: str = SessionDep):
    """CDM 对象目录：20 个统一对象 + 权威源表 + 行数统计。"""
    return {
        "objects": await graph.object_counts(db),
        "relation_count": len(relations.CDM_RELATIONS),
    }


@router.get("/objects/{object_key}")
async def object_detail(object_key: str, _session: str = SessionDep):
    """对象详情：统一属性定义（含权威来源）+ 出边/入边关系。"""
    obj = CDM_OBJECTS.get(object_key)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"CDM 对象 {object_key} 不存在")
    return {
        "key": obj.key,
        "label": obj.label,
        "description": obj.description,
        "kind": obj.kind,
        "primary_tables": list(obj.primary_tables),
        "attributes": [
            {"name": a.name, "label": a.label, "dtype": a.dtype,
             "description": a.description, "source": a.source}
            for a in obj.attributes
        ],
        "relations_out": [
            {"key": r.key, "target": r.target, "label": r.label,
             "cardinality": r.cardinality, "soft": r.soft}
            for r in relations.relations_from(object_key)
        ],
        "relations_in": [
            {"key": r.key, "source": r.source, "label": r.label,
             "cardinality": r.cardinality, "soft": r.soft}
            for r in relations.relations_to(object_key)
        ],
    }


@router.get("/mappings")
async def list_mappings(_session: str = SessionDep):
    """物理表 → CDM 映射注册表（含外部源）。"""
    existing = {t for t in Base.metadata.tables}
    return {
        "mappings": [
            {"table": m.table, "object": m.object_key, "kind": m.kind, "note": m.note}
            for m in mapping.registry().values()
        ],
        "external_sources": mapping.EXTERNAL_SOURCES,
        "validation": mapping.mapping_errors(existing),
    }


@router.get("/relations")
async def list_relations(_session: str = SessionDep):
    """CDM 关系边目录（P0-3 变更传播将沿这些边走）。"""
    return [
        {"key": r.key, "source": r.source, "target": r.target, "label": r.label,
         "cardinality": r.cardinality, "description": r.description, "soft": r.soft}
        for r in relations.CDM_RELATIONS
    ]


@router.get("/patients/{user_id}/graph", dependencies=[ScopeDep])
async def patient_graph(user_id: str, db: AsyncSession = Depends(get_db)):
    """患者跨域关联视图（就诊/用药/脑电/影像/泛癌/档案/授权/参保统一图谱）。"""
    g = await graph.patient_graph(db, user_id)
    if not g:
        raise HTTPException(status_code=404, detail=f"用户 {user_id} 不存在")
    return g


@router.get("/objects/{object_key}/neighbors/{ref}")
async def object_neighbors(object_key: str, ref: str,
                           db: AsyncSession = Depends(get_db),
                           _actor: dict = Depends(require_roles(
                               "doctor", "regulator", "operator", "hospital_admin"))):
    """任意对象的邻接查询（按关系边解析）。

    权限硬化（T1）：邻接结果含患者级信息（回指患者/诊断原文），生产模式
    仅临床/治理角色可查；member 403 落越权审计。目录级端点保持会话校验。
    """
    if object_key not in CDM_OBJECTS:
        raise HTTPException(status_code=404, detail=f"CDM 对象 {object_key} 不存在")
    return await graph.neighbors(db, object_key, ref)


# ---------------------------------------------------------------------------
# P0-3 变更传播
# ---------------------------------------------------------------------------

@router.get("/propagation/rules")
async def propagation_rules(_session: str = SessionDep):
    """传播规则目录：事件类型 → 沿 CDM 关系边的传播路径说明。"""
    return propagation.rules_catalog()


@router.get("/writeback-levels")
async def writeback_levels(_session: str = SessionDep):
    """智能体回写分级（P2-1）：每个 AI 能力走到回写三深浅的哪一层——治理成熟度。"""
    return levels_catalog()


@router.get("/lighthouse")
async def lighthouse_dashboard(db: AsyncSession = Depends(get_db), _session: str = SessionDep):
    """标杆场景 KPI 看板（P2-2）：三场景四段式，全部数字实时计算、口径公开。

    注意：端点函数名不得与 services.lighthouse 模块同名（会遮蔽导入）。
    """
    return await lighthouse.lighthouse_report(db)


@router.post("/propagation/events")
async def create_propagation_event(req: PropagationRequest,
                                   db: AsyncSession = Depends(get_db),
                                   _session: str = SessionDep):
    """执行一次变更传播：解析受影响对象 → 应用 update 动作 → 事件入存证链。"""
    result = await propagation.execute_event(db, req.event_type, req.source_ref, req.payload)
    if result is None:
        raise HTTPException(status_code=404,
                            detail=f"未知事件类型或源对象不存在：{req.event_type} {req.source_ref}")
    return result


@router.get("/propagation/events")
async def list_propagation_events(limit: int = 20,
                                  db: AsyncSession = Depends(get_db),
                                  _session: str = SessionDep):
    """最近传播事件（含存证哈希）。"""
    rows = (await db.execute(
        select(PropagationEvent)
        .order_by(PropagationEvent.created_at.desc())
        .limit(max(1, min(limit, 100))))).scalars().all()
    return [propagation.event_to_dict(e) for e in rows]


@router.get("/propagation/events/{event_id}")
async def get_propagation_event(event_id: str,
                                db: AsyncSession = Depends(get_db),
                                _session: str = SessionDep):
    event = await db.get(PropagationEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail=f"传播事件 {event_id} 不存在")
    return propagation.event_to_dict(event)
