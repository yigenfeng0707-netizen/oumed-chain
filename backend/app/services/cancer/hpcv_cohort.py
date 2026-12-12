"""泛癌卫士 · HPCV 专病队列视图（胃癌风险分层，规则评分版）。

按医院标准 V1.1 初筛风险评分框架对 HPCV 队列做胃癌风险分层：
- 特征时点严格 T0/T1（筛查前问卷 + 检测结果），不使用 T2（内镜/病理）结局
  预测 T2 标签——防标签泄漏（课题评审意见 A4 的平台侧落实）；
- 引擎标识 engine="hpcv_risk_score"、source="hpcv_gv10"，与 Oncoformer
  （synthetic_visits/compass_cohort）并列；不强行映射 17 列 EHR 特征
  （幽门螺杆菌队列特征与心衰 EHR 语义不匹配，不造假）；
- 高风险结论进 triage 医师在环（source="hpcv"，conclusion_key=gastric_risk:*）。

因子权重为课题组建议值（医院标准 V1.1 风险评分框架：0-39 低 / 40-59 中 / ≥60 高，
报警症状为独立判定项），正式权重由医院与质控中心每年复核。
"""

from __future__ import annotations

import pandas as pd

ENGINE = "hpcv_risk_score"
SOURCE = "hpcv_gv10"

# 风险等级阈值（医院标准 V1.1 框架）
LEVEL_LOW, LEVEL_MID, LEVEL_HIGH = "低", "中", "高"
LOW_MAX, HIGH_MIN = 39, 60


def assess_resident(row: dict) -> dict:
    """一人一档行 → 胃癌风险分层（T0/T1 特征，规则评分，0-100）。"""
    age_group = str(row.get("age_group", ""))
    age_lo = int(age_group.split("-")[0]) if "-" in age_group else 0
    gender = str(row.get("gender", ""))
    symptom = _symptom_factor(row)
    state = str(row.get("infection_state", ""))

    factors: list[dict] = []
    score = 0
    if age_lo >= 60:
        score += 20
        factors.append({"factor": "年龄≥60", "points": 20})
    elif age_lo >= 40:
        score += 10
        factors.append({"factor": "年龄40-59", "points": 10})
    if gender == "男":
        score += 10
        factors.append({"factor": "男性", "points": 10})
    if symptom >= 60:
        score += 25
        factors.append({"factor": "症状评分≥60", "points": 25})
    elif symptom >= 40:
        score += 15
        factors.append({"factor": "症状评分40-59", "points": 15})
    if state == "S2":
        score += 20
        factors.append({"factor": "现症感染（S2）", "points": 20})
    elif state == "S3":
        score += 10
        factors.append({"factor": "既往感染已根除（S3）", "points": 10})
    elif state == "S4":
        score += 5
        factors.append({"factor": "灰区待复检（S4）", "points": 5})

    level = LEVEL_HIGH if score >= HIGH_MIN else (LEVEL_MID if score > LOW_MAX else LEVEL_LOW)
    return {
        "resident_id": row.get("resident_id", ""),
        "score": score,
        "level": level,
        "factors": factors,
        "engine": ENGINE,
        "source": SOURCE,
        "mode": "cohort_rule",
        "confidence": 0.90 if level != LEVEL_LOW else 0.75,
        "basis": "presence",
        "confidence_reason": "规则评分基于在场证据（T0/T1 特征），非临床验证的校准概率；"
                             "正式权重由医院与质控中心每年复核",
        "caliber": "医院标准 V1.1 风险评分框架（0-39 低 / 40-59 中 / ≥60 高）；"
                   "特征时点 T0/T1，不含 T2 结局（防标签泄漏）",
    }


def _symptom_factor(row: dict) -> int:
    """V1.1 症状因子：优先取 T0 问卷症状评分（symptom_score，0-100 分档映射）；
    无评分时回退检测严重度代理（演示口径，docstring 已声明——训练/正式评估
    场景必须用 T0 真评分，回退值不得进入训练集）。"""
    score = row.get("symptom_score", 0)
    try:
        score = int(score)
    except (TypeError, ValueError):
        score = 0
    if score > 0:
        if score >= 60:
            return 80
        if score >= 40:
            return 60
        if score >= 20:
            return 45
        return 20
    # 回退：检测严重度代理（演示口径）
    judge = str(row.get("latest_judge", ""))
    sev = str(row.get("severity_grade", ""))
    if sev == "3":
        return 80
    if sev == "2":
        return 60
    if sev == "1" or judge == "P":
        return 45
    return 20


def cohort_summary(rows: list[dict]) -> dict:
    """队列风险分层汇总：分布 + 高风险名单（按分数降序）。"""
    assessments = [assess_resident(r) for r in rows]
    by_level = {"低": 0, "中": 0, "高": 0}
    for a in assessments:
        by_level[a["level"]] += 1
    high = sorted((a for a in assessments if a["level"] == LEVEL_HIGH),
                  key=lambda x: -x["score"])
    return {
        "engine": ENGINE,
        "source": SOURCE,
        "total": len(assessments),
        "by_level": by_level,
        "high_risk": high[:20],
        "caliber": assessments[0]["caliber"] if assessments else "队列未就绪",
    }


def ads_frames_to_rows(ads) -> list[dict]:
    """ORM 行 → 评估输入 dict（只取 T0/T1 字段）。"""
    out = []
    for r in ads:
        out.append({
            "resident_id": r.id,
            "age_group": r.age_group,
            "gender": r.gender,
            "symptom_score": r.symptom_score,
            "latest_judge": r.latest_judge,
            "severity_grade": r.severity_grade,
            "infection_state": r.infection_state,
        })
    return out
