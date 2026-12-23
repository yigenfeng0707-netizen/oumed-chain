"""CDM 关系边定义（对象图谱的骨架，也是 P0-3 变更传播的传播路径）。

每条关系 = 源对象 → 目标对象的一条有向边 + 基数 + 语义标签。
NHS 对应物：Ontology 中 Object Type 之间的 Relation Link
（如"手术室场次取消 → 等待名单/床位/排班联动"的传播即沿这些边走）。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CDMRelation:
    key: str
    source: str  # CDM object key
    target: str  # CDM object key（动态边允许 "*"）
    label: str  # 语义标签（中文）
    cardinality: str  # 1:1 / 1:N / N:1 / N:M
    description: str = ""
    soft: bool = False  # 软关联（无外键，按名称/计数等业务口径关联）
    # WP2 扩展（Spec §3.3）：解析方式声明、动态边标记、是否参与变更传播
    resolver_type: str = "fk"  # fk / soft / dynamic
    dynamic: bool = False  # True 时 target 可为 "*"（按实例字段动态解析）
    propagation: bool = True  # False 表示仅查询边、不参与传播


CDM_RELATIONS: list[CDMRelation] = [
    # 患者中心（1:N 主干）
    CDMRelation("patient_encounter", "patient", "encounter", "就诊", "1:N"),
    CDMRelation("patient_medication", "patient", "medication", "用药", "1:N"),
    CDMRelation("patient_coverage", "patient", "coverage", "参保", "1:N",
                "归属查询边：患者图谱展示参保记录，无传播规则", propagation=False),
    CDMRelation("patient_authorization", "patient", "authorization", "授权", "1:N"),
    CDMRelation("patient_eeg", "patient", "eeg_session", "脑电评估", "1:N"),
    CDMRelation("patient_imaging", "patient", "imaging_study", "影像检查", "1:N"),
    CDMRelation("patient_cancer", "patient", "cancer_assessment", "泛癌评估", "1:N",
                "归属查询边：患者图谱展示泛癌评估，无传播规则", propagation=False),
    CDMRelation("patient_archive_document", "patient", "archive_document", "上传资料", "1:N",
                "归属查询边：患者图谱展示上传资料，无传播规则", propagation=False),
    CDMRelation("patient_archive_record", "patient", "archive_record", "档案条目", "1:N",
                "归属查询边：患者图谱展示档案条目，无传播规则", propagation=False),
    CDMRelation("patient_archive_attachment", "patient", "archive_attachment", "档案附件", "1:N",
                "归属查询边：患者图谱展示附件，无传播规则", propagation=False),
    # 就诊/档案 → 诊断（派生对象）
    CDMRelation("encounter_condition", "encounter", "condition", "给出诊断", "1:N",
                "诊断由就诊记录 diagnosis 字段派生"),
    CDMRelation("archive_record_condition", "archive_record", "condition", "自述归入", "N:1",
                "档案自述与就诊诊断统一为 condition 视图（派生归一查询边，无传播规则）",
                propagation=False),
    # 档案内部
    CDMRelation("document_record", "archive_document", "archive_record", "派生条目", "1:N",
                "资料解析出的归档条目回指来源文档（派生查询边，无传播规则）",
                propagation=False),
    # 就诊 → 观测（联邦 EHR 外部源）
    CDMRelation("encounter_observation", "encounter", "observation", "包含观测", "1:N",
                "联邦 EHR 中就诊行携带检验/体征观测（外部源查询边，无传播规则）",
                soft=True, propagation=False),
    # 机构中心
    CDMRelation("hospital_encounter", "hospital", "encounter", "承接就诊", "1:N",
                "按机构名称软关联（medical_records.hospital 文本）；图谱查询边，无传播规则",
                soft=True, propagation=False),
    CDMRelation("hospital_node", "hospital", "federated_node", "部署节点", "1:N"),
    CDMRelation("hospital_job", "hospital", "federation_job", "发起任务", "1:N",
                "分布式联邦任务的发起租户（图谱查询边，无传播规则）", propagation=False),
    CDMRelation("node_job", "federated_node", "federation_job", "参与任务", "N:M",
                "经 distributed_job_updates 上行参数参与（图谱查询边，无传播规则）",
                propagation=False),
    # 数据要素流通
    CDMRelation("product_transaction", "data_product", "transaction", "成交", "1:N"),
    CDMRelation("transaction_payment", "transaction", "payment_order", "支付", "1:1",
                "市场单支付成功后自动创建已成交交易"),
    # 政策联动（计数留痕）
    CDMRelation("eeg_policy", "eeg_session", "policy", "联动政策", "N:M",
                "policy_link_count 留痕；政策只读联动查询边，不建临床传播",
                soft=True, propagation=False),
    CDMRelation("imaging_policy", "imaging_study", "policy", "联动政策", "N:M",
                "policy_link_count 留痕；政策只读联动查询边，不建临床传播",
                soft=True, propagation=False),
    # HPCV-GV1.0 专病队列（一主五源：队列居民为骨架）
    CDMRelation("cohort_resident_screening_visit", "cohort_resident", "screening_visit",
                "筛查检测", "1:N", "一居民多次检测全量保留"),
    CDMRelation("cohort_resident_endoscopy", "cohort_resident", "endoscopy_exam",
                "内镜精查", "1:N", "阳性转诊精查（图谱查询边，传播经 endoscopy_label）",
                propagation=False),
    CDMRelation("cohort_resident_treatment", "cohort_resident", "eradication_treatment",
                "根除治疗", "1:N", "S3 判定证据"),
    CDMRelation("cohort_resident_followup", "cohort_resident", "referral_followup",
                "推流随访", "1:N", "阳性推送与到诊跟踪（图谱查询边，传播经 followup_endoscopy）",
                propagation=False),
    CDMRelation("cohort_resident_label", "cohort_resident", "cohort_label",
                "队列标注", "1:N", "双标一裁标注"),
    CDMRelation("cohort_resident_cohort", "cohort_resident", "hpcv_cohort",
                "导出一人一档", "1:1", "ADS 导出视图（k≥10 匿名）"),
    # ------------------------------------------------------------------
    # WP2 新增 7 条（28 → 35，Spec §3.3 / 决策记录 §四.1）
    # 说明：原 screening_endoscopy / screening_followup / treatment_retest_screening
    # 因筛查表无 referral_no/日期桥键、condition_term / medication_term 因自由文本
    # 与未核定编码已删除，不得再加入。
    # ------------------------------------------------------------------
    CDMRelation("followup_endoscopy", "referral_followup", "endoscopy_exam",
                "随访转诊内镜", "1:N",
                "referral_no 非空且两端匹配（本地库 245/245 内镜命中随访）",
                soft=True, resolver_type="soft"),
    CDMRelation("endoscopy_label", "endoscopy_exam", "cohort_label",
                "内镜分级标注", "1:N",
                "同 resident_id 且 cohort_label.label_type=内镜分级",
                soft=True, resolver_type="soft"),
    CDMRelation("cohort_label_ads", "cohort_label", "hpcv_cohort",
                "标注对齐导出档案", "N:1",
                "cohort_label.resident_id == hpcv_cohort.id（逻辑外键）",
                resolver_type="fk"),
    CDMRelation("patient_governed_record", "patient", "governed_record",
                "治理档案记录", "1:N",
                "governed_records.user_id 归一化匹配（无物理外键）；图谱查询边，无传播规则",
                soft=True, resolver_type="soft", propagation=False),
    CDMRelation("product_exchange_app", "data_product", "exchange_app",
                "上架应用", "1:N",
                "exchange_applications.product_id（无物理外键，按 soft 声明）；图谱查询边",
                soft=True, resolver_type="soft", propagation=False),
    CDMRelation("observation_term", "observation", "terminology",
                "观测绑定术语", "N:M",
                "observation.name 行值命中 OBSERVATION_LOINC 6 项映射；仅查询边",
                soft=True, resolver_type="soft", propagation=False),
    CDMRelation("propagation_event_source", "propagation_event", "*",
                "传播源对象", "N:1",
                "propagation_event.source_object 动态解析到任意 CDM 对象；元查询边",
                soft=True, resolver_type="dynamic", dynamic=True, propagation=False),
]


# 连通性/邻接支持豁免表（默认空：本轮 31 个对象均有边且全部已实现邻接解析）
ISOLATED_EXEMPT: dict[str, str] = {}
NEIGHBOR_UNSUPPORTED: dict[str, str] = {}


def relations_from(object_key: str) -> list[CDMRelation]:
    """某对象的所有出边。"""
    return [r for r in CDM_RELATIONS if r.source == object_key]


def relations_to(object_key: str) -> list[CDMRelation]:
    """某对象的所有入边。"""
    return [r for r in CDM_RELATIONS if r.target == object_key]


def relation_keys() -> list[str]:
    return [r.key for r in CDM_RELATIONS]
