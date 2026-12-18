"""浙江电信·医疗数链平台 · CDM 本体路由（P0-1）

本体目录 / 对象详情 / 映射注册表 / 患者跨域图谱 / 邻接查询。
目录与映射为平台级信息（登录会话即可读）；患者图谱挂 ScopeDep
（生产模式强制 token 匹配目标用户，与 health 路由同款作用域规则）。
"""

import logging
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import ScopeDep, SessionDep, require_roles
from app.models import AccessDenialLog, Base, PropagationEvent, TrainingDatasetManifest
from app.services.hpcv import training
from app.services.ontology import (
    CDM_OBJECTS,
    graph,
    mapping,
    relations,
    terminology,
)
from app.services.ontology import propagation
from app.services.ontology.schema import (
    SCHEMA_CHANGELOG,
    SCHEMA_VERSION,
    TASKS,
    schema_fingerprint,
)
from app.services.agents_writeback import levels_catalog
from app.services import lighthouse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ontology", tags=["CDM 本体"])

# 训练契约四角色（预览、清单写、清单读均按此收紧；Spec §4.0 / 决策 S3）
TRAINING_ROLES = ("doctor", "regulator", "operator", "hospital_admin")

# 进程内滑动窗口限流（单进程足够防重复构建拖慢服务；DEMO_MODE 下同样生效）
_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, list[float]] = {}
_RATE_WINDOW_SECONDS = 60.0
_PREVIEW_RATE_LIMIT = 30
_MANIFEST_WRITE_RATE_LIMIT = 30
_RESIDENT_GRAPH_RATE_LIMIT = 30  # Spec §4.4.2：居民专病链图 30 次/分
_PREVIEW_MAX_BYTES = 64 * 1024


def reset_rate_limits() -> None:
    """清空进程内限流桶（测试隔离用）。"""
    with _RATE_LOCK:
        _RATE_BUCKETS.clear()


def _check_rate_limit(request: Request, bucket: str, limit: int) -> None:
    """滑动窗口限流：超限抛 429 固定中文文案（不因 DEMO_MODE 失效）。"""
    key = f"{bucket}:{request.client.host if request.client else '-'}"
    now = time.monotonic()
    with _RATE_LOCK:
        hits = [t for t in _RATE_BUCKETS.get(key, []) if now - t < _RATE_WINDOW_SECONDS]
        if len(hits) >= limit:
            raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试")
        hits.append(now)
        _RATE_BUCKETS[key] = hits


class PropagationRequest(BaseModel):
    event_type: str = Field(min_length=3, max_length=50)
    source_ref: str = Field(min_length=1, max_length=120)
    payload: dict = Field(default_factory=dict)


class TrainingManifestRequest(BaseModel):
    """训练清单创建请求（不再信任客户端传入的 created_by，多余字段忽略）。"""

    task: str = Field(min_length=1, max_length=64)
    dataset_version: str | None = Field(default=None, max_length=32)


@router.get("/objects")
async def list_objects(db: AsyncSession = Depends(get_db), _session: str = SessionDep):
    """CDM 对象目录：20 个统一对象 + 权威源表 + 行数统计。"""
    return {
        "objects": await graph.object_counts(db),
        "relation_count": len(relations.CDM_RELATIONS),
    }


@router.get("/objects/{object_key}")
async def object_detail(object_key: str, _session: str = SessionDep):
    """对象详情：统一属性定义（含权威来源与训练契约元数据）+ 出边/入边关系。"""
    obj = CDM_OBJECTS.get(object_key)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"CDM 对象 {object_key} 不存在")
    return {
        "key": obj.key,
        "label": obj.label,
        "description": obj.description,
        "kind": obj.kind,
        "primary_tables": list(obj.primary_tables),
        "schema_version": SCHEMA_VERSION,
        "attributes": [
            {"name": a.name, "label": a.label, "dtype": a.dtype,
             "description": a.description, "source": a.source,
             "time_point": a.time_point, "role": a.role, "unit": a.unit,
             "value_domain": a.value_domain, "term": a.term,
             "since": a.since, "deprecated_at": a.deprecated_at,
             "replaced_by": a.replaced_by}
            for a in obj.attributes
        ],
        "relations_out": [
            {"key": r.key, "target": r.target, "label": r.label,
             "cardinality": r.cardinality, "soft": r.soft,
             "resolver_type": getattr(r, "resolver_type", "fk"),
             "dynamic": bool(getattr(r, "dynamic", False))}
            for r in relations.relations_from(object_key)
        ],
        "relations_in": [
            {"key": r.key, "source": r.source, "label": r.label,
             "cardinality": r.cardinality, "soft": r.soft,
             "resolver_type": getattr(r, "resolver_type", "fk"),
             "dynamic": bool(getattr(r, "dynamic", False))}
            for r in relations.relations_to(object_key)
        ],
    }


