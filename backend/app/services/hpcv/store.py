"""加工结果落库（ORM）与从库读回。

落库即「DWD/ADS 入库」：ODS 留在文件层（data/hpcv/raw，只读不可变），
DWD 事实表与 ADS 导出视图写平台库；门禁在落库后从库读回校验（验证的是
实际存储的产物，而非内存中间态）。重跑管线清空数据表、保留门禁证书历史
（hpcv_gate_runs）。
"""

from __future__ import annotations

import asyncio
import logging

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

from app.models import (
    HpcvCohortRecord,
    HpcvConsent,
    HpcvEndoscopy,
    HpcvFollowUp,
    HpcvLabel,
    HpcvMergeLog,
    HpcvResident,
    HpcvScreeningVisit,
    HpcvTreatment,
)

METHOD_STORE = {"M1": "C13", "M2": "C14"}   # 归一口径 → 库内可读口径
RETEST_STORE = {"N": "阴性", "P": "阳性"}

_DATA_MODELS = (HpcvResident, HpcvScreeningVisit, HpcvEndoscopy, HpcvTreatment,
                HpcvFollowUp, HpcvLabel, HpcvConsent, HpcvMergeLog, HpcvCohortRecord)


async def persist_pipeline(db: AsyncSession, proc: dict) -> dict:
    """清空数据表并写入加工结果（门禁证书表保留）。返回各表行数。"""
    for model in _DATA_MODELS:
        await db.execute(delete(model))

    now_rows = 0
    for _, r in proc["dim"].iterrows():
        db.add(HpcvResident(
            id=r["resident_id"], age=int(r["age"]), gender=r["gender"],
            community_code=r["community_code"], age_group=r["age_group"],
            merge_status=r["merge_status"], dataset_version="GV1.0"))
        now_rows += 1

    v_rows = 0
    for _, r in proc["visits"].iterrows():
        db.add(HpcvScreeningVisit(
            id=r["visit_id"], resident_id=r["resident_id"], batch_id=r["batch_id"],
            org_code=r["org_code"], org_type=r["org_type"],
            register_channel=r["register_channel"],
            symptom_score=str(int(r["symptom_score"])) if pd.notna(r["symptom_score"]) else "0",
            alarm_flag=bool(r["alarm_flag"]),
            test_method=METHOD_STORE.get(r["test_method"], r["test_method"]),
            dob_value=str(float(r["dob_value"])) if pd.notna(r["dob_value"]) else None,
            dpm_value=str(float(r["dpm_value"])) if pd.notna(r["dpm_value"]) else None,
            test_judge=r["test_judge"], box_code=r["box_code"],
            retest_flag=bool(r["retest_flag"]),
            retest_result=r["retest_result"] if pd.notna(r["retest_result"]) else None,
            auth_informed=bool(r["auth_informed"]), auth_personal=bool(r["auth_personal"]),
            auth_datause=bool(r["auth_datause"]), auth_followup=bool(r["auth_followup"]),
            auth_complete=bool(r["auth_complete"]), valid_person=bool(r["valid_person"])))
        v_rows += 1

    e_rows = 0
    for _, r in proc["endoscopy"].iterrows():
        db.add(HpcvEndoscopy(
            id=r["endoscopy_id"], resident_id=r["resident_id"], referral_no=r["referral_no"],
            hospital_code=r["hospital_code"], visit_time=r["visit_time"],
            atrophy_type=r["atrophy_type"], diagnosis_text=r["diagnosis_text"],
            endo_class=r["endo_class"], biopsy_flag=bool(r["biopsy_flag"]),
            pathology_text=r["pathology_text"], cancer_flag=bool(r["cancer_flag"])))
        e_rows += 1

    t_rows = 0
    for _, r in proc["treatment"].iterrows():
        db.add(HpcvTreatment(
            id=r["treat_id"], resident_id=r["resident_id"], regimen=r["regimen"],
            start_date=r["start_date"], end_date=r["end_date"], retest_date=r["retest_date"],
            retest_result=RETEST_STORE.get(r["retest_result"], r["retest_result"]),
            eradicated=bool(r["eradicated"])))
        t_rows += 1

    f_rows = 0
    for _, r in proc["followup"].iterrows():
        db.add(HpcvFollowUp(
            id=r["follow_id"], resident_id=r["resident_id"], referral_no=r["referral_no"],
            push_channel=r["push_channel"], respond_flag=bool(r["respond_flag"]),
            visit_status=r["visit_status"], follow_round=int(r["follow_round"])))
        f_rows += 1

    l_rows = 0
    for _, r in proc["labels"].iterrows():
        db.add(HpcvLabel(
            id=r["label_id"], resident_id=r["resident_id"], label_type=r["label_type"],
            label_value=r["label_value"], pre_label=r["pre_label"],
            annotator_1=r["annotator_1"], annotator_2=r["annotator_2"],
            disagree=bool(r["disagree"]), arbiter=r["arbiter"],
            arbitrate_result=r["arbitrate_result"], label_version=r["label_version"],
            label_class=r["label_class"], status=r.get("status", "prelabel")))
        l_rows += 1

    # 四项授权台账：取每名居民最近一次检测的授权标志（一人四行）
    c_rows = 0
    latest_auth = (proc["visits"].sort_values("visit_id")
                   .drop_duplicates("resident_id", keep="last").set_index("resident_id"))
    consent_types = [("informed", "auth_informed"), ("personal", "auth_personal"),
                     ("datause", "auth_datause"), ("followup", "auth_followup")]
    for rid, row in latest_auth.iterrows():
        for ctype, col in consent_types:
            db.add(HpcvConsent(
                resident_id=rid, consent_type=ctype, granted=bool(row[col]),
                dataset_version="GV1.0"))
            c_rows += 1

    m_rows = 0
    for _, r in proc["merge_log"].iterrows():
        db.add(HpcvMergeLog(
            rule=r["rule"], confidence=float(r["confidence"]), from_key=str(r["from_key"]),
            to_resident=str(r["to_resident"]), action=r["action"]))
        m_rows += 1

    a_rows = 0
    for _, r in proc["ads"].iterrows():
        d = r.to_dict()
        d["id"] = d.pop("resident_id")
        for k in ("test_count", "retest_count"):
            d[k] = int(d[k])
        for k in ("latest_dob_value", "latest_dpm_value"):
            d[k] = str(float(d[k])) if pd.notna(d[k]) and d[k] != "" else ""
        db.add(HpcvCohortRecord(**d))
        a_rows += 1

    await db.commit()
    return {"residents": now_rows, "visits": v_rows, "endoscopies": e_rows,
            "treatments": t_rows, "followups": f_rows, "labels": l_rows,
            "consents": c_rows, "merge_log": m_rows, "ads": a_rows}


