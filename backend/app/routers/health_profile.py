"""
浙江电信·医疗数链平台 - 健康画像路由

P1-2 升级：接入 health_engine 完整引擎
- 5 维健康评分（基于真实数据 + 用药相互作用影响）
- 用药相互作用检测（基于 drug_interaction_rules.json）
- 主动预警扫描（购药模式、用药中断、就医异常）
- 每条预警带 evidence（数据证据，支撑可解释性）

Agent 分层决策 P1：规则预警结论带 confidence（在场证据高 / 数据缺失低），
按阈值分流——低置信进人工复核队列（services/triage.py），各条预警回注
triage_status；分流只标注不拦截，预警照常下发。
"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud
from app.database import get_db
from app.deps import ScopeDep
from app.services import health_engine, triage
from app.services.eeg import engine as eeg_engine

logger = logging.getLogger(__name__)
# P0 作用域鉴权：本路由全部为 {user_id} 端点，路由级统一挂 ScopeDep（生产模式强制 token 匹配）
router = APIRouter(prefix="/api/health", tags=["健康画像"], dependencies=[ScopeDep])


async def _triage_alerts(db: AsyncSession, user_id: str, alerts: list[dict]) -> None:
    """规则预警结论入分流台账（幂等留痕），分流状态回注到各条预警。

    分流是治理增强层——留痕失败只告警，不影响预警下发。
    """
    try:
        user = await crud.get_user(db, user_id)
        subject_ref = f"user_{user.id:03d}" if user else str(user_id)
        states = await triage.record(db, triage.drafts_from_health_alerts(
            alerts, subject_ref=subject_ref,
            hospital_id=user.hospital_id if user else None))
        for a in alerts:
            if a.get("triage_key") in states:
                a["triage_status"] = states[a["triage_key"]]
    except Exception as e:  # noqa: BLE001
        logger.warning("健康预警置信度分流留痕失败: %s", e)


@router.get("/{user_id}/profile")
async def get_health_profile(user_id: str, db: AsyncSession = Depends(get_db)):
    """生成用户完整健康报告（基于 health_engine）"""
    profile = await crud.get_user_health_profile(db, user_id)
    if not profile.get("found"):
        raise HTTPException(status_code=404, detail=f"用户 {user_id} 不存在")

    medical_records = await crud.get_medical_records(db, user_id, limit=100)
    report = health_engine.assess(profile, medical_records=medical_records)
    d = report.to_dict()
    await _triage_alerts(db, user_id, d["alerts"])

    return {
        **d,
        "chronic_diseases": profile.get("chronic_diseases", []),
        "evidence": {
            "visit_count_6m": profile.get("visit_count_6m", 0),
            "medication_count": len(d.get("medications", [])),
            "annual_medical_cost": profile.get("annual_medical_cost", 0),
            "drug_warning_count": len(d.get("drug_warnings", [])),
        },
    }


@router.get("/{user_id}/alerts")
async def get_health_alerts(user_id: str, db: AsyncSession = Depends(get_db)):
    """获取用户健康预警（含用药相互作用警告）"""
    profile = await crud.get_user_health_profile(db, user_id)
    if not profile.get("found"):
        raise HTTPException(status_code=404, detail=f"用户 {user_id} 不存在")
    medical_records = await crud.get_medical_records(db, user_id, limit=100)
    report = health_engine.assess(profile, medical_records=medical_records)
    # 合并 alerts + drug_warnings
    alerts = report.alerts + [
        {**w, "level": w.get("severity", "medium"), "icon": w.get("icon", "🟡"),
         "desc": w.get("description", ""), "description": w.get("description", "")}
        for w in report.drug_warnings
    ]
    await _triage_alerts(db, user_id, alerts)
    return alerts


@router.get("/{user_id}/proactive-alerts")
async def get_proactive_alerts(user_id: str, db: AsyncSession = Depends(get_db)):
    """主动预警（用户登录时触发，只返回 high/medium 级别）

    P2-3 主动式健康预警推送：体现"主动式服务"范式创新。
    v2.1.0 升级：合并 EEG 脑电预警（BCI×医保创新），脑电异常也会主动推送。
    """
    profile = await crud.get_user_health_profile(db, user_id)
    if not profile.get("found"):
        raise HTTPException(status_code=404, detail=f"用户 {user_id} 不存在")
    alerts = health_engine.scan_proactive_alerts(profile)

    # 合并最近一次 EEG 评估的脑电预警
    eeg_alert_count = 0
    try:
        latest_eeg = await crud.get_latest_eeg_record(db, user_id)
        if latest_eeg and latest_eeg.metrics:
            import json as _json
            metrics = _json.loads(latest_eeg.metrics)
            eeg_alerts = eeg_engine.scan_eeg_alerts(metrics, profile)
            for a in eeg_alerts:
                a["source"] = "eeg"
                a["source_label"] = "脑电卫士"
            alerts.extend(eeg_alerts)
            eeg_alert_count = len(eeg_alerts)
    except Exception as e:
        logger.warning("合并 EEG 预警失败: %s", e)

    # 档案管家：记录整理类提醒（缺少检查时间 → 无法纵向对比）。只关乎档案完整性，不涉及医疗判断。
    try:
        undated = [r for r in await crud.get_body_records(db, user_id) if not r.event_date]
        if undated:
            desc = f"有 {len(undated)} 条健康档案记录缺少检查时间，补充后可用于不同时间点的纵向对比"
            alerts.append({
                "level": "low", "icon": "📇", "title": "健康档案待补充",
                "description": desc, "desc": desc,
                "suggestion": "在对话中告诉档案管家该记录的检查时间即可",
                "source": "body", "source_label": "档案管家",
            })
    except Exception as e:
        logger.warning("合并档案管家提醒失败: %s", e)

    # 只有 health_engine 规则预警带置信度标注，EEG / 档案提醒不入分流台账
    await _triage_alerts(db, user_id, alerts)

    return {
        "user_id": user_id,
        "user_name": profile.get("name"),
        "alert_count": len(alerts),
        "high_count": sum(1 for a in alerts if a.get("level") == "high"),
        "eeg_alert_count": eeg_alert_count,
        "alerts": alerts,
        "summary": f"检测到 {len(alerts)} 项需要关注的健康预警" if alerts else "暂无紧急健康预警",
    }


@router.get("/{user_id}/trends")
async def get_health_trends(user_id: str, months: int = 6, db: AsyncSession = Depends(get_db)):
    """获取用户健康趋势"""
    profile = await crud.get_user_health_profile(db, user_id)
    if not profile.get("found"):
        raise HTTPException(status_code=404, detail=f"用户 {user_id} 不存在")
    medical_records = await crud.get_medical_records(db, user_id, limit=100)
    report = health_engine.assess(profile, medical_records=medical_records)
    return {
        "trends": {"monthly_costs": [{"month": t["month"], "amount": 0} for t in report.trend]},
        "health_trend": report.trend,
    }