@router.get("/meta")
async def ontology_meta(_session: str = SessionDep):
    """本体元信息（Spec §4.2）：版本/指纹/对象属性关系计数/changelog。"""
    return {
        "schema_version": SCHEMA_VERSION,
        "fingerprint": schema_fingerprint(),
        "counts": {
            "objects": len(CDM_OBJECTS),
            "attributes": sum(len(o.attributes) for o in CDM_OBJECTS.values()),
            "relations": len(relations.CDM_RELATIONS),
        },
        "changelog": [
            {"version": v, "date": d, "notes": n} for v, d, n in SCHEMA_CHANGELOG
        ],
    }


# ---------------------------------------------------------------------------
# 训练契约 API（WP1，Spec §4.3：聚合与 schema，绝不返回行级数据/标签明文）
# ---------------------------------------------------------------------------

@router.get("/training/tasks")
async def training_tasks(_session: str = SessionDep):
    """训练任务注册表（登录会话可读）。"""
    return {
        "ontology_version": SCHEMA_VERSION,
        "tasks": [
            {
                "key": key,
                "title": cfg["title"],
                "feature_time_points": list(cfg["feature_time_points"]),
                "label_types": list(cfg["label_types"]),
                "exclude_features": list(cfg["exclude_features"]),
            }
            for key, cfg in TASKS.items()
        ],
    }


def _label_gap(n_certified: int, n_ads_rows: int, label_status_counts: dict) -> str:
    """标签缺口如实说明（仅 certified 可训练；全 prelabel 时 n_rows=0）。"""
    if n_certified > 0:
        return f"认证标签 {n_certified} 个（仅 certified 可入训练集）"
    others = sum(int(label_status_counts.get(k, 0))
                 for k in ("annotated", "arbitrating"))
    if others == 0:
        return (f"认证标签 0/{n_ads_rows}（全部 prelabel）；"
                f"训练集 y 为空——数据缺口如实披露")
    return (f"认证标签 0/{n_ads_rows}（prelabel/arbitrating/annotated 未认证）；"
            f"训练集 y 为空——数据缺口如实披露")


@router.get("/training/tasks/{task}/preview")
async def training_preview(
    request: Request,
    task: str,
    db: AsyncSession = Depends(get_db),
    actor: dict = Depends(require_roles(*TRAINING_ROLES)),
):
    """训练集聚合预览（Spec §4.3.2）：只返回聚合与 schema，禁止行级数据与标签明文。"""
    _check_rate_limit(request, f"preview:{actor.get('public_id')}", _PREVIEW_RATE_LIMIT)
    if task not in TASKS:
        raise HTTPException(status_code=404, detail=f"未知训练任务：{task}")
    try:
        ds = await training.build_training_dataset_from_db(db, task)
    except training.UnknownTaskError:
        raise HTTPException(status_code=404, detail=f"未知训练任务：{task}")

    n_certified = int(ds["n_certified_labels"])
    n_ads_rows = int(ds["n_ads_rows"])
    counts = dict(ds["label_status_counts"])
    payload = {
        "task": ds["task"],
        "title": ds["title"],
        "ontology_version": ds["ontology_version"],
        "feature_contract_hash": ds["feature_contract_hash"],
        "n_ads_rows": n_ads_rows,
        "n_rows": int(ds["n_rows"]),
        "n_features": int(ds["n_features"]),
        "n_certified_labels": n_certified,
        "label_status_counts": counts,
        "label_gap": _label_gap(n_certified, n_ads_rows, counts),
        "feature_schema": ds["feature_schema"],
        "excluded_t2_columns": list(ds["excluded_t2_columns"]),
        "leakage_check": ds["leakage_check"],
    }
    # 响应体量上限：聚合结果固定很小，防异常膨胀（不返回 X/y/resident_id 列表）
    if len(str(payload).encode("utf-8")) > _PREVIEW_MAX_BYTES:
        raise HTTPException(status_code=500, detail="训练预览响应超出体积上限")
    return payload


