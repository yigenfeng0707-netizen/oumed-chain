"""CDM 对象与属性定义（Canonical Data Model · 全平台同一套定义的唯一事实源）。

每个 CDM 对象 = 平台内某类业务实体的**统一语义定义**：
- attributes 声明该对象的统一字段（名称/类型/含义/权威来源），
  权威来源指向物理表字段（table.field）或派生口径（derived:/external:）；
- primary_tables 列出该对象的权威源表（派生/外部对象可为空）。

与 NHS Foundry Ontology 的对应：对象 ≈ Ontology 中的 Object Type；
属性 ≈ Property；关系边见 relations.py；动作/传播在 P0-3 实现。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CDMAttribute:
    """CDM 统一属性：全平台对该字段的唯一定义 + 训练契约元数据。

    训练契约五元组（P0 本体驱动训练）：
    - time_point：T0 筛查前（问卷/人口学）/ T1 检测时（检测结果）/ T2 筛查后
      （内镜/治疗/结局）——训练集构建器据此做 point-in-time 防泄漏；
    - role：feature（特征）/ label（标签）/ neither（元数据/键/授权等）；
    - unit / value_domain：量纲与值域，跨院特征对齐的最小语义单位；
    - term：术语绑定（"LOINC:8480-6" / "ICD-10:C16"），空=未绑定。
    """

    name: str
    label: str
    dtype: str  # string / int / float / bool / datetime / json
    description: str = ""
    source: str = ""  # 权威来源："table.field" / "derived:..." / "external:..."
    time_point: str = ""  # T0 / T1 / T2 / 空=不适用
    role: str = "neither"  # feature / label / neither
    unit: str = ""
    value_domain: str = ""
    term: str = ""
    # 版本化元数据（本轮新增，默认空向后兼容）：3.x 起随 SCHEMA_CHANGELOG 管理
    since: str = ""  # 引入版本，如 "3.0"
    deprecated_at: str = ""  # 废弃版本/日期（空=未废弃）
    replaced_by: str = ""  # 替代属性名（空=无）


@dataclass(frozen=True)
class CDMObject:
    """CDM 对象：跨系统、跨医院同一套定义的业务实体。"""

    key: str
    label: str
    description: str
    attributes: tuple[CDMAttribute, ...] = field(default_factory=tuple)
    primary_tables: tuple[str, ...] = ()  # 权威源表（派生/外部对象为空）
    kind: str = "entity"  # entity / derived / external
    since: str = ""  # 引入版本
    deprecated_at: str = ""  # 废弃版本/日期（空=未废弃）
    replaced_by: str = ""  # 替代对象 key（空=无）

    def attribute(self, name: str) -> CDMAttribute | None:
        for a in self.attributes:
            if a.name == name:
                return a
        return None


def _obj(key: str, label: str, description: str, attrs: list[CDMAttribute],
         tables: tuple[str, ...] = (), kind: str = "entity") -> CDMObject:
    return CDMObject(key=key, label=label, description=description,
                     attributes=tuple(attrs), primary_tables=tables, kind=kind)


# ---------------------------------------------------------------------------
# 本体版本（P0-7 训练可复现：任何口径变更必须升版本并记 changelog，
# 训练产物引用训练时的 ontology_version）
# ---------------------------------------------------------------------------

SCHEMA_VERSION = "3.0"
SCHEMA_CHANGELOG = [
    ("1.0", "2026-12-04", "初版 22 对象：平台通用域（患者/就诊/医保/治理/联邦）"),
    ("1.1", "2026-12-08", "HPCV 专病域 +7 对象（队列/检测/内镜/治疗/随访/标注/ADS）"),
    ("2.0", "2026-12-12",
     "训练契约：CDMAttribute 增 time_point/role/unit/value_domain/term 五元组；"
     "HPCV 七对象按物理表全列回填（train-ready）；observation LOINC 绑定提升为本体元数据"),
    ("3.0", "2026-12-18",
     "本体能力升级：对象/属性版本化元数据（since/deprecated_at/replaced_by）；"
     "term 仅 observation.name=\"LOINC:*\"，自由文本诊断留空（不伪造 ICD-10 绑定）；"
     "关系边 35 条（新增 7 删 5，主体关系以真实桥键为准）；TASKS 训练任务注册表上移 schema；"
     "新增 schema_fingerprint/feature_contract_hash 契约指纹与 schema.lock.json 门禁"),
]

# observation 数值观测的 LOINC 绑定（自 synthea.py 提升为本体元数据，
# 跨院特征对齐按 LOINC 而非列名）
OBSERVATION_LOINC = {
    "systolic_bp": "8480-6",
    "bmi": "39156-5",
    "hba1c": "4548-4",
    "creatinine": "2160-0",
    "sodium": "2951-2",
    "hemoglobin": "718-7",
}

# ---------------------------------------------------------------------------
# CDM 对象目录（20 个对象，覆盖平台全部 25 张物理表 + 联邦外部源）
# ---------------------------------------------------------------------------

CDM_OBJECTS: dict[str, CDMObject] = {
    # ---- 患者与机构 ----
    "patient": _obj("patient", "患者", "平台内自然人主索引（MPI 口径）：一名患者全平台同一标识。",
         [CDMAttribute("patient_id", "患者ID", "string", "平台内唯一主索引", "users.id"),
          CDMAttribute("name", "姓名", "string", "展示名（平台侧打码）", "users.name"),
          CDMAttribute("age", "年龄", "int", "", "users.age"),
          CDMAttribute("gender", "性别", "string", "", "users.gender"),
          CDMAttribute("city", "城市", "string", "", "users.city"),
          CDMAttribute("insurance_type", "参保类型", "string", "职工/居民等", "users.insurance_type"),
          CDMAttribute("department", "科室", "string", "医生执业信息（s3 收编）", "users.department"),
          CDMAttribute("title", "职称", "string", "", "users.title"),
          CDMAttribute("license_no", "执业证号", "string", "", "users.license_no"),
          CDMAttribute("employee_status", "执业状态", "string", "", "users.employee_status"),
          CDMAttribute("hospital_id", "所属医院租户", "int", "NULL=平台/患者侧", "users.hospital_id")],
         ("users",)),
    "hospital": _obj("hospital", "医院", "医疗机构租户：接入平台的医院/社区中心。",
         [CDMAttribute("hospital_id", "医院ID", "int", "", "hospitals.id"),
          CDMAttribute("name", "医院名称", "string", "", "hospitals.name"),
          CDMAttribute("code", "租户编码", "string", "唯一编码", "hospitals.code"),
          CDMAttribute("status", "状态", "string", "", "hospitals.status")],
         ("hospitals",)),
    # ---- 就诊与临床 ----
    "encounter": _obj("encounter", "就诊", "一次就医事件（门诊/住院/急诊），临床数据的锚点。",
         [CDMAttribute("encounter_id", "就诊ID", "int", "", "medical_records.id"),
          CDMAttribute("patient_id", "患者ID", "int", "", "medical_records.user_id"),
          CDMAttribute("date", "就诊日期", "datetime", "", "medical_records.date"),
          CDMAttribute("hospital", "就诊机构", "string", "机构名（与 hospital 对象软关联）", "medical_records.hospital"),
          CDMAttribute("department", "科室", "string", "", "medical_records.department"),
          CDMAttribute("diagnosis", "诊断", "string", "本次就诊诊断（加密字段；"
                       "自由文本，待结构化编码——本轮不绑定 ICD-10 标准码）", "medical_records.diagnosis",
                       term=""),
          CDMAttribute("visit_type", "就诊类型", "string", "门诊/住院/急诊", "medical_records.visit_type"),
          CDMAttribute("total_cost", "总费用", "float", "元", "medical_records.total_cost"),
          CDMAttribute("reimbursed_amount", "报销金额", "float", "元", "medical_records.reimbursed_amount")],
         ("medical_records",)),
    "condition": _obj("condition", "诊断/健康问题", "患者被诊断或自述的健康问题（统一视图：就诊诊断 + 档案自述）。",
         [CDMAttribute("description", "描述", "string", "诊断原文或自述转述（自由文本，"
                       "待结构化编码——本轮不绑定 ICD-10 标准码）",
                       "derived:medical_records.diagnosis + body_records.description",
                       term=""),
          CDMAttribute("organ", "部位/器官", "string", "档案管家器官分类（就诊来源为空）", "derived:body_records.organ"),
          CDMAttribute("event_date", "发生时间", "string", "允许不完整日期", "derived:body_records.event_date"),
          CDMAttribute("source_type", "来源", "string", "encounter（就诊）/ chat / upload", "derived:body_records.source_type")],
         (), "derived"),
    "medication": _obj("medication", "用药", "一次用药/购药记录。",
         [CDMAttribute("medication_id", "用药ID", "int", "", "medication_records.id"),
          CDMAttribute("patient_id", "患者ID", "int", "", "medication_records.user_id"),
          CDMAttribute("date", "用药日期", "datetime", "", "medication_records.date"),
          CDMAttribute("medication_name", "药品名", "string", "（加密字段）", "medication_records.medication_name"),
          CDMAttribute("category", "药品大类", "string", "", "medication_records.category"),
          CDMAttribute("quantity", "数量", "int", "", "medication_records.quantity"),
          CDMAttribute("unit_price", "单价", "float", "元", "medication_records.unit_price"),
          CDMAttribute("is_chronic", "慢病用药", "bool", "", "medication_records.is_chronic")],
         ("medication_records",)),
    "observation": _obj("observation", "检验/测量观测", "标准化生理/检验观测（联邦 EHR 特征的统一口径）。",
         [CDMAttribute("observation_id", "观测ID", "string", "外部源行标识", "external:federation_ehr.row_id"),
          CDMAttribute("patient_id", "患者ID", "string", "外部源患者标识", "external:federation_ehr.patient_id"),
          CDMAttribute("name", "观测名", "string", "统一特征名（OBSERVATION_LOINC 注册表"
                       "给出 LOINC 绑定，如 systolic_bp→8480-6；按行值查映射表）",
                       "external:federation_ehr.feature",
                       term="LOINC:*"),
          CDMAttribute("value", "观测值", "float", "统一单位下的数值", "external:federation_ehr.value"),
          CDMAttribute("unit", "单位", "string", "CDM 统一单位", "derived:mapper 归一"),
          CDMAttribute("recorded_at", "记录时间", "datetime", "", "external:federation_ehr.row_date")],
         (), "external"),
    # ---- 检查与评估 ----
    "eeg_session": _obj("eeg_session", "脑电评估", "一次 EEG 采集会话的评估摘要。",
         [CDMAttribute("session_id", "会话ID", "string", "", "eeg_records.session_id"),
          CDMAttribute("patient_id", "患者ID", "int", "", "eeg_records.user_id"),
          CDMAttribute("recorded_at", "记录时间", "datetime", "", "eeg_records.recorded_at"),
          CDMAttribute("duration_seconds", "时长(秒)", "int", "", "eeg_records.duration_seconds"),
          CDMAttribute("mental_state", "脑电状态", "string", "（加密字段）", "eeg_records.mental_state"),
          CDMAttribute("mental_state_label", "精神状态标签", "string", "明文标签列",
                       "eeg_records.mental_state_label"),
          CDMAttribute("avg_band_powers", "分频段平均功率", "json", "δ/θ/α/β 平均功率",
                       "eeg_records.avg_band_powers"),
          CDMAttribute("summary", "评估摘要", "string", "会话摘要文本", "eeg_records.summary"),
          CDMAttribute("metrics", "四维健康指标", "json", "（加密字段）", "eeg_records.metrics"),
          CDMAttribute("alert_count", "预警数", "int", "", "eeg_records.alert_count")],
         ("eeg_records",)),
    "imaging_study": _obj("imaging_study", "影像检查", "一次影像 AI 分析会话（合成参数可复现，不存大体积原文）。",
         [CDMAttribute("study_id", "检查ID", "string", "", "imaging_records.study_id"),
          CDMAttribute("patient_id", "患者ID", "int", "", "imaging_records.user_id"),
          CDMAttribute("study_type", "检查类型", "string", "胸片/CT/MRI", "imaging_records.study_type"),
          CDMAttribute("recorded_at", "检查时间", "datetime", "", "imaging_records.recorded_at"),
          CDMAttribute("findings", "AI 检测发现", "json", "（加密字段）", "imaging_records.findings"),
          CDMAttribute("final_findings", "医师复核标注", "json", "医师在环产物", "imaging_records.final_findings"),
          CDMAttribute("report", "结构化报告", "json", "（加密字段）", "imaging_records.report"),
          CDMAttribute("risk_level", "风险等级", "string", "低/中/高/待复核", "imaging_records.risk_level"),
          CDMAttribute("seed", "生成种子", "string", "合成参数可复现溯源", "imaging_records.seed")],
         ("imaging_records",)),
    "cancer_assessment": _obj("cancer_assessment", "泛癌评估", "Oncoformer 泛癌风险预测存档。",
         [CDMAttribute("assessment_id", "评估ID", "int", "", "cancer_prediction_records.id"),
          CDMAttribute("patient_id", "患者ID", "int", "", "cancer_prediction_records.user_id"),
          CDMAttribute("recorded_at", "评估时间", "datetime", "", "cancer_prediction_records.recorded_at"),
          CDMAttribute("engine", "引擎", "string", "oncoformer / 预计算", "cancer_prediction_records.engine"),
          CDMAttribute("mode", "模式", "string", "ehr_only/fused/img_only", "cancer_prediction_records.mode"),
          CDMAttribute("source", "数据源", "string", "synthetic_visits/compass_cohort", "cancer_prediction_records.source"),
          CDMAttribute("result", "风险报告", "json", "（加密字段）", "cancer_prediction_records.result")],
         ("cancer_prediction_records",)),
    # ---- 档案 ----
    "archive_document": _obj("archive_document", "档案资料", "用户上传的医疗资料文档（解析文本，不存二进制）。",
         [CDMAttribute("document_id", "资料ID", "int", "", "body_documents.id"),
          CDMAttribute("patient_id", "患者ID", "int", "", "body_documents.user_id"),
          CDMAttribute("filename", "文件名", "string", "", "body_documents.filename"),
          CDMAttribute("doc_kind", "资料类型", "string", "CT报告/MRI报告/病历文本", "body_documents.doc_kind"),
          CDMAttribute("extracted_text", "解析文本", "string", "（加密字段）", "body_documents.extracted_text"),
          CDMAttribute("mime_type", "MIME 类型", "string", "", "body_documents.mime_type"),
          CDMAttribute("uploaded_at", "上传时间", "datetime", "", "body_documents.uploaded_at")],
         ("body_documents",)),
    "archive_record": _obj("archive_record", "档案条目", "从对话/资料明确归档的一条部位健康信息（只增不删）。",
         [CDMAttribute("record_id", "条目ID", "int", "", "body_records.id"),
          CDMAttribute("patient_id", "患者ID", "int", "", "body_records.user_id"),
          CDMAttribute("organ", "部位/器官", "string", "", "body_records.organ"),
          CDMAttribute("description", "原文转述", "string", "（加密字段）", "body_records.description"),
          CDMAttribute("raw_excerpt", "原文片段", "string", "逐字引用（加密字段）", "body_records.raw_excerpt"),
          CDMAttribute("event_date", "发生时间", "string", "允许不完整", "body_records.event_date"),
          CDMAttribute("source_type", "来源类型", "string", "chat/upload", "body_records.source_type"),
          CDMAttribute("batch_id", "批次号", "string", "上传批次溯源", "body_records.batch_id"),
          CDMAttribute("source_label", "来源标注", "string", "原始来源标注", "body_records.source_label"),
          CDMAttribute("source_ref", "来源引用", "string", "原始来源引用", "body_records.source_ref"),
          CDMAttribute("document_id", "来源资料", "int", "回指 archive_document", "body_records.document_id")],
         ("body_records",)),
    "archive_attachment": _obj("archive_attachment", "档案附件", "数字人体档案原始附件（图片/PDF/CSV，加密存储）。",
         [CDMAttribute("file_id", "附件ID", "int", "", "body_archive_files.id"),
          CDMAttribute("patient_id", "患者ID", "int", "", "body_archive_files.user_id"),
          CDMAttribute("filename", "文件名", "string", "", "body_archive_files.filename"),
          CDMAttribute("mime_type", "MIME 类型", "string", "", "body_archive_files.mime_type"),
          CDMAttribute("size_bytes", "大小(字节)", "int", "", "body_archive_files.size_bytes"),
          CDMAttribute("category", "附件类别", "string", "", "body_archive_files.category"),
          CDMAttribute("note", "备注", "string", "", "body_archive_files.note"),
          CDMAttribute("uploaded_at", "上传时间", "datetime", "", "body_archive_files.uploaded_at")],
         ("body_archive_files",)),
    # ---- 参保与授权 ----
    "coverage": _obj("coverage", "参保记录", "逐月医保缴费记录。",
         [CDMAttribute("coverage_id", "记录ID", "int", "", "insurance_records.id"),
          CDMAttribute("patient_id", "患者ID", "int", "", "insurance_records.user_id"),
          CDMAttribute("year", "年度", "int", "", "insurance_records.year"),
          CDMAttribute("month", "月份", "int", "", "insurance_records.month"),
          CDMAttribute("base_amount", "缴费基数", "float", "元", "insurance_records.base_amount"),
          CDMAttribute("personal_amount", "个人缴纳", "float", "元", "insurance_records.personal_amount"),
          CDMAttribute("company_amount", "单位缴纳", "float", "元", "insurance_records.company_amount")],
         ("insurance_records",)),
    "authorization": _obj("authorization", "数据授权", "患者对某数据域/智能体的授权记录。",
         [CDMAttribute("authorization_id", "授权ID", "int", "", "data_authorizations.id"),
          CDMAttribute("patient_id", "患者ID", "int", "", "data_authorizations.user_id"),
          CDMAttribute("data_type", "数据域", "string", "", "data_authorizations.data_type"),
          CDMAttribute("authorized_agent", "被授权方", "string", "", "data_authorizations.authorized_agent"),
          CDMAttribute("authorized_at", "授权时间", "datetime", "", "data_authorizations.authorized_at"),
          CDMAttribute("expires_at", "到期时间", "datetime", "", "data_authorizations.expires_at"),
          CDMAttribute("is_active", "生效中", "bool", "", "data_authorizations.is_active")],
         ("data_authorizations",)),
    # ---- 政策 ----
    "policy": _obj("policy", "政策文件", "医保政策知识库文档。",
         [CDMAttribute("policy_id", "政策ID", "int", "", "policy_documents.id"),
          CDMAttribute("title", "标题", "string", "", "policy_documents.title"),
          CDMAttribute("source", "来源", "string", "", "policy_documents.source"),
          CDMAttribute("publish_date", "发布日期", "datetime", "", "policy_documents.publish_date"),
          CDMAttribute("category", "类别", "string", "", "policy_documents.category"),
          CDMAttribute("tags", "关键词标签", "string", "", "policy_documents.tags")],
         ("policy_documents",)),
    # ---- 数据要素流通 ----
    "data_product": _obj("data_product", "数据产品", "数据要素市场目录中的上架商品（数据集/模型API/治理产物/应用）。",
         [CDMAttribute("product_id", "产品ID", "string", "", "data_products.id"),
          CDMAttribute("name", "产品名", "string", "", "data_products.name"),
          CDMAttribute("provider", "提供方", "string", "医院/平台/三院联合", "data_products.provider"),
          CDMAttribute("data_type", "类型", "string", "数据集/模型API/治理产物/算法服务/应用", "data_products.data_type"),
          CDMAttribute("sample_count", "样本量", "int", "", "data_products.sample_count"),
          CDMAttribute("description", "产品描述", "string", "", "data_products.description"),
          CDMAttribute("price_unit", "计价单位", "string", "次/份/年", "data_products.price_unit"),
          CDMAttribute("price", "定价", "int", "元", "data_products.price"),
          CDMAttribute("privacy_tech", "隐私技术", "string", "", "data_products.privacy_tech"),
          CDMAttribute("status", "状态", "string", "在售/已下架", "data_products.status")],
         ("data_products",)),
    "transaction": _obj("transaction", "要素交易", "一笔数据产品交易（含分成与存证）。",
         [CDMAttribute("transaction_id", "交易ID", "string", "", "data_transactions.id"),
          CDMAttribute("product_id", "产品ID", "string", "", "data_transactions.product_id"),
          CDMAttribute("buyer", "买方", "string", "", "data_transactions.buyer"),
          CDMAttribute("amount", "金额", "int", "元", "data_transactions.amount"),
          CDMAttribute("status", "状态", "string", "待授权/已成交/已驳回", "data_transactions.status"),
          CDMAttribute("purpose", "用途限定", "string", "", "data_transactions.purpose"),
          CDMAttribute("product_name", "产品名称", "string", "交易时点快照", "data_transactions.product_name"),
          CDMAttribute("revenue_provider", "提供方分成", "int", "分", "data_transactions.revenue_provider"),
          CDMAttribute("revenue_platform", "平台分成", "int", "分", "data_transactions.revenue_platform"),
          CDMAttribute("revenue_contributor", "贡献方分成", "int", "分", "data_transactions.revenue_contributor"),
          CDMAttribute("event_hash", "存证哈希", "string", "", "data_transactions.event_hash")],
         ("data_transactions",)),
    "payment_order": _obj("payment_order", "支付订单", "支付宝订单（市场购买/Agent 按次付费）。",
         [CDMAttribute("order_no", "订单号", "string", "", "payment_orders.order_no"),
          CDMAttribute("kind", "类型", "string", "marketplace/agent_service", "payment_orders.kind"),
          CDMAttribute("ref_id", "关联对象", "string", "产品/交易/服务键", "payment_orders.ref_id"),
          CDMAttribute("amount_cents", "金额(分)", "int", "", "payment_orders.amount_cents"),
          CDMAttribute("status", "状态", "string", "pending/paid/closed", "payment_orders.status"),
          CDMAttribute("gateway", "网关", "string", "sandbox/live", "payment_orders.gateway"),
          CDMAttribute("subject", "订单标题", "string", "", "payment_orders.subject"),
          CDMAttribute("trade_no", "支付宝交易号", "string", "", "payment_orders.trade_no"),
          CDMAttribute("paid_at", "支付时间", "datetime", "", "payment_orders.paid_at"),
          CDMAttribute("user_id", "下单用户", "int", "", "payment_orders.user_id")],
         ("payment_orders",)),
    # ---- 联邦协作 ----
    "federation_job": _obj("federation_job", "联邦任务", "一次联邦学习任务（进程内仿真与分布式双形态统一口径）。",
         [CDMAttribute("job_id", "任务ID", "string", "", "federation_jobs.id / distributed_federation_jobs.id"),
          CDMAttribute("task", "任务类型", "string", "如 hf_readmission", "federation_jobs.task"),
          CDMAttribute("rounds", "轮次", "int", "", "federation_jobs.rounds"),
          CDMAttribute("local_epochs", "本地轮次", "int", "", "federation_jobs.local_epochs"),
          CDMAttribute("dp_sigma", "DP 噪声σ", "float", "0=关闭", "federation_jobs.dp_sigma"),
          CDMAttribute("clip_norm", "DP 裁剪阈值", "float", "", "federation_jobs.clip_norm"),
          CDMAttribute("status", "状态", "string", "running/collecting/paused/done/failed", "federation_jobs.status"),
          CDMAttribute("duration_ms", "耗时(毫秒)", "int", "", "federation_jobs.duration_ms"),
          CDMAttribute("ontology_version", "本体版本", "string", "任务创建时的 SCHEMA_VERSION（WP5 契约持久化）",
                       "federation_jobs.ontology_version"),
          CDMAttribute("feature_contract_hash", "特征契约哈希", "string", "本体 TASKS 注册任务的 sha256 契约",
                       "federation_jobs.feature_contract_hash"),
          CDMAttribute("hospital_id", "发起租户", "int", "分布式任务归属医院", "distributed_federation_jobs.hospital_id"),
          CDMAttribute("dist_task", "分布式任务类型", "string", "", "distributed_federation_jobs.task"),
          CDMAttribute("dist_rounds", "分布式轮次", "int", "", "distributed_federation_jobs.rounds"),
          CDMAttribute("dist_local_epochs", "分布式本地轮次", "int", "", "distributed_federation_jobs.local_epochs"),
          CDMAttribute("dist_dp_sigma", "分布式 DP 噪声σ", "float", "", "distributed_federation_jobs.dp_sigma"),
          CDMAttribute("dist_clip_norm", "分布式 DP 裁剪阈值", "float", "", "distributed_federation_jobs.clip_norm"),
          CDMAttribute("dist_status", "分布式状态", "string", "collecting/paused/done/failed",
                       "distributed_federation_jobs.status"),
          CDMAttribute("dist_current_round", "分布式当前轮次", "int", "", "distributed_federation_jobs.current_round"),
          CDMAttribute("dist_duration_ms", "分布式耗时(毫秒)", "int", "", "distributed_federation_jobs.duration_ms"),
          CDMAttribute("dist_ontology_version", "分布式本体版本", "string", "",
                       "distributed_federation_jobs.ontology_version"),
          CDMAttribute("dist_feature_contract_hash", "分布式特征契约哈希", "string", "",
                       "distributed_federation_jobs.feature_contract_hash"),
          CDMAttribute("event_hash", "存证哈希", "string", "", "federation_jobs.event_hash")],
         ("federation_jobs", "distributed_federation_jobs")),
    "federated_node": _obj("federated_node", "联邦节点", "医院侧节点 Agent 注册项（平台只存凭证哈希）。",
         [CDMAttribute("node_id", "节点ID", "string", "", "federated_nodes.id"),
          CDMAttribute("name", "节点名称", "string", "", "federated_nodes.name"),
          CDMAttribute("hospital_id", "所属医院", "int", "", "federated_nodes.hospital_id"),
          CDMAttribute("status", "状态", "string", "active/disabled", "federated_nodes.status"),
          CDMAttribute("last_seen_at", "最后活跃", "datetime", "", "federated_nodes.last_seen_at")],
         ("federated_nodes",)),
    # ---- 本体治理 ----
    "propagation_event": _obj("propagation_event", "变更传播事件",
         "一次业务变更沿 CDM 关系边的传播记录（含存证哈希）。",
         [CDMAttribute("event_id", "事件ID", "string", "", "propagation_events.id"),
          CDMAttribute("event_type", "事件类型", "string", "encounter.cancelled 等",
                       "propagation_events.event_type"),
          CDMAttribute("source_object", "源对象", "string", "object:ref 引用",
                       "propagation_events.source_object"),
          CDMAttribute("affected", "受影响对象", "json", "对象引用+动作清单",
                       "propagation_events.affected"),
          CDMAttribute("payload", "事件载荷", "json", "事件业务参数 JSON", "propagation_events.payload"),
          CDMAttribute("affected_count", "受影响计数", "int", "受影响对象数", "propagation_events.affected_count"),
          CDMAttribute("status", "状态", "string", "executed/failed", "propagation_events.status"),
          CDMAttribute("event_hash", "存证哈希", "string", "", "propagation_events.event_hash")],
         ("propagation_events",)),
    # ---- 应用生态 ----
    "exchange_app": _obj("exchange_app", "质保应用",
         "经 Solution Exchange 质保门（四规则 QA）签发质保证书的应用。",
         [CDMAttribute("app_id", "应用ID", "string", "", "exchange_applications.id"),
          CDMAttribute("app_name", "应用名", "string", "", "exchange_applications.app_name"),
          CDMAttribute("provider", "提供方", "string", "", "exchange_applications.provider"),
          CDMAttribute("version", "版本", "string", "", "exchange_applications.version"),
          CDMAttribute("self_built", "一线自建", "bool", "", "exchange_applications.self_built"),
          CDMAttribute("manifest", "应用清单", "json", "能力/数据域/评估证据", "exchange_applications.manifest"),
          CDMAttribute("qa_results", "质量门结果", "json", "四规则结论", "exchange_applications.qa_results"),
          CDMAttribute("certificate_hash", "质保证书哈希", "string", "", "exchange_applications.certificate_hash"),
          CDMAttribute("status", "状态", "string", "pending/certified/rejected/delisted",
                       "exchange_applications.status"),
          CDMAttribute("product_id", "关联产品", "string", "回指 data_product（软关联）",
                       "exchange_applications.product_id"),
          CDMAttribute("reviewed_at", "审核时间", "datetime", "", "exchange_applications.reviewed_at"),
          CDMAttribute("reviewer_note", "审核备注", "string", "", "exchange_applications.reviewer_note")],
         ("exchange_applications",)),
    # ---- 治理资产 ----
    "governed_record": _obj("governed_record", "治理产物",
         "病历治理流水线（PHI 脱敏+结构化）产出的正式数据资产（原文不落库）。",
         [CDMAttribute("record_id", "产物ID", "string", "", "governed_records.id"),
          CDMAttribute("source_note_hash", "原文指纹", "string", "sha256，不存原文",
                       "governed_records.source_note_hash"),
          CDMAttribute("structured", "结构化结果", "json", "脱敏+结构化 JSON",
                       "governed_records.structured"),
          CDMAttribute("entity_count", "PHI 实体数", "int", "", "governed_records.entity_count"),
          CDMAttribute("engine", "治理引擎", "string", "llm/rule", "governed_records.engine"),
          CDMAttribute("status", "状态", "string", "ready/referenced/withdrawn",
                       "governed_records.status"),
          CDMAttribute("user_id", "归属患者", "int", "经患者归一化软关联（patient_governed_record）",
                       "governed_records.user_id"),
          CDMAttribute("event_hash", "存证哈希", "string", "", "governed_records.event_hash")],
         ("governed_records",)),
    # ---- HPCV-GV1.0 专病队列（幽门螺杆菌高质量数据集 · 一主五源） ----
    # 训练契约：time_point T0 筛查前 / T1 检测时 / T2 筛查后（内镜/治疗/结局）；
    # role feature / label / neither。T2 特征对「预测类任务」由训练集构建器
    # build_training_dataset 强制排除（防标签泄漏），对「辅助判读类任务」可用。
    "cohort_resident": _obj("cohort_resident", "队列居民",
         "专病队列居民主索引（HPCV 代理键）：五源数据经 R1-R4 合并后一人一行。",
         [CDMAttribute("resident_id", "队列居民ID", "string", "HPCV 代理键（不落证件号/姓名）",
                       "hpcv_residents.id"),
          CDMAttribute("age", "年龄", "int", "", "hpcv_residents.age",
                       time_point="T0", role="feature", unit="岁"),
          CDMAttribute("gender", "性别", "string", "", "hpcv_residents.gender",
                       time_point="T0", role="feature", value_domain="男/女"),
          CDMAttribute("community_code", "社区代码", "string", "", "hpcv_residents.community_code",
                       time_point="T0", role="feature"),
          CDMAttribute("age_group", "年龄段", "string", "五岁年龄段（泛化）", "hpcv_residents.age_group",
                       time_point="T0", role="feature"),
          CDMAttribute("merge_status", "合并状态", "string", "独立/待核（宁缺毋滥）",
                       "hpcv_residents.merge_status"),
          CDMAttribute("dataset_version", "数据集版本", "string", "GV1.0",
                       "hpcv_residents.dataset_version")],
         ("hpcv_residents",)),
    "screening_visit": _obj("screening_visit", "筛查检测",
         "一次幽门螺杆菌筛查检测（UBT C13/C14），写法归一后的 DWD 事实。",
         [CDMAttribute("visit_id", "检测ID", "string", "", "hpcv_screening_visits.id"),
          CDMAttribute("resident_id", "队列居民ID", "string", "", "hpcv_screening_visits.resident_id"),
          CDMAttribute("batch_id", "批次号", "string", "发现/验证队列切分键",
                       "hpcv_screening_visits.batch_id"),
          CDMAttribute("org_code", "机构代码", "string", "社区站点", "hpcv_screening_visits.org_code",
                       time_point="T0", role="feature"),
          CDMAttribute("org_type", "机构类型", "string", "社区/医院", "hpcv_screening_visits.org_type"),
          CDMAttribute("register_channel", "登记渠道", "string", "现场/接诊弹窗/公卫回流",
                       "hpcv_screening_visits.register_channel", time_point="T0", role="feature"),
          CDMAttribute("symptom_score", "症状评分", "int", "V1.1 问卷症状评分（T0 真症状特征，"
                       "非检测严重度代理）", "hpcv_screening_visits.symptom_score",
                       time_point="T0", role="feature", unit="分", value_domain="0-100"),
          CDMAttribute("alarm_flag", "报警症状", "bool", "V1.1 独立判定项",
                       "hpcv_screening_visits.alarm_flag", time_point="T0", role="feature",
                       value_domain="True/False"),
          CDMAttribute("test_method", "检测方法", "string", "C13/C14（自建:TEST-METHOD 值域）",
                       "hpcv_screening_visits.test_method",
                       time_point="T1", role="feature", value_domain="C13/C14",
                       term="自建:TEST-METHOD"),
          CDMAttribute("test_judge", "判定", "string", "P/N/G/X（写法归一后）；感染状态标签"
                       "由此派生——对感染任务构成特征-标签循环，禁用", "hpcv_screening_visits.test_judge",
                       time_point="T1", role="feature", value_domain="P/N/G/X"),
          CDMAttribute("dob_value", "DOB 值", "float", "C13 ‰，灰区 [3.8,4.2)",
                       "hpcv_screening_visits.dob_value", time_point="T1", role="feature",
                       unit="‰"),
          CDMAttribute("dpm_value", "DPM 值", "float", "C14，灰区 [90,110)",
                       "hpcv_screening_visits.dpm_value", time_point="T1", role="feature",
                       unit="DPM"),
          CDMAttribute("box_code", "设备箱号", "string", "", "hpcv_screening_visits.box_code"),
          CDMAttribute("retest_flag", "复检标志", "bool", "", "hpcv_screening_visits.retest_flag",
                       time_point="T1", role="feature"),
          CDMAttribute("retest_result", "复检结果", "string", "P/N（复检回传后重判）",
                       "hpcv_screening_visits.retest_result", time_point="T1", role="feature",
                       value_domain="P/N"),
          CDMAttribute("auth_informed", "知情授权", "bool", "四项授权之一",
                       "hpcv_screening_visits.auth_informed"),
          CDMAttribute("auth_personal", "个人信息授权", "bool", "", "hpcv_screening_visits.auth_personal"),
          CDMAttribute("auth_datause", "数据使用授权", "bool", "", "hpcv_screening_visits.auth_datause"),
          CDMAttribute("auth_followup", "随访授权", "bool", "", "hpcv_screening_visits.auth_followup"),
          CDMAttribute("auth_complete", "授权齐备", "bool", "四项授权",
                       "hpcv_screening_visits.auth_complete"),
          CDMAttribute("valid_person", "有效人份", "bool", "五条件判定",
                       "hpcv_screening_visits.valid_person")],
         ("hpcv_screening_visits",)),
    "endoscopy_exam": _obj("endoscopy_exam", "内镜精查",
         "一次内镜精查（E1-E5 由 R-E1~E5 规则从文本报告重判；文本 4 级加密不出域）。"
         "T2 时点：预测类任务禁用，文本→分级辅助判读任务可用。",
         [CDMAttribute("endoscopy_id", "内镜ID", "string", "", "hpcv_endoscopies.id"),
          CDMAttribute("resident_id", "队列居民ID", "string", "", "hpcv_endoscopies.resident_id"),
          CDMAttribute("referral_no", "转诊单号", "string", "关联 screening_visit 的桥键",
                       "hpcv_endoscopies.referral_no"),
          CDMAttribute("hospital_code", "医院代码", "string", "", "hpcv_endoscopies.hospital_code"),
          CDMAttribute("visit_time", "内镜日期", "string", "YYYY-MM-DD", "hpcv_endoscopies.visit_time",
                       time_point="T2", role="feature"),
          CDMAttribute("atrophy_type", "萎缩分型", "string", "木村-竹本 C1/C2/C3/O1/O2/O3"
                       "（胃癌风险核心分期；自建:ATROPHY-TYPE 值域）", "hpcv_endoscopies.atrophy_type",
                       time_point="T2", role="feature", value_domain="C1/C2/C3/O1/O2/O3",
                       term="自建:ATROPHY-TYPE"),
          CDMAttribute("diagnosis_text", "内镜诊断文本", "string", "4 级加密，LLM 辅助判读输入",
                       "hpcv_endoscopies.diagnosis_text", time_point="T2", role="feature"),
          CDMAttribute("endo_class", "内镜分级", "string", "E1-E5（空=转 A 类人工；自建:ENDO-GRADE 值域）",
                       "hpcv_endoscopies.endo_class", time_point="T2", role="label",
                       value_domain="E1/E2/E3/E4/E5", term="自建:ENDO-GRADE"),
          CDMAttribute("biopsy_flag", "活检标志", "bool", "", "hpcv_endoscopies.biopsy_flag",
                       time_point="T2", role="feature"),
          CDMAttribute("pathology_text", "病理文本", "string", "4 级加密，LLM 辅助判读输入",
                       "hpcv_endoscopies.pathology_text", time_point="T2", role="feature"),
          CDMAttribute("cancer_flag", "癌变标志", "bool", "C16.9 或病理 CA",
                       "hpcv_endoscopies.cancer_flag", time_point="T2", role="label",
                       value_domain="True/False")],
         ("hpcv_endoscopies",)),
    "eradication_treatment": _obj("eradication_treatment", "根除治疗",
         "一次根除治疗（S3「已根除」判定的证据表）。",
         [CDMAttribute("treat_id", "治疗ID", "string", "", "hpcv_treatments.id"),
          CDMAttribute("resident_id", "队列居民ID", "string", "", "hpcv_treatments.resident_id"),
          CDMAttribute("regimen", "方案", "string", "根除治疗方案类别（自建 REGIMEN-TYPE 值域，不绑定 ATC）",
                       "hpcv_treatments.regimen", time_point="T2", role="feature",
                       term="自建:REGIMEN-TYPE"),
          CDMAttribute("start_date", "开始日期", "string", "YYYY-MM-DD", "hpcv_treatments.start_date",
                       time_point="T2", role="feature"),
          CDMAttribute("end_date", "结束日期", "string", "YYYY-MM-DD", "hpcv_treatments.end_date",
                       time_point="T2", role="feature"),
          CDMAttribute("retest_date", "复查日期", "string", "YYYY-MM-DD", "hpcv_treatments.retest_date",
                       time_point="T2", role="feature"),
          CDMAttribute("retest_result", "复查结果", "string", "阴性/阳性",
                       "hpcv_treatments.retest_result", time_point="T2", role="feature",
                       value_domain="阴性/阳性"),
          CDMAttribute("eradicated", "已根除", "bool", "复查转阴", "hpcv_treatments.eradicated",
                       time_point="T2", role="label", value_domain="True/False")],
         ("hpcv_treatments",)),
    "referral_followup": _obj("referral_followup", "推流随访",
         "一次阳性推流随访（推流率/到诊率/应答率的统计基础）。",
         [CDMAttribute("follow_up_id", "随访ID", "string", "", "hpcv_follow_ups.id"),
          CDMAttribute("resident_id", "队列居民ID", "string", "", "hpcv_follow_ups.resident_id"),
          CDMAttribute("referral_no", "转诊单号", "string", "", "hpcv_follow_ups.referral_no"),
          CDMAttribute("push_channel", "推送渠道", "string", "短信/电话/小程序/人工",
                       "hpcv_follow_ups.push_channel", time_point="T2", role="feature"),
          CDMAttribute("respond_flag", "应答标志", "bool", "", "hpcv_follow_ups.respond_flag",
                       time_point="T2", role="label", value_domain="True/False"),
          CDMAttribute("visit_status", "到诊状态", "string", "V1 到诊/V2 待随访/V3 失访（自建:VISIT-STATUS 值域）",
                       "hpcv_follow_ups.visit_status", time_point="T2", role="label",
                       value_domain="V1/V2/V3", term="自建:VISIT-STATUS"),
          CDMAttribute("follow_round", "随访轮次", "int", "", "hpcv_follow_ups.follow_round",
                       time_point="T2", role="feature")],
         ("hpcv_follow_ups",)),
    "cohort_label": _obj("cohort_label", "队列标注",
         "一条队列标注（感染状态 S1-S5 / 内镜分级 E1-E5 / 胃癌结局），双标一裁的载体。"
         "status 状态机（prelabel/annotated/arbitrating/certified）是训练消费方的"
         "可用性门：仅 certified 可入训练集。",
         [CDMAttribute("label_id", "标注ID", "string", "", "hpcv_labels.id"),
          CDMAttribute("resident_id", "队列居民ID", "string", "", "hpcv_labels.resident_id"),
          CDMAttribute("label_type", "标注类型", "string", "感染状态/内镜分级/胃癌结局"
                       "（组合值域未单独登记术语，term 留空豁免）",
                       "hpcv_labels.label_type"),
          CDMAttribute("label_value", "标注值", "string", "S1-S5/E1-E5（4 级加密）；"
                       "time_point 随 label_type：感染状态 T1、内镜/结局 T2；"
                       "值域随 label_type 组合，不做单一 term 绑定",
                       "hpcv_labels.label_value", role="label"),
          CDMAttribute("pre_label", "预标值", "string", "规则预标（4 级加密）",
                       "hpcv_labels.pre_label", role="label"),
          CDMAttribute("annotator_1", "标注员1", "string", "RULE=规则预标",
                       "hpcv_labels.annotator_1"),
          CDMAttribute("annotator_2", "标注员2", "string", "空=未双标", "hpcv_labels.annotator_2"),
          CDMAttribute("disagree", "分歧标志", "bool", "", "hpcv_labels.disagree"),
          CDMAttribute("arbiter", "仲裁人", "string", "", "hpcv_labels.arbiter"),
          CDMAttribute("arbitrate_result", "仲裁结论", "string", "终态标注值（4 级加密）",
                       "hpcv_labels.arbitrate_result", role="label"),
          CDMAttribute("label_version", "标注版本", "string", "LB1.x", "hpcv_labels.label_version"),
          CDMAttribute("label_class", "标注分层", "string", "A/B/C", "hpcv_labels.label_class"),
          CDMAttribute("status", "可用性状态", "string", "prelabel/annotated/arbitrating/certified"
                       "——训练集构建器仅接受 certified", "hpcv_labels.status"),
          CDMAttribute("created_at", "创建时间", "datetime", "", "hpcv_labels.created_at")],
         ("hpcv_labels",)),
    "hpcv_cohort": _obj("hpcv_cohort", "HPCV 队列",
         "幽门螺杆菌专病队列一人一档导出视图（去标识 + k≥10 匿名后的可流通形态）。"
         "宽表 T0/T1/T2 混排——训练集构建器按 time_point 白名单取列，禁止整表直接训练。",
         [CDMAttribute("resident_id", "队列居民ID", "string", "HPCV 代理键", "ads_hpcv_gv10.id"),
          CDMAttribute("age_group", "年龄段", "string", "五岁年龄段（泛化）",
                       "ads_hpcv_gv10.age_group", time_point="T0", role="feature"),
          CDMAttribute("gender", "性别", "string", "", "ads_hpcv_gv10.gender",
                       time_point="T0", role="feature", value_domain="男/女"),
          CDMAttribute("district_code", "区县代码", "string", "", "ads_hpcv_gv10.district_code",
                       time_point="T0", role="feature"),
          CDMAttribute("community_code", "社区代码", "string", "", "ads_hpcv_gv10.community_code",
                       time_point="T0", role="feature"),
          CDMAttribute("cohort_batch", "队列批次", "string", "发现/验证队列切分键",
                       "ads_hpcv_gv10.cohort_batch"),
          CDMAttribute("test_count", "检测次数", "int", "", "ads_hpcv_gv10.test_count",
                       time_point="T1", role="feature"),
          CDMAttribute("symptom_score", "症状评分", "int", "T0 问卷症状评分（V1.1 因子输入）",
                       "ads_hpcv_gv10.symptom_score", time_point="T0", role="feature",
                       unit="分", value_domain="0-100"),
          CDMAttribute("first_test_month", "初筛月份", "string", "YYYY-MM（时间外验证段用）",
                       "ads_hpcv_gv10.first_test_month"),
          CDMAttribute("latest_method", "末次方法", "string", "C13/C14（自建:TEST-METHOD 值域）",
                       "ads_hpcv_gv10.latest_method", time_point="T1", role="feature",
                       term="自建:TEST-METHOD"),
          CDMAttribute("latest_dob_value", "末次 DOB", "string", "C13 ‰（导出层字符串）",
                       "ads_hpcv_gv10.latest_dob_value", time_point="T1", role="feature", unit="‰"),
          CDMAttribute("latest_dpm_value", "末次 DPM", "string", "C14 DPM（导出层字符串）",
                       "ads_hpcv_gv10.latest_dpm_value", time_point="T1", role="feature", unit="DPM"),
          CDMAttribute("latest_judge", "末次判定", "string", "P/N/G/X；感染状态标签源，"
                       "感染任务禁用", "ads_hpcv_gv10.latest_judge",
                       time_point="T1", role="feature", value_domain="P/N/G/X"),
          CDMAttribute("severity_grade", "严重程度", "string", "0/1/2/3 四级（半开区间）",
                       "ads_hpcv_gv10.severity_grade", time_point="T1", role="feature",
                       value_domain="0/1/2/3"),
          CDMAttribute("push_level", "推流级别", "string", "1-4 四级推流",
                       "ads_hpcv_gv10.push_level", time_point="T1", role="feature",
                       value_domain="1/2/3/4"),
          CDMAttribute("retest_count", "复检次数", "int", "", "ads_hpcv_gv10.retest_count",
                       time_point="T1", role="feature"),
          CDMAttribute("infection_state", "感染状态", "string", "S1-S5/A类人工（自建:INFECT-STATE 值域）",
                       "ads_hpcv_gv10.infection_state", time_point="T1", role="label",
                       term="自建:INFECT-STATE"),
          CDMAttribute("state_basis", "判定依据", "string", "B1-B6", "ads_hpcv_gv10.state_basis"),
          CDMAttribute("treatment_history", "治疗史", "string", "是/否",
                       "ads_hpcv_gv10.treatment_history", time_point="T2", role="feature"),
          CDMAttribute("endoscopy_flag", "内镜标志", "string", "是/否",
                       "ads_hpcv_gv10.endoscopy_flag", time_point="T2", role="feature"),
          CDMAttribute("endoscopy_class", "内镜分级", "string", "E1-E5（自建:ENDO-GRADE 值域）",
                       "ads_hpcv_gv10.endoscopy_class", time_point="T2", role="label",
                       value_domain="E1/E2/E3/E4/E5", term="自建:ENDO-GRADE"),
          CDMAttribute("pathology_flag", "病理标志", "string", "是/否",
                       "ads_hpcv_gv10.pathology_flag", time_point="T2", role="feature"),
          CDMAttribute("cancer_flag", "癌变标志", "string", "是/否（T2 结局，预测任务禁用）",
                       "ads_hpcv_gv10.cancer_flag", time_point="T2", role="label"),
          CDMAttribute("push_flag", "推流标志", "string", "是/否", "ads_hpcv_gv10.push_flag",
                       time_point="T1", role="feature"),
          CDMAttribute("respond_flag", "应答标志", "string", "", "ads_hpcv_gv10.respond_flag",
                       time_point="T2", role="label"),
          CDMAttribute("visit_status", "到诊状态", "string", "V1/V2/V3（自建:VISIT-STATUS 值域）",
                       "ads_hpcv_gv10.visit_status", time_point="T2", role="label",
                       value_domain="V1/V2/V3", term="自建:VISIT-STATUS"),
          CDMAttribute("auth_complete", "授权齐备", "string", "是/否",
                       "ads_hpcv_gv10.auth_complete"),
          CDMAttribute("valid_person", "有效人份", "string", "是/否", "ads_hpcv_gv10.valid_person"),
          CDMAttribute("dataset_version", "数据集版本", "string", "GV1.0",
                       "ads_hpcv_gv10.dataset_version")],
         ("ads_hpcv_gv10",)),
    # ---- P3 本体落库：术语域（公开医学术语，非个人数据） ----
    "terminology": _obj("terminology", "术语",
         "跨编码系统的医学术语概念及同义词/关系/映射（双时态版本化）。"
         "Ask-数链同义词展开与跨院特征对齐（LOINC 锚）的数据源。",
         [CDMAttribute("concept_id", "概念ID", "int", "", "concepts.id"),
          CDMAttribute("system", "编码系统", "string", "ICD-10/LOINC/SNOMED/自建",
                       "concepts.system"),
          CDMAttribute("code", "术语编码", "string", "", "concepts.code"),
          CDMAttribute("display", "规范名", "string", "", "concepts.display"),
          CDMAttribute("definition", "概念定义", "string", "", "concepts.definition"),
          CDMAttribute("synonym", "同义词", "string", "", "concept_synonyms.synonym"),
          CDMAttribute("relationship_id", "关系类型", "string", "is-a/part-of 等",
                       "concept_relationships.relationship_id"),
          CDMAttribute("map_type", "映射类型", "string", "等价/宽到窄/窄到宽",
                       "concept_maps.map_type"),
          CDMAttribute("effective_time", "生效时刻", "datetime", "双时态",
                       "concepts.effective_time"),
          CDMAttribute("obsolete_time", "废弃时刻", "datetime", "双时态",
                       "concepts.obsolete_time")],
         ("concepts", "concept_synonyms", "concept_relationships", "concept_maps")),
}


# ---------------------------------------------------------------------------
# 列级覆盖白名单（WP5 T5.8 契约门禁）
#
# CDM 主表物理列必须被某属性 source 映射；以下列显式豁免（每项附理由）。
# "*" 为全表通用豁免；表级条目仅对该表生效。新增表/新列未映射且未豁免 →
# tests/test_ontology_contracts.py 列级门禁红，CI 硬校验。
# ---------------------------------------------------------------------------
SYSTEM_COLUMNS: dict[str, dict[str, str]] = {
    "*": {
        "id": "代理主键（技术列）",
        "created_at": "行创建时间（系统审计列）",
    },
    "users": {
        "email": "账号登录标识（PII，不入 CDM 训练契约）",
        "password_hash": "口令哈希（安全列）",
        "role": "平台角色（权限列，非临床数据）",
    },
    "eeg_records": {
        "policy_link_count": "治理软链计数器（运行时派生，非源数据）",
    },
    "imaging_records": {
        "policy_link_count": "治理软链计数器（运行时派生，非源数据）",
    },
    "body_archive_files": {
        "content": "附件二进制原文（PHI，加密存储，不入 CDM 契约）",
        "storage_uri": "对象存储指针（技术列）",
        "stored_name": "存储文件名（技术列）",
    },
    "policy_documents": {
        "content": "政策全文大文本（演示知识库，非训练特征）",
    },
    "data_transactions": {
        "prev_hash": "存证链前驱哈希（技术列）",
        "seq": "存证链单调序号（技术列）",
    },
    "payment_orders": {
        "qr_code": "支付二维码链接（敏感/大文本，不入 CDM 契约）",
        "pay_proof": "支付凭证（敏感/大文本，不入 CDM 契约）",
    },
    "federation_jobs": {
        "result": "训练结果 JSON（聚合指标序列化，技术列）",
        "prev_hash": "存证链前驱哈希（技术列）",
        "seq": "存证链单调序号（技术列）",
    },
    "distributed_federation_jobs": {
        "expected_nodes": "指派节点 JSON 列表（技术列）",
        "result": "训练结果 JSON（聚合指标序列化，技术列）",
        "global_coef": "全局模型系数序列化（技术列）",
        "scaler_state": "预处理器状态序列化（技术列）",
        "prev_hash": "存证链前驱哈希（技术列）",
        "event_hash": "存证哈希（技术列）",
        "seq": "存证链单调序号（技术列）",
    },
    "federated_nodes": {
        "token_hash": "节点凭证 sha256 哈希（安全列）",
    },
    "propagation_events": {
        "prev_hash": "存证链前驱哈希（技术列）",
        "seq": "存证链单调序号（技术列）",
    },
    "exchange_applications": {
        "prev_hash": "存证链前驱哈希（技术列）",
        "event_hash": "存证哈希（技术列）",
        "seq": "存证链单调序号（技术列）",
    },
    "governed_records": {
        "prev_hash": "存证链前驱哈希（技术列）",
        "seq": "存证链单调序号（技术列）",
    },
    # 术语四表为种子加载的结构/双时态列，非训练契约
    "concepts": {
        "effective_time": "双时态生效时刻（术语库结构列，种子加载）",
        "obsolete_time": "双时态废弃时刻（术语库结构列，种子加载）",
    },
    "concept_synonyms": {
        "concept_id": "外键→concepts（术语库结构列）",
        "lang": "同义词语言（术语库结构列）",
        "type": "同义词类型（术语库结构列）",
    },
    "concept_relationships": {
        "source_id": "外键→concepts（术语库结构列）",
        "target_id": "外键→concepts（术语库结构列）",
        "effective_time": "双时态生效时刻（术语库结构列）",
        "obsolete_time": "双时态废弃时刻（术语库结构列）",
    },
    "concept_maps": {
        "source_concept_id": "外键→concepts（术语库结构列）",
        "target_concept_id": "外键→concepts（术语库结构列）",
        "effective_time": "双时态生效时刻（术语库结构列）",
        "obsolete_time": "双时态废弃时刻（术语库结构列）",
    },
}



def get_object(key: str) -> CDMObject | None:
    return CDM_OBJECTS.get(key)


def object_keys() -> list[str]:
    return list(CDM_OBJECTS)


# ---------------------------------------------------------------------------
# 训练任务注册表（WP1 T1.10：由 services/hpcv/training.py 上移，避免循环导入）
# ---------------------------------------------------------------------------

TASKS: dict[str, dict] = {
    "gastric_risk_t0t1": {
        "title": "胃癌风险分层（T0/T1 特征，防泄漏）",
        "feature_time_points": ("T0", "T1"),
        "label_types": ("感染状态",),
        # 特征-标签循环：感染状态标签由 test_judge/dob/dpm 派生（B7）
        "exclude_features": ("latest_judge", "latest_dob_value", "latest_dpm_value",
                             "test_judge"),
    },
    "gastric_outcome_t0t1": {
        "title": "胃癌结局预测（T0/T1；结局标签当前 n=0，已登记待回填）",
        "feature_time_points": ("T0", "T1"),
        "label_types": ("胃癌结局",),
        "exclude_features": ("latest_judge", "latest_dob_value", "latest_dpm_value"),
    },
    "endo_assist_t2": {
        "title": "内镜文本→E1-E5 辅助判读（T2 输入可用，仅限判读类任务）",
        "feature_time_points": ("T0", "T1", "T2"),
        "label_types": ("内镜分级",),
        "exclude_features": (),  # 标签列由 role=label 自动排除
    },
}


# ---------------------------------------------------------------------------
# 规范化 JSON 与本体指纹（Spec §3.2）
# ---------------------------------------------------------------------------

def canonical_json(value: object) -> str:
    """规范化 JSON：ensure_ascii=False、sort_keys=True、紧凑分隔符。"""
    import json

    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def schema_fingerprint() -> str:
    """本体定义指纹：CDM_OBJECTS 全字段 + CDM_RELATIONS 全字段 + TASKS 定义。

    - 不包含 SCHEMA_CHANGELOG 文本与 SCHEMA_VERSION 本身（仅改版本号不改变指纹）；
    - 对象/关系按 key 排序，语义不变时重排定义不影响指纹；
    - 返回 ``"sha256:<hex>"``。
    """
    import hashlib
    from dataclasses import asdict

    from app.services.ontology.relations import CDM_RELATIONS

    objects = [asdict(CDM_OBJECTS[k]) for k in sorted(CDM_OBJECTS)]
    relations = [asdict(r) for r in sorted(CDM_RELATIONS, key=lambda r: r.key)]
    payload = {"objects": objects, "relations": relations, "tasks": TASKS}
    digest = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"
