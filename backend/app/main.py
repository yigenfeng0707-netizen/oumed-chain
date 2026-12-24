import asyncio
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app import metrics as app_metrics
from app.config import settings
from app.database import async_session, init_db
from app.routers import (
    admin,
    agents,
    auth,
    body,
    body_archive,
    cancer,
    claims,
    conflicts,
    coverage,
    data,
    drugs,
    eeg,
    exchange,
    evidence,
    federation,
    federation_nodes,
    governance,
    health_profile,
    hpcv,
    imaging,
    kb,
    marketplace,
    ontology,
    payments,
    policy,
    rules,
    screen,
    security,
    triage,
    users,
)
from app.services import orchestrator


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 迭代三·安全红线：生产模式未配存储加密密钥 = 附件/敏感字段明文入库，
    # 直接拒绝启动（Demo 模式只告警）。放在最前，避免明文写入后再补救。
    from app.crypto import startup_key_check

    startup_key_check()

    # S3 迁移收口：init 失败不炸进程——回滚由 run_schema_migration 内部完成，
    # 错误暴露到 /api/health（DEMO_MODE 下含诊断详情），应用起在旧 schema 上
    # 保留部分服务能力，避免整站 5xx（2026-12-15 线上实证）
    from app.database import get_migration_error

    try:
        await init_db()
    except Exception:
        import logging

        logging.getLogger(__name__).exception("数据库 schema 迁移失败（应用降级启动）")

    # WP6 后线上持久库卫生收口：把旧模拟管线遗留的「无审核人 certified」在 SQLite
    # 在线备份（密文保留 + integrity_check）后回退为 prelabel；带 arbiter 的真实人工
    # 认证绝不动。与 init_db 分置独立 try/except，异常不阻塞启动且不写未备份数据。
    try:
        from app.services.hpcv.label_reconcile import reconcile_unattested_certified

        async with async_session() as session:
            await reconcile_unattested_certified(session)
    except Exception:
        import logging

        logging.getLogger(__name__).exception(
            "存量无审核人 certified 标签对账失败（未做备份的库不会被改写，不阻塞启动）"
        )

    # P3/WP4 本体落库：术语种子幂等写入（优先读取 data/ontology/terminology_seed.json，
    # 缺失/损坏回退内置常量并告警）。与 init_db 分置两个独立 try/except——
    # 术语种子失败只告警不阻塞服务启动（保留常量降级路径）。
    try:
        from app.services.ontology.terminology import (
            invalidate_synonym_cache,
            seed_terminology,
        )

        async with async_session() as session:
            await seed_terminology(session)
        invalidate_synonym_cache()
    except Exception:
        import logging

        logging.getLogger(__name__).exception(
            "术语种子加载失败（保留内置常量降级路径，不阻塞服务启动）"
        )
    await orchestrator.initialize_services()
    # 知识库语料启动幂等增量同步：线上持久卷已有旧 Chroma（embeddings>0）时
    # entrypoint 不重拷新镜像 chroma_seed，这里后台按 content_hash 补齐新增/修订篇目，
    # unchanged 自动跳过；独立后台任务 + 异常兜底，不阻塞服务就绪与启动。
    from app.services.kb_corpus_sync import sync_policy_corpus

    async def _run_kb_corpus_sync() -> None:
        import logging

        log = logging.getLogger(__name__)
        try:
            kb = getattr(orchestrator, "_kb", None)
            if kb is None:
                return
            # 最多 3 次尝试：向量写入失败（嵌入/索引异常）或索引仍不一致时
            # 隔 30s 重试，避免持久卷短暂抖动导致长期只有 FTS 没有向量。
            for attempt in range(1, 4):
                res = await sync_policy_corpus(kb)
                ok = (
                    bool(res.get("synced"))
                    and not res.get("error")
                    and res.get("consistent", True) is not False
                )
                if ok:
                    return
                log.warning(
                    "知识库语料同步第 %d 次未完成: %s",
                    attempt,
                    {k: res.get(k) for k in (
                        "reason", "ingested_count", "chunks",
                        "store_chunks", "chroma_chunks", "error")},
                )
                if attempt < 3:
                    await asyncio.sleep(30)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception(
                "知识库语料启动增量同步失败（保留既有索引，不影响服务运行）"
            )

    kb_sync_task = asyncio.create_task(_run_kb_corpus_sync())
    # 存证链定时锚定（周期可配；0 = 关闭仅手动锚定）
    from app.services.anchor_scheduler import start_anchor_task
    anchor_task = start_anchor_task()
    # 等保三级·安全审计留存（超期归档清理；周期可配；0 = 关闭仅手动）
    from app.services.audit_retention import start_retention_task
    retention_task = start_retention_task()
    # S4 定时备份（等保三级·数据备份；周期可配；0 = 关闭仅手动）
    from app.services.backup_scheduler import start_backup_task
    backup_task = start_backup_task()
    yield
    if not kb_sync_task.done():
        kb_sync_task.cancel()
    for task in (kb_sync_task, anchor_task, retention_task, backup_task):
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


