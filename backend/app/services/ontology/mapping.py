"""物理表/外部源 → CDM 映射注册表（本体层的 CI 硬校验事实源）。

验收口径（tests/test_ontology.py 强制）：
- SQLAlchemy 元数据中的**每一张表**必须在此登记（新增表未登记 → 测试红）；
- 登记条目必须真实存在（防改名后悬空）；
- 非基础设施表必须映射到已定义的 CDM 对象。

kind 语义：
- primary        该表是目标对象的权威源（可多表共属一个对象，如 federation_job）；
- supporting     该表向目标对象贡献属性/派生（如 distributed_job_updates → federation_job）；
- infrastructure 系统/审计/计量表，不参与临床语义（object_key=None）。

EXTERNAL_SOURCES：不在库内但进入 CDM 语义的外部数据源（联邦 EHR）。
P0-2 真异构源映射将把三家医院的异构 schema 经 mapper 归一为 observation/encounter 等对象。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.services.ontology.schema import CDM_OBJECTS


@dataclass(frozen=True)
class TableMapping:
    table: str
    object_key: str | None  # None = infrastructure
    kind: str  # primary / supporting / infrastructure
    note: str = ""


TABLE_MAPPINGS: dict[str, TableMapping] = {
    # ---- 患者与机构 ----
    "users": TableMapping("users", "patient", "primary", "患者主索引"),
    "hospitals": TableMapping("hospitals", "hospital", "primary", "医院租户"),
    # ---- 就诊与临床 ----
    "medical_records": TableMapping("medical_records", "encounter", "primary",
                                    "就诊事实表；diagnosis 字段同时派生 condition 对象"),
    "medication_records": TableMapping("medication_records", "medication", "primary", "用药事实表"),
    # ---- 检查与评估 ----
    "eeg_records": TableMapping("eeg_records", "eeg_session", "primary", "脑电评估摘要"),
    "imaging_records": TableMapping("imaging_records", "imaging_study", "primary", "影像检查摘要"),
    "cancer_prediction_records": TableMapping("cancer_prediction_records", "cancer_assessment",
                                              "primary", "泛癌评估存档"),
    # ---- 档案 ----
    "body_documents": TableMapping("body_documents", "archive_document", "primary", "上传资料"),
    "body_records": TableMapping("body_records", "archive_record", "primary",
                                 "档案条目；同时派生 condition 对象"),
    "body_archive_files": TableMapping("body_archive_files", "archive_attachment", "primary", "原始附件"),
    # ---- 参保与授权 ----
    "insurance_records": TableMapping("insurance_records", "coverage", "primary", "逐月缴费"),
    "data_authorizations": TableMapping("data_authorizations", "authorization", "primary", "授权记录"),
    # ---- 政策 ----
    "policy_documents": TableMapping("policy_documents", "policy", "primary", "政策知识库"),
    # ---- 数据要素流通 ----
    "data_products": TableMapping("data_products", "data_product", "primary", "产品目录"),
    "data_transactions": TableMapping("data_transactions", "transaction", "primary", "交易事实表"),
    "payment_orders": TableMapping("payment_orders", "payment_order", "primary", "支付订单"),
    # ---- 联邦协作 ----
    "federation_jobs": TableMapping("federation_jobs", "federation_job", "primary",
                                    "进程内仿真任务（federation_job 双源之一）"),
    "distributed_federation_jobs": TableMapping("distributed_federation_jobs", "federation_job",
                                                "primary", "分布式任务（federation_job 双源之二）"),
    "distributed_job_updates": TableMapping("distributed_job_updates", "federation_job",
                                            "supporting", "节点参数上行，归属其任务"),
    "federated_nodes": TableMapping("federated_nodes", "federated_node", "primary", "节点注册表"),
    "concepts": TableMapping("concepts", "terminology", "primary",
                             "术语概念（跨编码系统，双时态）"),
    "concept_synonyms": TableMapping("concept_synonyms", "terminology", "supporting",
                                     "术语同义词"),
    "concept_relationships": TableMapping("concept_relationships", "terminology", "supporting",
                                          "术语关系边"),
    "concept_maps": TableMapping("concept_maps", "terminology", "supporting",
                                 "跨编码映射"),
    "propagation_events": TableMapping("propagation_events", "propagation_event", "primary",
                                       "本体变更传播事件（含存证链）"),
    "exchange_applications": TableMapping("exchange_applications", "exchange_app", "primary",
                                          "Solution Exchange 质保应用申请"),
    "exchange_adoptions": TableMapping("exchange_adoptions", "exchange_app", "supporting",
                                       "应用跨院采用/调用/评分记录"),
    "governed_records": TableMapping("governed_records", "governed_record", "primary",
                                     "病历治理产物正式资产（脱敏+结构化，含存证链）"),
    "governance_conflicts": TableMapping("governance_conflicts", None, "infrastructure",
                                         "治理冲突台账（重复/矛盾检测+监管仲裁，含存证链）"),
    "triage_items": TableMapping("triage_items", None, "infrastructure",
                                 "置信度分流台账（智能体结论人工复核队列，含复核存证链）"),
    "governance_rules": TableMapping("governance_rules", None, "infrastructure",
                                     "可演化治理规则表（版本行存证链）"),
    "training_dataset_manifests": TableMapping(
        "training_dataset_manifests", None, "infrastructure",
        "训练数据集构建清单（聚合快照+特征契约哈希，无行级数据）"),
    # ---- HPCV-GV1.0 专病数据集（一主五源、三层六门、双标一裁） ----
    "hpcv_residents": TableMapping("hpcv_residents", "cohort_resident", "primary",
                                   "队列居民主索引（R1-R4 合并后一人一行）"),
    "hpcv_consents": TableMapping("hpcv_consents", "cohort_resident", "supporting",
                                  "四项授权台账（知情同意/个人信息/数据使用/随访）"),
    "hpcv_merge_log": TableMapping("hpcv_merge_log", "cohort_resident", "supporting",
                                   "主索引合并日志（R1-R4 留痕可回滚）"),
    "hpcv_screening_visits": TableMapping("hpcv_screening_visits", "screening_visit", "primary",
                                          "筛查检测记录（五源 mapper 归一后 DWD 事实表）"),
    "hpcv_endoscopies": TableMapping("hpcv_endoscopies", "endoscopy_exam", "primary",
                                     "内镜精查（文本报告规则重判 E1-E5）"),
    "hpcv_treatments": TableMapping("hpcv_treatments", "eradication_treatment", "primary",
                                    "根除治疗（S3 判定证据）"),
    "hpcv_follow_ups": TableMapping("hpcv_follow_ups", "referral_followup", "primary",
                                    "推流随访（推流率/到诊率统计基础）"),
    "hpcv_labels": TableMapping("hpcv_labels", "cohort_label", "primary",
                                "队列标注（双标一裁载体）"),
    "ads_hpcv_gv10": TableMapping("ads_hpcv_gv10", "hpcv_cohort", "primary",
                                  "一人一档导出视图（k≥10 匿名后可流通形态）"),
    "hpcv_gate_runs": TableMapping("hpcv_gate_runs", "hpcv_cohort", "supporting",
                                   "G0-G5 门禁运行证书（数据集质保证书）"),
    # ---- 基础设施（不参与临床语义） ----
    "chat_conversations": TableMapping("chat_conversations", None, "infrastructure", "对话会话"),
    "chat_messages": TableMapping("chat_messages", None, "infrastructure", "对话消息"),
    "chain_anchors": TableMapping("chain_anchors", None, "infrastructure", "存证链外部锚定"),
    "access_denial_logs": TableMapping("access_denial_logs", None, "infrastructure", "越权审计"),
    "tenant_usage_daily": TableMapping("tenant_usage_daily", None, "infrastructure", "租户计量日报"),
}

# 外部数据源（不在 SQLAlchemy 元数据中，但进入 CDM 语义）
EXTERNAL_SOURCES: dict[str, str] = {
    "federation_ehr": "三家医院异构 EHR 源（P0-2 经 mapper 归一为 encounter/observation）",
}


def registry() -> dict[str, TableMapping]:
    """映射注册表（只读视图）。"""
    return dict(TABLE_MAPPINGS)


def mapping_for(table: str) -> TableMapping | None:
    return TABLE_MAPPINGS.get(table)


def object_for_table(table: str) -> str | None:
    m = TABLE_MAPPINGS.get(table)
    return m.object_key if m else None


def missing_table_mappings(existing_tables: set[str]) -> list[str]:
    """返回未登记映射的表名列表（CI 硬校验入口，测试与运维脚本共用）。"""
    return sorted(t for t in existing_tables if t not in TABLE_MAPPINGS)


def ghost_mappings(existing_tables: set[str]) -> list[str]:
    """返回登记了但模型中已不存在的表名列表（防改名悬空）。"""
    return sorted(t for t in TABLE_MAPPINGS if t not in existing_tables)


def mapping_errors(existing_tables: set[str]) -> dict[str, list[str]]:
    """全量校验：缺失/悬空/目标对象未定义/kind 非法。"""
    errors: dict[str, list[str]] = {
        "missing": missing_table_mappings(existing_tables),
        "ghost": ghost_mappings(existing_tables),
        "bad_object": [],
        "bad_kind": [],
    }
    valid_kinds = {"primary", "supporting", "infrastructure"}
    for table, m in TABLE_MAPPINGS.items():
        if table not in existing_tables:
            continue
        if m.kind not in valid_kinds:
            errors["bad_kind"].append(f"{table}:{m.kind}")
        if m.object_key is not None and m.object_key not in CDM_OBJECTS:
            errors["bad_object"].append(f"{table}:{m.object_key}")
        if m.kind == "infrastructure" and m.object_key is not None:
            errors["bad_kind"].append(f"{table}:infrastructure 不得指向对象")
        if m.kind in ("primary", "supporting") and m.object_key is None:
            errors["bad_object"].append(f"{table}:{m.kind} 必须指向对象")
    return {k: v for k, v in errors.items() if v}