@router.post("/training/manifests", status_code=201)
async def create_training_manifest(
    request: Request,
    req: TrainingManifestRequest,
    db: AsyncSession = Depends(get_db),
    actor: dict = Depends(require_roles(*TRAINING_ROLES)),
):
    """创建训练数据集构建清单（写操作限流；created_by 取登录身份，不信请求体）。"""
    _check_rate_limit(request, f"manifest_write:{actor.get('public_id')}",
                      _MANIFEST_WRITE_RATE_LIMIT)
    if req.task not in TASKS:
        raise HTTPException(status_code=404, detail=f"未知训练任务：{req.task}")
    try:
        dataset = await training.build_training_dataset_from_db(db, req.task)
    except training.UnknownTaskError:
        raise HTTPException(status_code=404, detail=f"未知训练任务：{req.task}")

    created_by = actor.get("public_id") or ("demo" if actor.get("demo_mode") else "anonymous")
    row = await training.create_manifest(db, req.task, dataset, created_by,
                                         req.dataset_version)
    return training.manifest_to_dict(row)


@router.get("/training/manifests")
async def list_training_manifests(
    task: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _actor: dict = Depends(require_roles(*TRAINING_ROLES)),
):
    """训练清单列表（读同样限四角色；按 created_at desc, id desc，仅聚合快照）。"""
    stmt = select(TrainingDatasetManifest)
    if task:
        stmt = stmt.where(TrainingDatasetManifest.task == task)
    stmt = stmt.order_by(TrainingDatasetManifest.created_at.desc(),
                         TrainingDatasetManifest.id.desc()).limit(limit)
    rows = (await db.execute(stmt)).scalars().all()
    return {"items": [training.manifest_to_dict(r) for r in rows]}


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
    """CDM 关系边目录（P0-3 变更传播将沿这些边走；WP2 增解析声明字段）。"""
    return [
        {"key": r.key, "source": r.source, "target": r.target, "label": r.label,
         "cardinality": r.cardinality, "description": r.description, "soft": r.soft,
         "resolver_type": r.resolver_type, "dynamic": r.dynamic,
         "propagation": r.propagation}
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


async def _audit_resident_graph(db: AsyncSession, request: Request, actor: dict,
                                resident_id: str, payload: dict) -> None:
    """居民专病链图成功读取审计（先落库再返回；无 PHI）。

    复用 ``AccessDenialLog`` 作为只追加审计表：``target_user_id`` 记 actor
    public_id，``path`` 记被读取的居民图路径（含伪匿名居民 ID），``reason``
    记角色与结果节点/边计数；不记录姓名/年龄/诊断/病理/标签原文等 PHI。
    写库失败抛 500，禁止“无痕读取”。
    """
    role = str(actor.get("role") or actor.get("demo_role") or "unknown")
    reason = (f"resident_graph:{role}:"
              f"n={len(payload.get('nodes', []))}:"
              f"e={len(payload.get('edges', []))}")[:60]
    db.add(AccessDenialLog(
        method=request.method if request else "GET",
        path=f"/api/ontology/residents/{resident_id}/graph",
        target_user_id=str(actor.get("public_id") or ""),
        status_code=200,
        reason=reason,
        client_ip=(request.client.host if request and request.client else ""),
        token_present=not bool(actor.get("demo_mode", False)),
    ))
    try:
        await db.commit()
    except Exception as e:  # noqa: BLE001
        await db.rollback()
        logger.exception("居民专病链图读取审计写入失败 resident=%s", resident_id)
        raise HTTPException(status_code=500,
                            detail="审计记录写入失败，已中止返回") from e


@router.get("/residents/{resident_id}/graph")
async def resident_graph_endpoint(
    resident_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    actor: dict = Depends(require_roles("doctor", "regulator", "hospital_admin")),
):
    """HPCV 居民专病链图（只读，字段最小化；Spec §4.4.2）。

    - 权限仅 doctor/regulator/hospital_admin（不含 operator）；
    - 限流 30 次/分（DEMO_MODE 下同样生效）；
    - 居民不存在 404；datause 未授权 403（固定文案，DEMO 下也生效）；
    - followup 未授权过滤随访节点与依赖边并固定 notes；
    - 成功读取先落审计再返回，写审计失败 500。
    """
    _check_rate_limit(
        request,
        f"resident_graph:{actor.get('public_id') or 'anonymous'}",
        _RESIDENT_GRAPH_RATE_LIMIT,
    )
    try:
        payload = await graph.resident_graph(db, resident_id)
    except graph.ResidentGraphForbidden as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    if payload is None:
        raise HTTPException(status_code=404, detail=f"居民 {resident_id} 不存在")
    await _audit_resident_graph(db, request, actor, resident_id, payload)
    return payload


# ---------------------------------------------------------------------------
# P0-3 变更传播
# ---------------------------------------------------------------------------

@router.get("/propagation/rules")
async def propagation_rules(_session: str = SessionDep):
    """传播规则目录：事件类型 + 传播所沿 CDM 关系边 + 可用动作（Spec §4.6.1）。"""
    return propagation.rules_catalog()


@router.get("/actions")
async def propagation_actions(_session: str = SessionDep):
    """传播动作目录：update / flag_review / notify（Spec §4.6.2）。"""
    return {"actions": propagation.actions_catalog()}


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


@router.get("/propagation/events/verify")
async def verify_propagation_events(db: AsyncSession = Depends(get_db),
                                    _session: str = SessionDep):
    """存证链连续性校验（Spec §4.6.4）：全量事件按 seq 排序验链，返回
    `{valid, count, broken_at}`。必须声明在 `/events/{event_id}` 之前。"""
    events = (await db.execute(
        select(PropagationEvent).order_by(PropagationEvent.seq.asc()))).scalars().all()
    return propagation.verify_chain_report(list(events))


@router.get("/propagation/events/{event_id}")
async def get_propagation_event(event_id: str,
                                db: AsyncSession = Depends(get_db),
                                _session: str = SessionDep):
    event = await db.get(PropagationEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail=f"传播事件 {event_id} 不存在")
    return propagation.event_to_dict(event)


# ---------------------------------------------------------------------------
# WP4 术语与映射 API（Spec §4.5）
# ---------------------------------------------------------------------------

@router.get("/terminology/search")
async def search_terminology(
    q: str = Query(..., description="规范名/编码/同义词子串（大小写不敏感）"),
    system: str | None = Query(None, description="编码体系过滤（LOINC/ICD-10/自建）"),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _session: str = SessionDep,
):
    """术语搜索（Spec §4.5.1）：q 必填且去空白后非空；排序见 §5.5.4。"""
    if len((q or "").strip()) < 1:
        raise HTTPException(status_code=422, detail="查询词 q 不能为空")
    return await terminology.search_concepts(db, q, system=system, limit=limit)


@router.get("/terminology/concepts/{concept_id}")
async def get_terminology_concept(
    concept_id: int,
    db: AsyncSession = Depends(get_db),
    _session: str = SessionDep,
):
    """术语概念详情（Spec §4.5.2）：不存在 404。"""
    detail = await terminology.get_concept_detail(db, concept_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"术语概念 {concept_id} 不存在")
    return detail


@router.get("/terminology/maps")
async def terminology_maps(
    source: str | None = Query(None, description="源概念 SYSTEM:CODE"),
    target: str | None = Query(None, description="目标概念 SYSTEM:CODE"),
    db: AsyncSession = Depends(get_db),
    _session: str = SessionDep,
):
    """术语映射查询（Spec §4.5.3）：source/target 非法格式 422。"""
    try:
        return await terminology.list_concept_maps(db, source=source, target=target)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.post("/terminology/seed")
async def reload_terminology_seed(
    request: Request,
    db: AsyncSession = Depends(get_db),
    actor: dict = Depends(require_roles("operator", "regulator")),
):
    """术语种子幂等重载（Spec §4.5.4）：仅 operator/regulator；写后清缓存。

    白名单/引用完整性失败返回 400 并指出条目且不写入；成功写入可核查审计
    （复用 AccessDenialLog：操作者/路径/200/统计摘要，无敏感内容）。
    """
    try:
        stats = await terminology.seed_terminology(db)
    except (terminology.SeedValidationError,
            terminology.SeedReferenceError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    reason = (f"terminology_seed:created={stats.get('created', 0)}:"
              f"skipped={stats.get('skipped', 0)}:"
              f"maps={stats.get('maps_created', 0)}")[:60]
    db.add(AccessDenialLog(
        method=request.method if request else "POST",
        path=(request.url.path if request else "/api/ontology/terminology/seed"),
        target_user_id=str(actor.get("public_id") or ""),
        status_code=200,
        reason=reason,
        client_ip=(request.client.host if request and request.client else ""),
        token_present=not bool(actor.get("demo_mode", False)),
    ))
    try:
        await db.commit()
    except Exception as e:  # noqa: BLE001
        await db.rollback()
        logger.exception("术语种子重载审计写入失败")
        raise HTTPException(status_code=500,
                            detail="审计记录写入失败，已中止返回") from e
    return stats
