"""动态指挥大屏只读聚合接口（GET /api/screen/overview）。

设计约束（见大屏接口审计）：
- 公开只读：不挂 SessionDep / require_roles，DEMO_MODE=true/false 均匿名 200，
  避免严格模式下匿名轮询写 access_denial_logs；返回体仅含聚合数字、白名单元数据
  与哈希摘要，绝不含 PHI、患者姓名、结论/依据自由文本、事件 payload、申请 manifest。
- 轻量：不调用会实时重训/重跑的重接口（/ontology/lighthouse、/api/evidence、
  /federation/benchmark）；直接对已落库表做 GROUP BY / COUNT，按 15s TTL 内存缓存，
  验链与 KB 统计按 60s 单独缓存；单 worker 下 asyncio.Lock 双检防惊群。
- 容错：每个模块独立 try/except，失败回滚并返回 {available: false, error: "query_failed"}，
  顶层始终 200，不把异常细节暴露到公屏。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime

from fastapi import APIRouter
from sqlalchemy import func, select

from app.config import settings
from app.database import async_session
from app.models import (
    AccessDenialLog,
    ChainAnchor,
    DataAuthorization,
    DataProduct,
    DataTransaction,
    DistributedJob,
    ExchangeAdoption,
    ExchangeApplication,
    FederatedNode,
    FederationJob,
    GovernanceConflict,
    GovernanceRule,
    GovernedRecord,
    HpcvEndoscopy,
    HpcvGateRun,
    HpcvLabel,
    HpcvResident,
    HpcvScreeningVisit,
    Hospital,
    MedicalRecord,
    MedicationRecord,
    ImagingRecord,
    EEGRecord,
    PropagationEvent,
    TriageItem,
)
from app.services.hpcv.real_caliber import real_caliber
from app.services.ontology.propagation import rules_catalog
from app.services.ontology.schema import (
    CDM_OBJECTS,
    SCHEMA_VERSION,
    schema_fingerprint,
)
from app.services.ontology.relations import CDM_RELATIONS

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/screen", tags=["动态大屏"])

OVERVIEW_TTL = 15.0
CHAIN_TTL = 60.0
KB_TTL = 60.0

_CACHE: dict[str, tuple[float, dict]] = {}
_LOCK = asyncio.Lock()

_EVENT_LABELS: dict[str, str] = {
    "encounter.cancelled": "就诊取消",
    "patient.transferred": "患者转院",
    "cohort.merged": "队列主索引合并",
    "cohort.consent_withdrawn": "授权撤回",
    "triage.reviewed": "人工复核",
    "conflict.adjudicated": "冲突裁定",
    "rule.activated": "规则上线",
    "rule.retired": "规则淘汰",
    "medication.changed": "用药变更",
    "authorization.changed": "授权变更",
    "record.governed": "病历治理",
    "dataset.published": "数据产品上架",
    "exchange.certified": "质保认证",
    "exchange.rejected": "质保驳回",
    "exchange.delisted": "应用下架",
    "exchange.adopted": "跨院采用",
}


def clear_cache() -> None:
    """测试/运维用：清空进程内聚合缓存。"""
    _CACHE.clear()


def _iso(dt) -> str | None:
    if dt is None:
        return None
    try:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.isoformat()
    except Exception:  # noqa: BLE001
        return None


def _short(value: str | None, n: int = 12) -> str | None:
    if not value:
        return None
    return value[:n]


def _json_load(text: str | None, default):
    try:
        return json.loads(text or "")
    except Exception:  # noqa: BLE001
        return default


def _is_sha256_hex(value) -> bool:
    if not isinstance(value, str) or len(value) != 64:
        return False
    return all(c in "0123456789abcdef" for c in value)


def _group_counts(rows) -> dict[str, int]:
    out: dict[str, int] = {}
    for key, count in rows:
        k = str(key) if key is not None else "unknown"
        out[k] = int(count or 0)
    return out


# ----------------------------------------------------------------------
# 分模块聚合（每个函数独立容错）
# ----------------------------------------------------------------------


async def _sec_ontology(db) -> dict:
    counts = {}
    table_models = [
        MedicalRecord, MedicationRecord, ImagingRecord, EEGRecord, DataAuthorization,
    ]
    for model in table_models:
        try:
            counts[model.__tablename__] = int(
                (await db.execute(select(func.count()).select_from(model))).scalar() or 0
            )
        except Exception:  # noqa: BLE001
            counts[model.__tablename__] = 0
    return {
        "available": True,
        "schema_version": SCHEMA_VERSION,
        "fingerprint": schema_fingerprint()[:23],
        "objects": len(CDM_OBJECTS),
        "attributes": sum(len(o.attributes) for o in CDM_OBJECTS.values()),
        "relations": len(CDM_RELATIONS),
        "nodes": [
            {"key": k, "label": o.label, "kind": o.kind}
            for k, o in CDM_OBJECTS.items()
        ],
        "edges": [
            {"source": r.source, "target": r.target, "label": r.label}
            for r in CDM_RELATIONS
        ],
        "table_counts": counts,
    }


async def _sec_governance(db) -> dict:
    triage_rows = (
        await db.execute(select(TriageItem.status, func.count()).group_by(TriageItem.status))
    ).all()
    triage_by_status = _group_counts(triage_rows)
    triage_total = sum(triage_by_status.values())
    source_rows = (
        await db.execute(select(TriageItem.source, func.count()).group_by(TriageItem.source))
    ).all()
    auto_rate = (
        round(triage_by_status.get("auto", 0) / triage_total, 4) if triage_total else 0.0
    )

    threshold = 0.6
    rule_row = (
        await db.execute(
            select(GovernanceRule.params)
            .where(GovernanceRule.module == "triage", GovernanceRule.status == "active")
            .order_by(GovernanceRule.version.desc())
            .limit(1)
        )
    ).scalar()
    if rule_row:
        params = _json_load(rule_row, {})
        if isinstance(params, dict) and isinstance(params.get("threshold"), (int, float)):
            threshold = float(params["threshold"])

    conflict_rows = (
        await db.execute(
            select(GovernanceConflict.status, func.count()).group_by(GovernanceConflict.status)
        )
    ).all()
    rule_status_rows = (
        await db.execute(select(GovernanceRule.status, func.count()).group_by(GovernanceRule.status))
    ).all()
    governed_row = (
        await db.execute(
            select(func.count(), func.coalesce(func.sum(GovernedRecord.entity_count), 0))
        )
    ).one()
    engine_rows = (
        await db.execute(
            select(GovernedRecord.engine, func.count()).group_by(GovernedRecord.engine)
        )
    ).all()
    denial_count = int(
        (
            await db.execute(
                select(func.count())
                .select_from(AccessDenialLog)
                .where(AccessDenialLog.status_code.in_((401, 403)))
            )
        ).scalar()
        or 0
    )
    active_hospitals = int(
        (
            await db.execute(
                select(func.count()).select_from(Hospital).where(Hospital.status == "active")
            )
        ).scalar()
        or 0
    )
    return {
        "available": True,
        "triage": {
            "total": triage_total,
            "by_status": triage_by_status,
            "by_source": _group_counts(source_rows),
            "auto_rate": auto_rate,
            "threshold": threshold,
        },
        "conflicts": {"by_status": _group_counts(conflict_rows)},
        "rules": {"by_status": _group_counts(rule_status_rows)},
        "governed_records": {
            "total": int(governed_row[0] or 0),
            "phi_entities": int(governed_row[1] or 0),
            "by_engine": _group_counts(engine_rows),
        },
        "access_denials": {"count_401_403": denial_count},
        "active_hospitals": active_hospitals,
    }


async def _sec_federation(db) -> dict:
    job_status_rows = (
        await db.execute(select(FederationJob.status, func.count()).group_by(FederationJob.status))
    ).all()
    job_total = int(
        (await db.execute(select(func.count()).select_from(FederationJob))).scalar() or 0
    )
    latest_done = (
        await db.execute(
            select(FederationJob.task, FederationJob.result, FederationJob.created_at)
            .where(FederationJob.status == "done")
            .order_by(FederationJob.seq.desc())
            .limit(1)
        )
    ).first()
    final_auc = None
    latest_task = None
    latest_done_at = None
    if latest_done is not None:
        latest_task = latest_done[0]
        result = _json_load(latest_done[1], {})
        if isinstance(result, dict):
            val = result.get("final_auc")
            if isinstance(val, (int, float)):
                final_auc = round(float(val), 4)
        latest_done_at = _iso(latest_done[2])

    recent_jobs = (
        await db.execute(
            select(
                FederationJob.task,
                FederationJob.rounds,
                FederationJob.dp_sigma,
                FederationJob.status,
                FederationJob.duration_ms,
                FederationJob.event_hash,
                FederationJob.created_at,
            )
            .order_by(FederationJob.seq.desc())
            .limit(5)
        )
    ).all()
    node_rows = (
        await db.execute(select(FederatedNode.status, func.count()).group_by(FederatedNode.status))
    ).all()
    node_total = int(
        (await db.execute(select(func.count()).select_from(FederatedNode))).scalar() or 0
    )
    dist_status_rows = (
        await db.execute(select(DistributedJob.status, func.count()).group_by(DistributedJob.status))
    ).all()
    dist_total = int(
        (await db.execute(select(func.count()).select_from(DistributedJob))).scalar() or 0
    )
    return {
        "available": True,
        "jobs": {
            "total": job_total,
            "by_status": _group_counts(job_status_rows),
            "latest_task": latest_task,
            "latest_final_auc": final_auc,
            "latest_done_at": latest_done_at,
            "recent": [
                {
                    "task": r[0],
                    "rounds": int(r[1] or 0),
                    "dp_sigma": float(r[2] or 0.0),
                    "status": r[3],
                    "duration_ms": int(r[4]) if r[4] is not None else None,
                    "hash": _short(r[5]),
                    "ts": _iso(r[6]),
                }
                for r in recent_jobs
            ],
        },
        "nodes": {"total": node_total, "by_status": _group_counts(node_rows)},
        "distributed": {"total": dist_total, "by_status": _group_counts(dist_status_rows)},
    }


async def _sec_market(db) -> dict:
    product_rows = (
        await db.execute(select(DataProduct.data_type, func.count()).group_by(DataProduct.data_type))
    ).all()
    product_total = int(
        (await db.execute(select(func.count()).select_from(DataProduct))).scalar() or 0
    )
    on_sale = int(
        (
            await db.execute(
                select(func.count()).select_from(DataProduct).where(DataProduct.status == "在售")
            )
        ).scalar()
        or 0
    )
    tx_row = (
        await db.execute(
            select(
                func.count(),
                func.coalesce(func.sum(DataTransaction.amount), 0),
            )
        )
    ).one()
    completed_amount = int(
        (
            await db.execute(
                select(func.coalesce(func.sum(DataTransaction.amount), 0)).where(
                    DataTransaction.status == "已成交"
                )
            )
        ).scalar()
        or 0
    )
    recent_tx = (
        await db.execute(
            select(
                DataTransaction.product_name,
                DataTransaction.buyer,
                DataTransaction.amount,
                DataTransaction.status,
                DataTransaction.event_hash,
                DataTransaction.created_at,
            )
            .order_by(DataTransaction.seq.desc())
            .limit(5)
        )
    ).all()
    app_rows = (
        await db.execute(
            select(ExchangeApplication.status, func.count()).group_by(ExchangeApplication.status)
        )
    ).all()
    app_total = int(
        (await db.execute(select(func.count()).select_from(ExchangeApplication))).scalar() or 0
    )
    recent_apps = (
        await db.execute(
            select(
                ExchangeApplication.app_name,
                ExchangeApplication.provider,
                ExchangeApplication.status,
                ExchangeApplication.self_built,
                ExchangeApplication.certificate_hash,
                ExchangeApplication.created_at,
            )
            .order_by(ExchangeApplication.seq.desc())
            .limit(5)
        )
    ).all()
    adoption_rows = (
        await db.execute(
            select(ExchangeAdoption.event, func.count()).group_by(ExchangeAdoption.event)
        )
    ).all()
    return {
        "available": True,
        "products": {
            "total": product_total,
            "on_sale": on_sale,
            "by_type": _group_counts(product_rows),
        },
        "transactions": {
            "total": int(tx_row[0] or 0),
            "total_amount": int(tx_row[1] or 0),
            "completed_amount": completed_amount,
            "recent": [
                {
                    "product_name": r[0],
                    "buyer": r[1],
                    "amount": int(r[2] or 0),
                    "status": r[3],
                    "hash": _short(r[4]),
                    "ts": _iso(r[5]),
                }
                for r in recent_tx
            ],
        },
        "exchange": {
            "total": app_total,
            "by_status": _group_counts(app_rows),
            "recent": [
                {
                    "app_name": r[0],
                    "provider": r[1],
                    "status": r[2],
                    "self_built": bool(r[3]),
                    "hash": _short(r[4] or ""),
                    "ts": _iso(r[5]),
                }
                for r in recent_apps
            ],
        },
        "adoptions": {"by_event": _group_counts(adoption_rows)},
    }


async def _sec_hpcv(db) -> dict:
    residents = int(
        (await db.execute(select(func.count()).select_from(HpcvResident))).scalar() or 0
    )
    visits = int(
        (await db.execute(select(func.count()).select_from(HpcvScreeningVisit))).scalar() or 0
    )
    valid_persons = int(
        (
            await db.execute(
                select(func.count())
                .select_from(HpcvScreeningVisit)
                .where(HpcvScreeningVisit.valid_person.is_(True))
            )
        ).scalar()
        or 0
    )
    endoscopies = int(
        (await db.execute(select(func.count()).select_from(HpcvEndoscopy))).scalar() or 0
    )
    label_rows = (
        await db.execute(select(HpcvLabel.status, func.count()).group_by(HpcvLabel.status))
    ).all()
    label_total = int(
        (await db.execute(select(func.count()).select_from(HpcvLabel))).scalar() or 0
    )
    latest_gate = (
        await db.execute(
            select(
                HpcvGateRun.batch_id,
                HpcvGateRun.passed_count,
                HpcvGateRun.total_count,
                HpcvGateRun.certificate_hash,
                HpcvGateRun.created_at,
            )
            .order_by(HpcvGateRun.seq.desc())
            .limit(1)
        )
    ).first()

    rc = real_caliber()
    return {
        "available": True,
        "cohort": {
            "residents": residents,
            "visits": visits,
            "valid_persons": valid_persons,
            "endoscopies": endoscopies,
            "labels_total": label_total,
            "labels_by_status": _group_counts(label_rows),
        },
        "latest_gate": (
            {
                "batch_id": latest_gate[0],
                "passed": int(latest_gate[1] or 0),
                "total": int(latest_gate[2] or 0),
                "certificate_hash": _short(latest_gate[3], 16),
                "ts": _iso(latest_gate[4]),
            }
            if latest_gate is not None
            else None
        ),
        "real_caliber": {
            "dataset_version": rc.get("dataset_version"),
            "sample_size": rc.get("sample_size"),
            "kappa": (rc.get("double_annotation") or {}).get("kappa"),
            "gates": rc.get("gates") or {},
            "valid_persons": rc.get("valid_persons") or {},
            "endoscopy": rc.get("endoscopy") or {},
            "s_distribution": rc.get("s_distribution") or {},
            "updated_at": rc.get("updated_at"),
            "disclaimer": rc.get("disclaimer"),
        },
    }


async def _sec_chains(db) -> dict:
    # 本体传播事件链：只取 (seq, prev_hash, event_hash) 三列校验连续性
    rows = (
        await db.execute(
            select(
                PropagationEvent.seq,
                PropagationEvent.prev_hash,
                PropagationEvent.event_hash,
                PropagationEvent.id,
            ).order_by(PropagationEvent.seq.asc())
        )
    ).all()
    prev = "0" * 64
    valid = True
    broken_at = None
    for seq, prev_hash, event_hash, event_id in rows:
        if prev_hash != prev or not _is_sha256_hex(event_hash):
            valid = False
            broken_at = _short(event_id, 8)
            break
        prev = event_hash

    def _link_check(link_rows) -> dict:
        prev_h = "0" * 64
        ok = True
        cnt = 0
        for p_hash, e_hash in link_rows:
            cnt += 1
            if p_hash not in (None, "", prev_h) or not _is_sha256_hex(e_hash):
                ok = False
                break
            prev_h = e_hash
        return {"valid": ok, "count": cnt}

    fed_rows = (
        await db.execute(
            select(FederationJob.prev_hash, FederationJob.event_hash)
            .order_by(FederationJob.seq.asc())
        )
    ).all()
    tx_rows = (
        await db.execute(
            select(DataTransaction.prev_hash, DataTransaction.event_hash)
            .order_by(DataTransaction.seq.asc())
        )
    ).all()
    anchor_rows = (
        await db.execute(
            select(ChainAnchor.status, func.count()).group_by(ChainAnchor.status)
        )
    ).all()
    latest_anchor = (
        await db.execute(
            select(
                ChainAnchor.tip_hash,
                ChainAnchor.status,
                ChainAnchor.event_count,
                ChainAnchor.created_at,
            )
            .order_by(ChainAnchor.created_at.desc(), ChainAnchor.id.desc())
            .limit(1)
        )
    ).first()
    return {
        "available": True,
        "propagation": {
            "valid": valid,
            "count": len(rows),
            "broken_at": broken_at,
        },
        "federation": _link_check(fed_rows),
        "market": _link_check(tx_rows),
        "anchors": {
            "total": sum(int(c or 0) for _, c in anchor_rows),
            "by_status": _group_counts(anchor_rows),
            "latest": (
                {
                    "tip_hash": _short(latest_anchor[0], 16),
                    "status": latest_anchor[1],
                    "event_count": int(latest_anchor[2] or 0),
                    "ts": _iso(latest_anchor[3]),
                }
                if latest_anchor is not None
                else None
            ),
        },
    }


async def _sec_feed(db) -> list[dict]:
    feed: list[dict] = []
    event_labels = {r.get("event_type"): r.get("label") for r in rules_catalog()}
    event_labels.update(_EVENT_LABELS)

    # 1) 传播事件（仅安全字段，丢弃 payload / affected / 完整 source_object）
    prop_rows = (
        await db.execute(
            select(
                PropagationEvent.event_type,
                PropagationEvent.source_object,
                PropagationEvent.affected_count,
                PropagationEvent.status,
                PropagationEvent.event_hash,
                PropagationEvent.created_at,
            )
            .order_by(PropagationEvent.seq.desc())
            .limit(6)
        )
    ).all()
    for etype, source_obj, affected, status, ehash, ts in prop_rows:
        label = event_labels.get(etype, etype)
        src_key = (source_obj or "").split(":", 1)[0]
        src_label = CDM_OBJECTS[src_key].label if src_key in CDM_OBJECTS else "业务对象"
        feed.append({
            "kind": "ontology",
            "title": f"本体传播 · {label} · 影响 {int(affected or 0)} 个{src_label}",
            "status": status or "",
            "hash": _short(ehash),
            "ts": _iso(ts),
            "_dt": ts,
        })

    # 2) 联邦任务存证
    fed_rows = (
        await db.execute(
            select(
                FederationJob.task,
                FederationJob.status,
                FederationJob.rounds,
                FederationJob.event_hash,
                FederationJob.created_at,
            )
            .order_by(FederationJob.seq.desc())
            .limit(4)
        )
    ).all()
    status_zh = {"done": "完成", "running": "运行中", "failed": "失败"}
    for task, status, rounds, ehash, ts in fed_rows:
        feed.append({
            "kind": "federation",
            "title": f"联邦存证 · {task} · {status_zh.get(status, status)}（{int(rounds or 0)} 轮）",
            "status": status or "",
            "hash": _short(ehash),
            "ts": _iso(ts),
            "_dt": ts,
        })

    # 3) 交易存证
    tx_rows = (
        await db.execute(
            select(
                DataTransaction.product_name,
                DataTransaction.amount,
                DataTransaction.status,
                DataTransaction.event_hash,
                DataTransaction.created_at,
            )
            .order_by(DataTransaction.seq.desc())
            .limit(4)
        )
    ).all()
    for name, amount, status, ehash, ts in tx_rows:
        feed.append({
            "kind": "market",
            "title": f"要素流通 · {name} · ¥{int(amount or 0)} · {status}",
            "status": status or "",
            "hash": _short(ehash),
            "ts": _iso(ts),
            "_dt": ts,
        })

    # 4) 质保门证书
    app_rows = (
        await db.execute(
            select(
                ExchangeApplication.app_name,
                ExchangeApplication.status,
                ExchangeApplication.certificate_hash,
                ExchangeApplication.created_at,
            )
            .order_by(ExchangeApplication.seq.desc())
            .limit(4)
        )
    ).all()
    app_status_zh = {"certified": "认证通过", "rejected": "驳回", "pending": "待审", "delisted": "已下架"}
    for name, status, chash, ts in app_rows:
        feed.append({
            "kind": "exchange",
            "title": f"质保门 · {name} · {app_status_zh.get(status, status)}",
            "status": status or "",
            "hash": _short(chash or ""),
            "ts": _iso(ts),
            "_dt": ts,
        })

    # 5) HPCV 门禁证书
    gate_rows = (
        await db.execute(
            select(
                HpcvGateRun.batch_id,
                HpcvGateRun.passed_count,
                HpcvGateRun.total_count,
                HpcvGateRun.certificate_hash,
                HpcvGateRun.created_at,
            )
            .order_by(HpcvGateRun.seq.desc())
            .limit(3)
        )
    ).all()
    for batch, passed, total, chash, ts in gate_rows:
        feed.append({
            "kind": "hpcv",
            "title": f"HPCV 门禁 · {batch} · 通过 {int(passed or 0)}/{int(total or 0)}",
            "status": "passed" if passed == total else "failed",
            "hash": _short(chash, 16),
            "ts": _iso(ts),
            "_dt": ts,
        })

    # 6) 外部链尖锚定
    anchor_rows = (
        await db.execute(
            select(
                ChainAnchor.status,
                ChainAnchor.event_count,
                ChainAnchor.tip_hash,
                ChainAnchor.created_at,
            )
            .order_by(ChainAnchor.created_at.desc(), ChainAnchor.id.desc())
            .limit(3)
        )
    ).all()
    for status, ev_count, tip, ts in anchor_rows:
        feed.append({
            "kind": "anchor",
            "title": f"链尖锚定 · {'RFC3161 已锚定' if status == 'anchored' else '离线降级留痕'} · 覆盖 {int(ev_count or 0)} 事件",
            "status": status or "",
            "hash": _short(tip, 16),
            "ts": _iso(ts),
            "_dt": ts,
        })

    feed.sort(key=lambda x: x["_dt"].timestamp() if x["_dt"] is not None else 0.0, reverse=True)
    for item in feed:
        item.pop("_dt", None)
    return feed[:15]


async def _sec_kb_and_llm() -> dict:
    from app.services import orchestrator

    kb = getattr(orchestrator, "_kb", None)
    kb_out = {"available": False, "total_documents": 0, "total_chunks": 0, "category_count": 0}
    if kb is not None:
        try:
            stats = await kb.get_stats()
            if isinstance(stats, dict):
                kb_out = {
                    "available": bool(stats.get("available", stats.get("status") == "已初始化")),
                    "total_documents": int(stats.get("total_documents") or 0),
                    "total_chunks": int(stats.get("total_chunks") or 0),
                    "category_count": int(stats.get("category_count") or 0),
                }
        except Exception:  # noqa: BLE001
            logger.exception("大屏 KB 统计读取失败")
    llm = getattr(orchestrator, "_llm", None)
    llm_available = bool(llm is not None and getattr(llm, "is_available", False))
    return {"available": True, "kb": kb_out, "llm_available": llm_available}


# ----------------------------------------------------------------------
# 聚合入口（分层 TTL 缓存）
# ----------------------------------------------------------------------


async def _guarded(name: str, fn, *args, default=None) -> dict:
    try:
        return await fn(*args)
    except Exception:  # noqa: BLE001
        logger.exception("大屏聚合模块 %s 失败", name)
        try:
            db = args[0]
            await db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return default if default is not None else {"available": False, "error": "query_failed"}


async def build_overview(session_factory=None) -> dict:
    """组装大屏总览（公开只读、无 PHI）。测试可注入 session_factory。"""
    factory = session_factory or async_session
    now = time.monotonic()

    async with _LOCK:
        cached = _CACHE.get("overview")
        if cached and now - cached[0] < OVERVIEW_TTL:
            return cached[1]

        result: dict = {
            "generated_at": datetime.now(UTC).isoformat(),
            "cache_ttl_seconds": int(OVERVIEW_TTL),
            "demo_mode": bool(settings.DEMO_MODE),
        }

        async with factory() as db:
            result["ontology"] = await _guarded("ontology", _sec_ontology, db)
            result["governance"] = await _guarded("governance", _sec_governance, db)
            result["federation"] = await _guarded("federation", _sec_federation, db)
            result["market"] = await _guarded("market", _sec_market, db)
            result["hpcv"] = await _guarded("hpcv", _sec_hpcv, db)

            chain_cached = _CACHE.get("chains")
            if chain_cached and now - chain_cached[0] < CHAIN_TTL:
                result["chains"] = chain_cached[1]
            else:
                result["chains"] = await _guarded("chains", _sec_chains, db)
                if result["chains"].get("available"):
                    _CACHE["chains"] = (now, result["chains"])

            result["feed"] = await _guarded("feed", _sec_feed, db, default=[])

        kb_cached = _CACHE.get("kb")
        if kb_cached and now - kb_cached[0] < KB_TTL:
            kb_section = kb_cached[1]
        else:
            kb_section = await _guarded("kb", _sec_kb_and_llm)
            _CACHE["kb"] = (now, kb_section)
        result["kb"] = kb_section.get("kb", {"available": False})
        result["llm_available"] = bool(kb_section.get("llm_available", False))

        _CACHE["overview"] = (now, result)
        return result


@router.get("/overview")
async def screen_overview():
    """动态大屏聚合总览（公开只读，15s 缓存，无 PHI/自由文本）。"""
    return await build_overview()
