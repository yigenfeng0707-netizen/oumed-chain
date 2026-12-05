"""Solution Exchange 应用质量门（P1-1 · 对标 NHS 应用打包+质保跨院分发）。

NHS 口径：应用须打包并做质量保证才可跨医院分发，形成按临床有用性竞争的市场；
对一线自建「治理的动作是立标准、设质量门，而非禁止」（Tom Bartlett）。

四条自动质量门规则：
1. phi_zero_residual  PHI 零残留：manifest 文本字段经治理引擎扫描无敏感实体
2. eval_score         评估分数达标：manifest.eval_evidence.value ≥ 阈值（默认 0.70）
3. data_classification 数据分级合规：声明的数据域必须是 CDM 对象；触及 4 级
   （敏感健康医疗数据）域时必须声明隐私技术与同意依据
4. security_scan      安全扫描：已扫描且无高危项

全部通过 → 签发质保证书（sha256 哈希）并入存证链，自动上架「应用」类数据产品。

规则参数可演化（P2）：评估分线与 4 级域清单的代码默认值由规则目录
（rule_evolution.RULE_CATALOG）持有；规则表有 active 版本时，调用方把
`active_params(db)` 的结果经 `rules` 传入即生效（热生效，无全局缓存）。
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data_classification import get_field_level
from app.models import DataProduct, ExchangeAdoption, ExchangeApplication
from app.services import rule_evolution
from app.services.governance import deidentify
from app.services.ontology.schema import CDM_OBJECTS

logger = logging.getLogger(__name__)

QA_RULES = ("phi_zero_residual", "eval_score", "data_classification", "security_scan")

# 可演化规则的键（默认值见 rule_evolution.RULE_CATALOG）
_EVAL_RULE = "exchange.eval_threshold"
_CLASSIFICATION_RULE = "exchange.level4_domains"

MANIFEST_TEXT_FIELDS = ("capability", "description", "eval_notes", "security_notes")


def _manifest_text(manifest: dict) -> str:
    return " ".join(str(manifest.get(f) or "") for f in MANIFEST_TEXT_FIELDS)


def _rule_phi(manifest: dict) -> dict:
    text = _manifest_text(manifest)
    if not text.strip():
        return {"rule": "phi_zero_residual", "passed": True,
                "detail": "manifest 无自由文本字段，PHI 零残留成立"}
    result = deidentify(text)
    passed = len(result.entities) == 0
    return {"rule": "phi_zero_residual", "passed": passed,
            "detail": (f"扫描到 {len(result.entities)} 个 PHI 实体："
                       f"{[e['masked'] for e in result.entities][:5]}")
            if not passed else "自由文本 PHI 扫描零残留"}


def _rule_eval(manifest: dict, rules: dict | None = None) -> dict:
    p = rule_evolution.params(rules, _EVAL_RULE)
    evidence = manifest.get("eval_evidence") or {}
    try:
        value = float(evidence.get("value"))
    except (TypeError, ValueError):
        return {"rule": "eval_score", "passed": False,
                "detail": "缺评估证据 eval_evidence.value（数值）"}
    try:
        threshold = float(evidence.get("threshold", p["threshold"]))
    except (TypeError, ValueError):
        threshold = p["threshold"]
    threshold = max(threshold, p["min_threshold"])
    metric = str(evidence.get("metric", "accuracy"))
    passed = value >= threshold
    return {"rule": "eval_score", "passed": passed,
            "detail": f"{metric}={value:.4f}，阈值 {threshold:.2f}——"
                      f"{'达标' if passed else '未达标'}"}


def _object_max_level(object_key: str) -> int | None:
    obj = CDM_OBJECTS.get(object_key)
    if obj is None:
        return None
    levels = [get_field_level(t, f) for t in obj.primary_tables
              for f in _table_fields(t)]
    levels = [x for x in levels if x]
    return max(levels) if levels else None


def _table_fields(table: str) -> list[str]:
    from app.data_classification import registry
    return list(registry().get(table, {}))


def _rule_classification(manifest: dict, rules: dict | None = None) -> dict:
    level4_objects = set(rule_evolution.params(rules, _CLASSIFICATION_RULE)["objects"])
    domains = manifest.get("data_domains") or []
    if not domains:
        return {"rule": "data_classification", "passed": False,
                "detail": "未声明数据域 data_domains（应用触碰的 CDM 对象清单）"}
    unknown = [d for d in domains if d not in CDM_OBJECTS]
    if unknown:
        return {"rule": "data_classification", "passed": False,
                "detail": f"未知数据域（非 CDM 对象）：{unknown}"}
    level4 = [d for d in domains if d in level4_objects]
    if level4:
        has_privacy = bool(str(manifest.get("privacy_tech") or "").strip())
        has_consent = bool(str(manifest.get("consent_basis") or "").strip())
        if not (has_privacy and has_consent):
            return {"rule": "data_classification", "passed": False,
                    "detail": (f"触及 4 级敏感健康数据域 {level4}，"
                               "须声明 privacy_tech 与 consent_basis")}
        return {"rule": "data_classification", "passed": True,
                "detail": f"数据域 {domains} 分级合规（4 级域已声明隐私技术与同意依据）"}
    return {"rule": "data_classification", "passed": True,
            "detail": f"数据域 {domains} 分级合规"}


def _rule_security(manifest: dict) -> dict:
    scan = manifest.get("security_scan") or {}
    if not scan.get("scanned"):
        return {"rule": "security_scan", "passed": False,
                "detail": "未声明安全扫描（security_scan.scanned）"}
    try:
        high = int(scan.get("high_severity", -1))
    except (TypeError, ValueError):
        high = -1
    if high < 0:
        return {"rule": "security_scan", "passed": False,
                "detail": "安全扫描缺 high_severity 计数"}
    if high > 0:
        return {"rule": "security_scan", "passed": False,
                "detail": f"存在 {high} 个高危项，须修复后重新提交"}
    return {"rule": "security_scan", "passed": True,
            "detail": f"安全扫描通过（扫描器 {scan.get('scanner', '未注明')}，高危 0）"}


def run_qa(manifest: dict, rules: dict | None = None) -> list[dict]:
    """执行四规则质量门，返回逐规则结论。rules=规则表 active 参数（缺省回落代码默认值）。"""
    return [_rule_phi(manifest), _rule_eval(manifest, rules),
            _rule_classification(manifest, rules), _rule_security(manifest)]


def certificate_hash_for(app: ExchangeApplication) -> str:
    """质保证书哈希：sha256(申请内容 + QA 结论 + 签发时间)。"""
    payload = json.dumps({
        "id": app.id, "app_name": app.app_name, "provider": app.provider,
        "version": app.version, "manifest": app.manifest,
        "qa_results": app.qa_results,
        "issued_at": (app.reviewed_at or app.created_at).isoformat()
        if (app.reviewed_at or app.created_at) else "",
    }, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


async def _append_chain(db: AsyncSession, app: ExchangeApplication):
    """申请记录入存证链：event_hash = sha256(prev_hash + 本申请摘要)。"""
    last = (await db.execute(
        select(ExchangeApplication)
        .where(ExchangeApplication.event_hash.isnot(None))
        .order_by(ExchangeApplication.created_at.desc())
        .limit(1))).scalar_one_or_none()
    app.prev_hash = last.event_hash if last else "0" * 64
    payload = json.dumps({
        "id": app.id, "app_name": app.app_name, "provider": app.provider,
        "status": app.status, "certificate_hash": app.certificate_hash,
        "created_at": app.created_at.isoformat() if app.created_at else "",
    }, ensure_ascii=False, sort_keys=True)
    app.event_hash = hashlib.sha256(
        (app.prev_hash + hashlib.sha256(payload.encode()).hexdigest()).encode()
    ).hexdigest()


async def submit_application(db: AsyncSession, *, app_name: str, provider: str,
                             manifest: dict, version: str = "1.0",
                             self_built: bool = False) -> ExchangeApplication:
    """提交上架申请：自动质量门 → 全过签发证书并自动上架数据产品。"""
    qa = run_qa(manifest, await rule_evolution.active_params(db))
    all_passed = all(r["passed"] for r in qa)
    app = ExchangeApplication(
        id=str(uuid.uuid4()),
        app_name=app_name, provider=provider, version=version,
        self_built=self_built, manifest=json.dumps(manifest, ensure_ascii=False),
        qa_results=json.dumps(qa, ensure_ascii=False),
        status="certified" if all_passed else "rejected",
        reviewed_at=datetime.now(UTC),
        reviewer_note="自动质量门全部通过，质保证书已签发" if all_passed
        else "自动质量门未通过：" + "；".join(r["detail"] for r in qa if not r["passed"])[:480],
    )
    if all_passed:
        app.certificate_hash = certificate_hash_for(app)
        # 自动上架为「应用」类数据产品（进入既有市场流通）
        product = DataProduct(
            id=str(uuid.uuid4()), name=app_name, provider=provider,
            data_type="应用",
            description=f"[质保应用 {app.id}] {manifest.get('capability', '')} "
                        f"质保证书 {app.certificate_hash[:16]}…",
            sample_count=0, price=int(manifest.get("price", 0)), price_unit="年",
            privacy_tech=str(manifest.get("privacy_tech", "")),
        )
        db.add(product)
        app.product_id = product.id
    await _append_chain(db, app)
    db.add(app)
    await db.commit()
    return app


def application_to_dict(app: ExchangeApplication) -> dict:
    return {
        "id": app.id, "app_name": app.app_name, "provider": app.provider,
        "version": app.version, "self_built": app.self_built,
        "manifest": json.loads(app.manifest or "{}"),
        "qa_results": json.loads(app.qa_results or "[]"),
        "certificate_hash": app.certificate_hash,
        "status": app.status, "reviewer_note": app.reviewer_note,
        "product_id": app.product_id,
        "prev_hash": app.prev_hash, "event_hash": app.event_hash,
        "created_at": app.created_at.isoformat() if app.created_at else None,
        "reviewed_at": app.reviewed_at.isoformat() if app.reviewed_at else None,
    }


async def adoption_stats(db: AsyncSession, app_id: str) -> dict:
    """跨院采用统计（P1-3）：采用/调用/评分——数字与写入点精确一致。"""
    rows = (await db.execute(
        select(ExchangeAdoption).where(ExchangeAdoption.app_id == app_id)
        .order_by(ExchangeAdoption.created_at))).scalars().all()
    adopts = [r for r in rows if r.event == "adopt"]
    calls = [r for r in rows if r.event == "call"]
    rates = [r for r in rows if r.event == "rate" and r.score is not None]
    return {
        "app_id": app_id,
        "adoption_count": len(adopts),
        "adopting_hospitals": sorted({r.hospital for r in adopts}),
        "total_calls": len(calls),
        "rating_count": len(rates),
        "avg_rating": round(sum(r.score for r in rates) / len(rates), 2) if rates else None,
        "recent": [{"hospital": r.hospital, "event": r.event, "score": r.score,
                    "created_at": r.created_at.isoformat() if r.created_at else None}
                   for r in rows[-10:]],
    }