async def load_processed(db: AsyncSession) -> dict:
    """从库读回加工结果（门禁校验实际存储产物）。字段口径与 run_pipeline 输出对齐。"""
    from app.models import HpcvGateRun  # noqa: F401

    residents = (await db.execute(select(HpcvResident))).scalars().all()
    visits = (await db.execute(select(HpcvScreeningVisit))).scalars().all()
    endos = (await db.execute(select(HpcvEndoscopy))).scalars().all()
    treats = (await db.execute(select(HpcvTreatment))).scalars().all()
    follows = (await db.execute(select(HpcvFollowUp))).scalars().all()
    labels = (await db.execute(select(HpcvLabel))).scalars().all()
    merges = (await db.execute(select(HpcvMergeLog))).scalars().all()
    ads_rows = (await db.execute(select(HpcvCohortRecord))).scalars().all()

    dim = pd.DataFrame([{
        "resident_id": r.id, "age": r.age, "gender": r.gender,
        "community_code": r.community_code, "age_group": r.age_group,
        "merge_status": r.merge_status,
    } for r in residents])
    v = pd.DataFrame([{
        "visit_id": r.id, "resident_id": r.resident_id, "batch_id": r.batch_id,
        "test_method": r.test_method, "test_judge": r.test_judge,
        "dob_value": float(r.dob_value) if r.dob_value else None,
        "dpm_value": float(r.dpm_value) if r.dpm_value else None,
        "retest_flag": bool(r.retest_flag),
        "retest_result": r.retest_result,
        "auth_complete": bool(r.auth_complete), "valid_person": bool(r.valid_person),
        "valid_cond_returned": r.test_judge in ("P", "N", "G"),
    } for r in visits])
    endo = pd.DataFrame([{
        "endoscopy_id": r.id, "resident_id": r.resident_id, "endo_class": r.endo_class,
        "cancer_flag": bool(r.cancer_flag), "pathology_text": r.pathology_text,
    } for r in endos])
    treat = pd.DataFrame([{
        "treat_id": r.id, "resident_id": r.resident_id, "eradicated": bool(r.eradicated),
    } for r in treats])
    follow = pd.DataFrame([{
        "follow_id": r.id, "resident_id": r.resident_id, "respond_flag": bool(r.respond_flag),
        "visit_status": r.visit_status,
    } for r in follows])
    lab = pd.DataFrame([{
        "label_id": r.id, "resident_id": r.resident_id, "label_type": r.label_type,
        "label_value": r.label_value, "annotator_1": r.annotator_1,
        "annotator_2": r.annotator_2, "disagree": bool(r.disagree),
        "arbitrate_result": r.arbitrate_result, "label_class": r.label_class,
        "status": r.status,
    } for r in labels])
    ads = pd.DataFrame([{
        "resident_id": r.id, "age_group": r.age_group, "gender": r.gender,
        "community_code": r.community_code, "infection_state": r.infection_state,
        "endoscopy_class": r.endoscopy_class, "valid_person": r.valid_person,
        "dataset_version": r.dataset_version,
    } for r in ads_rows])
    merge = pd.DataFrame([{
        "rule": r.rule, "confidence": r.confidence, "from_key": r.from_key,
        "to_resident": r.to_resident, "action": r.action,
    } for r in merges])

    auto_merged = int(len(merge[merge["action"] == "自动合并"])) if len(merge) else 0
    return {
        "dim": dim, "visits": v, "endoscopy": endo, "treatment": treat,
        "followup": follow, "labels": lab, "ads": ads, "merge_log": merge,
        "persons_count": len(dim) + auto_merged,
        "ods_count": len(v),
        "pending_count": int((dim["merge_status"] == "待核").sum()) if len(dim) else 0,
    }