app = FastAPI(
    title="浙江电信·医疗数链平台 · 医疗数据要素可信流通平台",
    description="第二届全球技术创新大赛 AI+医疗专题赛（赛道二）：联邦学习医疗协作 + AI 数据治理 Copilot + "
                "差分隐私与审计存证 + 数据要素流通交易闭环，让医疗数据「可用不可见、可控可计量」",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS 配置：从环境变量读取，默认开放（Demo 模式）
# 生产环境通过 CORS_ORIGINS 收敛为白名单（逗号分隔）
_cors_origins_env = os.getenv("CORS_ORIGINS", "*")
if _cors_origins_env.strip() == "*":
    _cors_origins = ["*"]
    _cors_credentials = False
else:
    _cors_origins = [o.strip() for o in _cors_origins_env.split(",") if o.strip()]
    _cors_credentials = True

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=_cors_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers_middleware(request, call_next):
    """安全响应头（P0-1.2 等保三级·传输加密配套）：

    - 全局：nosniff / DENY 点击劫持 / Referrer-Policy / Permissions-Policy；
    - HSTS 仅生产模式下发（DEMO_MODE=false；演示环境为 HTTP，避免无谓的头）；
      真正的 TLS 1.3 终结由反向代理承担（模板见 deploy/tls/）；
    - CSP：API 纯 JSON 响应 default-src 'none'（最严格）；/docs、/redoc、
      /openapi.json（Swagger UI 需外部脚本）豁免。
    - /digital-body（3D 查看器）：不设 X-Frame-Options，改用 CSP frame-ancestors
      精确放行——数字人体档案页经「魔搭创空间页(modelscope.cn) → 应用(ms.show) →
      查看器」三级嵌套，X-Frame-Options 的 SAMEORIGIN/DENY 按顶层祖先判定会误禁；
      frame-ancestors 'self' https://www.modelscope.cn 允许自身与创空间页嵌套，
      其余站点仍被拦截。
    """
    response = await call_next(request)
    path = request.url.path
    response.headers["X-Content-Type-Options"] = "nosniff"
    if path.startswith("/digital-body"):
        del response.headers["X-Frame-Options"]  # 若下游已设则清除，改由 CSP frame-ancestors 精确控制
        response.headers["Content-Security-Policy"] = "frame-ancestors 'self' https://www.modelscope.cn"
    else:
        response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    if not settings.DEMO_MODE:
        response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
    _docs_paths = ("/docs", "/redoc", "/openapi.json")
    if not path.startswith(_docs_paths) and not path.startswith("/digital-body"):
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    return response


@app.middleware("http")
async def metrics_middleware(request, call_next):
    """请求埋点：按路由模板+状态码计数并记录耗时（/metrics 自身不计数）。"""
    start = time.perf_counter()
    response = await call_next(request)
    if request.url.path not in ("/metrics", "/api/ops/metrics"):
        route_obj = request.scope.get("route")
        route = getattr(route_obj, "path", request.url.path) if route_obj else "unmatched"
        app_metrics.observe_request(route, response.status_code, time.perf_counter() - start)
    return response


@app.get("/metrics", include_in_schema=False)
@app.get("/api/ops/metrics", include_in_schema=False)
async def prometheus_metrics():
    """Prometheus 采集端点（零依赖手写 exposition 格式；仅计数指标，不含个人数据）。

    双路径：/metrics 供直连后端采集；/api/ops/metrics 走同域反代（魔搭 Next
    rewrites 仅转发 /api/*，根路径端点会被前端 404）。
    """
    return PlainTextResponse(
        app_metrics.render_prometheus(demo_mode=settings.DEMO_MODE),
        media_type="text/plain; version=0.0.4",
    )

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(agents.router)
app.include_router(coverage.router)
app.include_router(claims.router)
app.include_router(health_profile.router)
app.include_router(policy.router)
app.include_router(kb.router)
app.include_router(security.router)
app.include_router(screen.router)
app.include_router(federation.router)
app.include_router(federation_nodes.router)
app.include_router(governance.router)
app.include_router(conflicts.router)
app.include_router(triage.router)
app.include_router(rules.router)
app.include_router(marketplace.router)
app.include_router(ontology.router)
app.include_router(exchange.router)
app.include_router(hpcv.router)
app.include_router(evidence.router)
app.include_router(payments.router)
app.include_router(eeg.router)
app.include_router(imaging.router)
app.include_router(cancer.router)
app.include_router(data.router)
app.include_router(body.router)
app.include_router(body_archive.router)
app.include_router(users.router)
app.include_router(drugs.router)

# 数字人体 3D 查看器（静态资源，前端 /body-archive 页面 iframe 嵌入）
_digital_body_dir = Path(__file__).resolve().parent / "static" / "digital-body"
if _digital_body_dir.is_dir():
    app.mount(
        "/digital-body",
        StaticFiles(directory=_digital_body_dir, html=True),
        name="digital-body",
    )


@app.get("/api/health")
async def health_check():
    """基础健康检查（schema 迁移失败时返回 degraded + 诊断详情）"""
    from app.database import get_migration_error

    err = get_migration_error()
    if err:
        resp = {
            "status": "degraded",
            "service": "浙江电信·医疗数链平台",
            "version": "1.0.0",
            "migration_error": err[-2000:],  # 尾部 traceback（含根因）
        }
        if settings.DEMO_MODE:
            return resp  # 演示模式：诊断详情直接可见，便于线上排障
        return {k: v for k, v in resp.items() if k != "migration_error"} | {"migration_error": "（详见容器日志）"}
    return {"status": "ok", "service": "浙江电信·医疗数链平台", "version": "1.0.0"}


@app.get("/api/health/detailed")
async def detailed_health_check():
    """详细健康检查：返回各依赖服务状态（P3-4 容错降级用）

    前端 ApiStatusIndicator 可据此展示 LLM/KB/DB 各项健康度。
    """
    deps = {}

    # LLM 状态
    deps["llm"] = {
        "available": orchestrator._llm is not None and orchestrator._llm.is_available,
        "primary_model": settings.LLM_MODEL,
        "fallback_model": settings.DASHSCOPE_MODEL,
    }

    # 视觉模型状态（影像解读用，未配置 Key 时自动关闭）
    try:
        from app.services.vision_service import get_vision_service
        _vs = get_vision_service()
        vision_ok = _vs is not None
    except Exception:
        vision_ok = False
    deps["vision"] = {
        "available": vision_ok,
        "model": settings.VISION_MODEL,
        "purpose": "医学影像自然语言解读（可选能力，降级不影响主流程）",
    }

    # 知识库状态
    kb_ok = orchestrator._kb is not None
    kb_chunks = 0
    if kb_ok:
        try:
            stats = await orchestrator._kb.get_stats()
            kb_chunks = stats.get("total_chunks", 0)
        except Exception:
            pass
    deps["knowledge_base"] = {"available": kb_ok, "chunks": kb_chunks}

    # 数据库状态
    deps["database"] = {"available": True, "type": "sqlite"}

    # OCR
    deps["ocr"] = {"available": True, "provider": "ocr.space"}

    # EEG 脑电引擎（脑电信号识别模块）
    try:
        import numpy as np  # noqa: F401
        eeg_ok = True
    except Exception:
        eeg_ok = False
    deps["eeg_engine"] = {
        "available": eeg_ok,
        "channels": 4,
        "sample_rate": 256,
        "bands": ["delta", "theta", "alpha", "beta", "gamma"],
    }

    # 医学影像 AI 标注引擎（影像信号识别模块）
    try:
        from app.services.imaging import STUDY_TYPES
        imaging_ok = True
    except Exception:
        imaging_ok = False
    deps["imaging_engine"] = {
        "available": imaging_ok,
        "study_types": list(STUDY_TYPES) if imaging_ok else [],
        "image_size": 512,
        "pipeline": "预处理 → 局部对比度增强 → 连通域分析 → 形态学特征分类",
    }

    # 数字人体档案（档案管家 · 3D 查看器）
    deps["body_archive"] = {
        "available": _digital_body_dir.is_dir(),
        "viewer": "/digital-body/index.html",
        "api": "/api/body-archive/patients",
    }

    # 湖仓一体数据引擎（数据管家模块）
    try:
        from app.services.data_lake import engine as data_lake_engine
        data_engine_ok = True
        warehouse_tables = len(data_lake_engine.WAREHOUSE_TABLES)
    except Exception:
        data_engine_ok = False
        warehouse_tables = 0
    deps["data_engine"] = {
        "available": data_engine_ok,
        "warehouse_tables": warehouse_tables,
        "query_modes": ["template", "nl2sql"],
    }

    # 药品卫士引擎（拍照识别 × 用药安全）
    try:
        drug_engine_ok = True
        drug_modes = ["vision", "ocr_llm", "failed"]
    except Exception:
        drug_engine_ok = False
        drug_modes = []
    deps["drug_engine"] = {
        "available": drug_engine_ok,
        "recognition_modes": drug_modes,
        "endpoints": ["/api/drugs/scan", "/api/drugs/register"],
    }

    # 泛癌卫士引擎（Oncoformer 泛癌预测 · 真模型/预计算双形态）
    try:
        from app.services.cancer import engine as cancer_engine
        cancer_status = cancer_engine.status()
        cancer_ok = True
    except Exception:
        cancer_ok = False
        cancer_status = {}
    deps["cancer_engine"] = {
        "available": cancer_ok,
        "engine_mode": cancer_status.get("engine", "unavailable"),
        "cohort_patients": cancer_status.get("cohort_patients", 0),
        "model": cancer_status.get("model", ""),
    }

    # 联邦学习协作引擎（浙江电信·医疗数链平台底座 · 数据要素协作）
    try:
        from app.services.federated import get_overview
        fed = get_overview()
        fed_ok = True
    except Exception:
        fed_ok = False
        fed = {}
    deps["federated_engine"] = {
        "available": fed_ok,
        "hospitals": len(fed.get("hospitals", [])),
        "task": fed.get("task", ""),
        "privacy": "FedAvg + 差分隐私（DP-FedAvg）+ 审计存证链",
    }

    all_ok = (
        all(d.get("available", False) for k, d in deps.items() if k != "vision")
        and deps["llm"].get("available", False)
    )
    return {
        "status": "ok" if all_ok else "degraded",
        "version": "1.0.0",
        "dependencies": deps,
        "demo_mode": orchestrator._llm is None,  # LLM 不可用时进入降级演示模式
    }