async def run_and_verify(db: AsyncSession, batch_id: str = "GV1.0-DEMO") -> dict:
    """完整编排：五源 CSV → 管线加工 → 落库 → 从库读回 → G0-G5 门禁 → 证书入库。

    门禁校验的是「库里实际存的产物」而非内存中间态；返回编排摘要
    （行数 / 门禁结果 / 月度指标 / 证书）。供种子脚本与 POST /hpcv/pipeline/run 共用。
    """
    from app.services import triage
    from app.services.hpcv import dataset_qa, mappers, pipeline, sources
    from app.services.ontology import propagation

    raw = sources.load_sources()
    norm = mappers.map_all(raw)
    proc = pipeline.run_pipeline(norm)
    counts = await persist_pipeline(db, proc)

    # 主索引合并事件逐条入传播链（R1-R4 留痕的存证形态）
    merge_events = 0
    for _, m in proc["merge_log"].iterrows():
        event = await propagation.execute_event(
            db, "cohort.merged", m["to_resident"],
            {"rule": m["rule"], "confidence": m["confidence"],
             "from_key": m["from_key"], "action": m["action"]})
        merge_events += 1 if event else 0

    # 从库读回实际存储产物 + 设备源对账帧
    stored = await load_processed(db)
    stored["sources_present"] = 5
    stored["device"] = proc["device"]
    thresholds = await dataset_qa.active_thresholds(db)
    results, metrics = dataset_qa.run_gates(stored, thresholds)
    run = await dataset_qa.persist_gate_run(db, batch_id, results, metrics)

    # 双标一裁分流：A 类/分歧/S4 标注 → triage 复核队列（幂等，C 类预标直通不入队）
    label_rows = stored["labels"].to_dict("records")
    drafts = triage.drafts_from_hpcv(label_rows)
    triage_statuses = await triage.record(db, drafts)

    return {
        "counts": counts,
        "gate_run": dataset_qa.run_to_dict(run),
        "metrics": metrics,
        "persons_count": proc["persons_count"],
        "pending_count": len(proc["pending"]),
        "s_distribution": proc["ads"]["infection_state"].value_counts().to_dict(),
        "e_distribution": proc["endoscopy"]["endo_class"].value_counts().to_dict(),
        "merge_events": merge_events,
        "triage": {"drafts": len(drafts),
                   "pending": sum(1 for st in triage_statuses.values() if st == "pending"),
                   "auto": sum(1 for st in triage_statuses.values() if st == "auto")},
    }


# ---------------------------------------------------------------------------
# 懒播种：首个读请求发现空库时自动跑一次全链路（部署环境开箱即用）
# ---------------------------------------------------------------------------

_seed_lock = asyncio.Lock()
_seeded = False


async def ensure_seeded(db: AsyncSession) -> None:
    """空库时自动执行全链路种子；进程级锁防并发双跑（管线幂等）。"""
    global _seeded
    if _seeded:
        return
    async with _seed_lock:
        if _seeded:
            return
        from sqlalchemy import func

        n = (await db.execute(select(func.count()).select_from(HpcvResident))).scalar()
        if n == 0:
            logger.info("HPCV 队列空库，自动执行全链路种子（五源 CSV → 门禁 → 证书）")
            await run_and_verify(db)
        _seeded = True
