import json
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, relationship

from app.crypto import (
    DeterministicString,
    EncryptedBinary,
    EncryptedBoolean,
    EncryptedString,
    EncryptedText,
)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), nullable=False)
    age = Column(Integer, nullable=False)
    gender = Column(String(10), nullable=False)
    city = Column(String(50), nullable=False)
    insurance_type = Column(String(50), nullable=False)
    employee_status = Column(String(30), nullable=False)
    # 邮箱注册登录（Demo 演示用户无邮箱，字段可空）
    # 等保三级·存储加密：确定性 AES-GCM（同明文同密文，等值查询/唯一索引保序；
    # 未配置 YIBAO_DATA_KEY 时自动退化为明文兼容模式）
    email = Column(DeterministicString, unique=True, index=True, nullable=True)
    # PBKDF2-SHA256 哈希，格式：pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>
    password_hash = Column(String(255), nullable=True)
    # RBAC 角色（P0-1.1 多角色）：member=患者用户（默认）/ hospital_admin=医院管理员 /
    # doctor=医生 / regulator=数据局监管 / operator=平台运营；超管走 X-Admin-Token 不入库
    role = Column(String(30), nullable=False, default="member", server_default="member")
    # 分角色注册：医生执业信息（member/管理者为空）
    department = Column(String(50), nullable=True)
    title = Column(String(50), nullable=True)
    license_no = Column(String(50), nullable=True)
    # P2.3 多租户：医院级租户归属（可空=平台/患者侧用户，无租户隔离）
    hospital_id = Column(Integer, index=True, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    insurance_records = relationship("InsuranceRecord", back_populates="user")
    medical_records = relationship("MedicalRecord", back_populates="user")
    medication_records = relationship("MedicationRecord", back_populates="user")
    authorizations = relationship("DataAuthorization", back_populates="user")
    eeg_records = relationship("EEGRecord", back_populates="user")
    imaging_records = relationship("ImagingRecord", back_populates="user")
    cancer_records = relationship("CancerPredictionRecord", back_populates="user")
    body_documents = relationship("BodyDocument", back_populates="user")
    body_records = relationship("BodyRecord", back_populates="user")
    body_archive_files = relationship("BodyArchiveFile", back_populates="user")
    chat_conversations = relationship("ChatConversation", back_populates="user")


class Hospital(Base):
    """医院租户（P2.3 多租户隔离的顶层归属实体）。

    医院级租户：用户（hospital_admin/doctor 等）与联邦节点通过 hospital_id
    挂到租户下；管理面列表/详情按租户 scope 过滤，写操作校验资源归属。
    code 为对外租户编码（唯一），如 "wz-fy"。
    """

    __tablename__ = "hospitals"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    code = Column(String(40), nullable=False, unique=True, index=True)
    status = Column(String(20), nullable=False, default="active")  # active/disabled
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class ChatConversation(Base):
    __tablename__ = "chat_conversations"

    id = Column(String(36), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # 等保三级·存储加密：对话标题由用户输入派生，可能含健康自述（4 级）
    title = Column(EncryptedString, nullable=False, default="新对话")
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    updated_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)

    user = relationship("User", back_populates="chat_conversations")
    messages = relationship(
        "ChatMessage",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ChatMessage.id",
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(String(36), ForeignKey("chat_conversations.id"), nullable=False, index=True)
    role = Column(String(20), nullable=False)
    # 等保三级·存储加密：健康自述 + LLM 出域内容（4 级，PIA 4.3 出域面管控）
    content = Column(EncryptedText, nullable=False)
    agent_type = Column(String(50), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)

    conversation = relationship("ChatConversation", back_populates="messages")


class InsuranceRecord(Base):
    __tablename__ = "insurance_records"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    year = Column(Integer, nullable=False)
    month = Column(Integer, nullable=False)
    base_amount = Column(Float, nullable=False)
    personal_amount = Column(Float, nullable=False)
    company_amount = Column(Float, nullable=False)

    user = relationship("User", back_populates="insurance_records")


class MedicalRecord(Base):
    __tablename__ = "medical_records"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    date = Column(DateTime, nullable=False)
    hospital = Column(String(100), nullable=False)
    department = Column(String(50), nullable=False)
    # 等保三级·存储加密：诊断（敏感个人信息），未配密钥时明文兼容
    diagnosis = Column(EncryptedString, nullable=False)
    visit_type = Column(String(30), nullable=False)
    total_cost = Column(Float, nullable=False)
    reimbursed_amount = Column(Float, nullable=False)

    user = relationship("User", back_populates="medical_records")


class MedicationRecord(Base):
    __tablename__ = "medication_records"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    date = Column(DateTime, nullable=False)
    # 等保三级·存储加密：药品名（用药史，敏感个人信息），未配密钥时明文兼容
    medication_name = Column(EncryptedString, nullable=False)
    category = Column(String(50), nullable=False)
    quantity = Column(Integer, nullable=False)
    unit_price = Column(Float, nullable=False)
    # 等保三级·存储加密：慢病标记属健康状况（4 级），密文存 "1"/"0"
    is_chronic = Column(EncryptedBoolean, default=False)

    user = relationship("User", back_populates="medication_records")


class PolicyDocument(Base):
    __tablename__ = "policy_documents"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False)
    content = Column(String, nullable=False)
    source = Column(String(100))
    publish_date = Column(DateTime)
    category = Column(String(50))
    tags = Column(String(200))


class DataAuthorization(Base):
    __tablename__ = "data_authorizations"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    data_type = Column(String(50), nullable=False)
    authorized_agent = Column(String(100), nullable=False)
    authorized_at = Column(DateTime, default=lambda: datetime.now(UTC))
    expires_at = Column(DateTime, nullable=False)
    is_active = Column(Boolean, default=True)

    user = relationship("User", back_populates="authorizations")


class EEGRecord(Base):
    """脑电采集记录（BCI×医保创新模块）

    存储每次 EEG 会话的评估结果摘要，用于历史趋势分析。
    完整波形数据较大，不入库（实时生成即可）。
    """

    __tablename__ = "eeg_records"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    session_id = Column(String(80), nullable=False, index=True)
    recorded_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    duration_seconds = Column(Integer, nullable=False, default=4)
    # 等保三级·存储加密：脑电评估结果属敏感健康数据（4 级）
    mental_state = Column(EncryptedString, nullable=False)
    mental_state_label = Column(EncryptedString, nullable=False)
    # 五频段平均功率（JSON 字符串）
    avg_band_powers = Column(EncryptedText, nullable=False)
    # 四维健康指标 + 情绪（JSON 字符串）
    metrics = Column(EncryptedText, nullable=False)
    # 预警数量
    alert_count = Column(Integer, default=0)
    # 联动政策数量
    policy_link_count = Column(Integer, default=0)
    # 摘要
    summary = Column(EncryptedText, default="")

    user = relationship("User", back_populates="eeg_records")


class ImagingRecord(Base):
    """医学影像检查记录（浙江电信·医疗数链平台 影像引擎）

    存储每次影像 AI 分析会话的结果摘要（影像数据以确定性合成参数
    study_type + seed + findings 可随时复现，不存大体积 base64）。
    """

    __tablename__ = "imaging_records"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    study_id = Column(String(80), nullable=False, index=True)
    study_type = Column(String(30), nullable=False)
    seed = Column(Integer, nullable=False, default=0)
    recorded_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    # 等保三级·存储加密：影像 AI 检测发现/复核标注/结构化报告（4 级，单独同意）
    # AI 检测发现（JSON 字符串）
    findings = Column(EncryptedText, nullable=False)
    # 医生复核后标注（JSON 字符串）
    final_findings = Column(EncryptedText, nullable=True)
    # 结构化报告（JSON 字符串）
    report = Column(EncryptedText, nullable=True)
    # 风险等级（低/中/高/待复核）
    risk_level = Column(EncryptedString, default="待复核")
    # 联动政策数量
    policy_link_count = Column(Integer, default=0)

    user = relationship("User", back_populates="imaging_records")


class CancerPredictionRecord(Base):
    """泛癌卫士预测存档（Oncoformer）

    存储每次泛癌风险预测的结果摘要（风险分数 JSON），用于监管审计
    与"模型作为数据产品被消费"的存证叙事。
    """

    __tablename__ = "cancer_prediction_records"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    recorded_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    # oncoformer（真模型实时）/ oncoformer-precomputed（预计算队列）
    engine = Column(String(40), default="oncoformer")
    # ehr_only / fused / img_only / cohort_fallback
    mode = Column(String(20), default="ehr_only")
    # synthetic_visits（模拟就诊序列）/ compass_cohort（真实脱敏队列）
    source = Column(String(30), default="synthetic_visits")
    # 等保三级·存储加密：完整泛癌风险报告（4 级，单独同意）
    result = Column(EncryptedText, nullable=False)

    user = relationship("User", back_populates="cancer_records")


class BodyDocument(Base):
    """用户上传的医疗资料存档（档案管家）

    只保存解析出的文本（不存文件二进制），用于版本追溯：每条 BodyRecord 可回指来源文档。
    """

    __tablename__ = "body_documents"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    filename = Column(String(200), nullable=False)
    mime_type = Column(String(80), default="")
    # CT报告 / MRI报告 / 病历文本 / 其他
    doc_kind = Column(String(30), default="其他")
    # 等保三级·存储加密：医疗资料解析文本（4 级）
    extracted_text = Column(EncryptedText, default="")
    uploaded_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)

    user = relationship("User", back_populates="body_documents")
    records = relationship("BodyRecord", back_populates="document")


class BodyRecord(Base):
    """人体健康档案记录（档案管家）— 只增不删

    每条记录 = 用户在对话/资料中**明确陈述**的一条部位相关信息（原文转述 + 原文片段）。
    新信息永远追加，不覆盖历史；batch_id 标记同一次归档周期（版本分组）。
    不含任何推断或诊断字段。
    """

    __tablename__ = "body_records"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # 器官/部位 key（见 services/body/taxonomy.py）；确定性加密——
    # get_body_records 按 organ 等值过滤，索引保序（小枚举集合，泄露相等性已评估）
    organ = Column(DeterministicString, nullable=False, index=True)
    # 原文转述
    # 等保三级·存储加密：原文转述与原文片段（健康自述，敏感个人信息），未配密钥时明文兼容
    description = Column(EncryptedText, nullable=False)
    # 原文片段（逐字）
    raw_excerpt = Column(EncryptedText, default="")
    # 检查/发生时间，允许不完整："2026-02" / "2026-07-15" / ""
    event_date = Column(String(10), default="")
    # chat | upload
    source_type = Column(String(10), nullable=False)
    # 对话输入 / CT报告 / MRI报告 / 病历文本 / 其他
    source_label = Column(String(30), nullable=False)
    # conversation_id 或 文件名
    source_ref = Column(String(200), default="")
    document_id = Column(Integer, ForeignKey("body_documents.id"), nullable=True)
    batch_id = Column(String(40), default="", index=True)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)

    user = relationship("User", back_populates="body_records")
    document = relationship("BodyDocument", back_populates="records")


class BodyArchiveFile(Base):
    """数字人体档案原始附件。

    S2 起（存储演进方案）原件出库：密文落对象存储
    （app/services/object_store.py，信封同 YIBAO_DATA_KEY），本表只留
    storage_uri + 元数据 + 审计关联。content 保留为历史 BLOB 兼容读
    （storage_uri 为空的旧行），新写入一律 storage_uri。
    """

    __tablename__ = "body_archive_files"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    stored_name = Column(String(160), nullable=False)
    filename = Column(String(200), nullable=False)
    mime_type = Column(String(100), nullable=False)
    category = Column(String(40), default="原始资料")
    note = Column(String(200), default="")
    size_bytes = Column(Integer, nullable=False)
    # 对象存储 URI（local://archive/{uid}/{name} | s3://{bucket}/{key}）；
    # 新写入必填，历史行可为空（回落读 content）
    storage_uri = Column(String(500), nullable=True)
    # 等保三级·存储加密：历史 BLOB（S2 前的存量行；迁移脚本迁空后仅作兼容）
    content = Column(EncryptedBinary, nullable=True)
    uploaded_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)

    user = relationship("User", back_populates="body_archive_files")


class FederationJob(Base):
    """联邦学习任务（浙江电信·医疗数链平台底座）。

    event_hash 审计存证链：每个任务的存证哈希由上一任务哈希 + 本任务
    摘要串联计算（sha256），任何结果篡改都会导致链条断裂。
    """

    __tablename__ = "federation_jobs"

    id = Column(String(36), primary_key=True)
    task = Column(String(100), nullable=False, default="hf_readmission")
    rounds = Column(Integer, nullable=False, default=12)
    local_epochs = Column(Integer, nullable=False, default=3)
    dp_sigma = Column(Float, nullable=False, default=0.0)
    clip_norm = Column(Float, nullable=False, default=1.0)
    status = Column(String(20), nullable=False, default="running")  # running/done/failed
    result = Column(Text, nullable=True)  # JSON：AUC 曲线、最终 AUC、逐院对比
    duration_ms = Column(Integer, nullable=True)
    prev_hash = Column(String(64), nullable=True)
    event_hash = Column(String(64), nullable=True)
    seq = Column(Integer, nullable=True)  # 存证链单调序（并发安全取前驱，UNIQUE 索引见 migration）
    # WP5 本体契约持久化（alembic ontology v3）：训练时可复现口径
    ontology_version = Column(String(16), nullable=True)
    feature_contract_hash = Column(String(80), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class DataProduct(Base):
    """数据产品（数据要素流通目录中的上架商品）。"""

    __tablename__ = "data_products"

    id = Column(String(36), primary_key=True)
    name = Column(String(120), nullable=False)
    provider = Column(String(60), nullable=False)  # 提供方：医院/平台/应用
    data_type = Column(String(40), nullable=False)  # 数据集/模型API/治理产物/算法服务
    description = Column(Text, default="")
    sample_count = Column(Integer, default=0)
    price = Column(Integer, default=0)  # 元
    price_unit = Column(String(20), default="套")  # 套/年/次
    privacy_tech = Column(String(120), default="")  # 隐私技术标签
    status = Column(String(20), default="在售")  # 在售/已下架
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class DataTransaction(Base):
    """数据要素交易（含授权审批与审计存证链）。"""

    __tablename__ = "data_transactions"

    id = Column(String(36), primary_key=True)
    product_id = Column(String(36), ForeignKey("data_products.id"), nullable=False, index=True)
    product_name = Column(String(120), nullable=False)
    buyer = Column(String(80), nullable=False)  # 买方：应用生态/机构
    amount = Column(Integer, nullable=False)
    status = Column(String(20), nullable=False, default="待授权")  # 待授权/已成交/已驳回
    revenue_provider = Column(Integer, default=0)  # 医院 70%
    revenue_platform = Column(Integer, default=0)  # 平台 20%
    revenue_contributor = Column(Integer, default=0)  # 数据贡献者 10%
    purpose = Column(String(200), default="")  # 用途限定
    prev_hash = Column(String(64), nullable=True)
    event_hash = Column(String(64), nullable=True)
    seq = Column(Integer, nullable=True)  # 存证链单调序（并发安全取前驱，UNIQUE 索引见 migration）
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class PaymentOrder(Base):
    """支付宝当面付订单（Agent 微支付 / 数据产品结算）。

    kind：marketplace（数据产品购买，支付成功后自动创建已成交交易+分账）
    / agent_service（智能体按次付费）。
    双模：沙箱模拟（演示）/ 真实当面付（个人免资质，小额）。
    """

    __tablename__ = "payment_orders"

    id = Column(Integer, primary_key=True, index=True)
    order_no = Column(String(32), unique=True, nullable=False, index=True)
    kind = Column(String(20), nullable=False)  # marketplace / agent_service
    ref_id = Column(String(60), default="")  # 产品 id 或服务键（如 cancer_predict）
    user_id = Column(String(50), default="")  # 下单用户（可空：匿名购买演示）
    subject = Column(String(120), nullable=False)
    amount_cents = Column(Integer, nullable=False)
    status = Column(String(20), nullable=False, default="pending")  # pending/paid/closed
    gateway = Column(String(10), nullable=False, default="sandbox")  # sandbox/live
    qr_code = Column(String(500), default="")
    trade_no = Column(String(64), default="")  # 支付宝交易号（沙箱为模拟值）
    paid_at = Column(DateTime, nullable=True)
    pay_proof = Column(String(64), default="")  # 支付存证哈希（可信数据空间叙事）
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class ChainAnchor(Base):
    """存证链外部锚定（P2-3.4）。

    定期把链尖摘要（联邦任务链 + 交易链的 event_hash 合并哈希）
    送公共可信时间戳机构（RFC 3161 TSA）签名，防止内部重算哈希抵赖。
    TSA 不可达时降级为 offline 记录（链尖仍留痕，下次补锚）。
    """

    __tablename__ = "chain_anchors"

    id = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    tip_hash = Column(String(64), nullable=False)  # sha256(fed_tip|market_tip|event_count)
    fed_tip = Column(String(64), nullable=False)  # 联邦任务链最新 event_hash（空链用 0*64）
    market_tip = Column(String(64), nullable=False)  # 交易链最新 event_hash（空链用 0*64）
    event_count = Column(Integer, default=0)  # 两链累计存证事件数
    tsa_url = Column(String(255), default="")
    status = Column(String(20), nullable=False, default="pending")  # anchored / offline
    ts_token_b64 = Column(Text, default="")  # RFC3161 TimeStampResp 令牌（base64）
    error = Column(String(255), default="")


class AccessDenialLog(Base):
    """越权访问审计（P0 生产鉴权：严格模式下 401/403 拒绝记录落库）。"""

    __tablename__ = "access_denial_logs"

    id = Column(Integer, primary_key=True, index=True)
    ts = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    method = Column(String(10), nullable=False)
    path = Column(String(255), nullable=False)
    target_user_id = Column(String(50), default="")  # 被尝试访问的用户（列表型端点为空）
    status_code = Column(Integer, nullable=False)  # 401 / 403
    reason = Column(String(60), nullable=False)  # missing_session/cross_user_access/…
    client_ip = Column(String(64), default="")
    token_present = Column(Boolean, default=False)


class FederatedNode(Base):
    """联邦节点注册表（P1.1 医院侧节点 Agent）。

    平台只保存节点名称与凭证哈希（sha256），不接触任何患者数据；
    节点 token 仅在注册响应中明文返回一次，此后节点持有、平台比对哈希。
    """

    __tablename__ = "federated_nodes"

    id = Column(String(36), primary_key=True)
    name = Column(String(100), nullable=False)  # 医院/节点名称
    # P2.3 多租户：节点归属医院租户（可空=平台直管节点，历史数据 NULL）
    hospital_id = Column(Integer, index=True, nullable=True)
    token_hash = Column(String(64), nullable=False, index=True)  # sha256(node_token)
    status = Column(String(20), nullable=False, default="active")  # active/disabled
    # P1.3 节点存活可见性：节点面任一认证通过的请求都会刷新（管理端据此发现掉线节点）
    last_seen_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class DistributedJob(Base):
    """分布式联邦任务（真实部署形态，区别于进程内仿真的 federation_jobs）。

    coordinator 只持有：任务配置、聚合联邦统计（scaler）、聚合模型参数、
    各节点上报的聚合指标；原始数据自始至终不出节点。
    prev_hash/event_hash：任务级存证链（与 federation_jobs 同款 sha256 串联）。
    """

    __tablename__ = "distributed_federation_jobs"

    id = Column(String(36), primary_key=True)
    task = Column(String(100), nullable=False, default="hf_readmission")
    rounds = Column(Integer, nullable=False, default=12)
    local_epochs = Column(Integer, nullable=False, default=3)
    dp_sigma = Column(Float, nullable=False, default=0.0)
    clip_norm = Column(Float, nullable=False, default=1.0)
    # P1.3 增加 paused：管理端手动暂停（节点拔线/检修），resume 后从 current_round 断点续训
    status = Column(String(20), nullable=False, default="collecting")  # collecting/running/paused/done/failed
    current_round = Column(Integer, nullable=False, default=0)  # 0=收集联邦统计阶段
    # P2.3 多租户：发起租户（hospital_admin 创建=其医院；operator 创建=None=平台级）
    hospital_id = Column(Integer, index=True, nullable=True)
    expected_nodes = Column(Text, nullable=False, default="[]")  # JSON：被指派节点 id 列表
    scaler_state = Column(Text, nullable=True)  # JSON {n, mean, std} 全局标准化器（聚合量）
    global_coef = Column(Text, nullable=True)  # JSON 当前全局模型参数（聚合量）
    result = Column(Text, nullable=True)  # JSON 最终结果（加权 AUC、逐节点指标）
    duration_ms = Column(Integer, nullable=True)
    prev_hash = Column(String(64), nullable=True)
    event_hash = Column(String(64), nullable=True)
    seq = Column(Integer, nullable=True)  # 存证链单调序（并发安全取前驱，UNIQUE 索引见 migration）
    # WP5 本体契约持久化（alembic ontology v3）：训练时可复现口径
    ontology_version = Column(String(16), nullable=True)
    feature_contract_hash = Column(String(80), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class DistributedUpdate(Base):
    """节点上行参数记录（应用层 AES-256-GCM 加密信封）。

    payload_enc 存密文信封原文（`enc2:key_id:nonce:ct`，密钥环 FEDERATION_PARAM_KEYS/
    FEDERATION_PARAM_KEY；旧 enc1:nonce:ct 过渡兼容）；
    平台聚合时即时解密、落库仅存密文与聚合指标，明文参数不留存；
    密钥轮换后旧密钥销毁 → 历史密文永久不可解密（P1.2 验收语义）。
    """

    __tablename__ = "distributed_job_updates"

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(String(36), nullable=False, index=True)
    node_id = Column(String(36), nullable=False, index=True)
    round_idx = Column("round", Integer, nullable=False)  # 0=联邦统计阶段
    kind = Column(String(20), nullable=False)  # moments/update
    payload_enc = Column(Text, nullable=False)  # 加密信封（或联调模式明文 JSON）
    n_samples = Column(Integer, nullable=True)
    local_auc = Column(Float, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class TenantUsageDaily(Base):
    """租户计费计量日报（P2.3 多租户·计量报表唯一事实源）。

    按 (日期, 医院, 指标) 聚合的用量计数，业务写入点 upsert 累加：
    - federated_jobs：医院发起的分布式联邦任务数（create_job）
    - node_updates：该院节点的参数/统计上行次数（moments/update 落库成功）
    报表端点 /api/admin/tenants/usage 按 scope 输出（hospital_admin 强制本院）。
    """

    __tablename__ = "tenant_usage_daily"
    __table_args__ = (UniqueConstraint("usage_date", "hospital_id", "metric",
                                       name="uq_tenant_usage_day_hospital_metric"),)

    id = Column(Integer, primary_key=True, index=True)
    usage_date = Column(String(10), nullable=False, index=True)  # YYYY-MM-DD（UTC）
    hospital_id = Column(Integer, nullable=False, index=True)
    metric = Column(String(40), nullable=False)  # federated_jobs / node_updates / …
    value = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False,
                        onupdate=lambda: datetime.now(UTC))


class PropagationEvent(Base):
    """本体变更传播事件（P0-3 · 对标 Foundry Ontology 的变更实时传播）。

    一条业务变更（就诊取消/患者转院/授权撤销/产品下架）沿 CDM 关系边
    传播到所有受影响对象；每个受影响对象带动作（update 实际变更 /
    flag_review 标记复核 / notify 通知）。事件本身入存证链
    （prev_hash/event_hash sha256 串联），任何篡改都会导致链条断裂。
    """

    __tablename__ = "propagation_events"

    id = Column(String(36), primary_key=True)
    event_type = Column(String(50), nullable=False)  # encounter.cancelled / patient.transferred / …
    source_object = Column(String(120), nullable=False)  # 源对象 "encounter:11"
    payload = Column(Text, default="{}")  # JSON：事件参数（如转院目标医院）
    affected = Column(Text, default="[]")  # JSON：[{object, ref, action, note, applied}]
    affected_count = Column(Integer, default=0)
    status = Column(String(20), nullable=False, default="executed")  # executed/failed
    prev_hash = Column(String(64), nullable=True)
    event_hash = Column(String(64), nullable=True)
    seq = Column(Integer, nullable=True)  # 存证链单调序（并发安全取前驱，UNIQUE 索引见 migration）
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class ExchangeApplication(Base):
    """应用上架申请（P1-1 Solution Exchange 质保门 · 对标 NHS 应用打包+质保跨院分发）。

    提交 manifest → 自动质量门四规则（PHI 零残留/评估分数/数据分级合规/安全扫描）
    → 全部通过签发质保证书（certificate_hash 入存证链）并自动上架为「应用」类数据产品；
    任一失败驳回并列明原因。一线自建应用走同一质保门（P1-2「治理而非禁止」的产品化）。
    """

    __tablename__ = "exchange_applications"

    id = Column(String(36), primary_key=True)
    app_name = Column(String(120), nullable=False)
    provider = Column(String(60), nullable=False)  # 医院/开发者/厂商
    version = Column(String(20), default="1.0")
    self_built = Column(Boolean, default=False)  # 一线自建通道（P1-2）
    manifest = Column(Text, default="{}")  # JSON：能力/数据域/隐私技术/评估证据/安全扫描
    qa_results = Column(Text, default="[]")  # JSON：[{rule, passed, detail}]
    certificate_hash = Column(String(64), default="")  # 质保证书哈希（QA 全过时签发）
    status = Column(String(20), nullable=False, default="pending")  # pending/certified/rejected/delisted
    reviewer_note = Column(String(500), default="")
    product_id = Column(String(36), default="")  # 自动上架的数据产品 id
    prev_hash = Column(String(64), nullable=True)
    event_hash = Column(String(64), nullable=True)
    seq = Column(Integer, nullable=True)  # 存证链单调序（并发安全取前驱，UNIQUE 索引见 migration）
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    reviewed_at = Column(DateTime, nullable=True)

    @property
    def manifest_json(self) -> dict:
        return json.loads(self.manifest or "{}")

    @property
    def qa_results_json(self) -> list:
        return json.loads(self.qa_results or "[]")


class ExchangeAdoption(Base):
    """应用跨院采用/调用/评分（P1-3 · 按 NHS「按临床有用性竞争的市场」口径）。"""

    __tablename__ = "exchange_adoptions"

    id = Column(Integer, primary_key=True, index=True)
    app_id = Column(String(36), nullable=False, index=True)
    hospital = Column(String(60), nullable=False)  # 采用医院/机构
    event = Column(String(20), nullable=False)  # adopt / call / rate
    score = Column(Integer, nullable=True)  # 评分 1-5（rate 事件）
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class GovernedRecord(Base):
    """病历治理产物正式资产（P2-1 回写分层 L2：采集直入正式资产）。

    治理流水线（PHI 脱敏 + 结构化）的产物登记为湖仓正式资产：
    - 只存脱敏后的结构化结果与原文 sha256 指纹（原文与 PHI 不落库）；
    - 进入湖仓目录（data_lake.WAREHOUSE_TABLES），可被数据产品/联邦引用；
    - event_hash 存证链：治理产物可审计、防篡改。
    """

    __tablename__ = "governed_records"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(50), default="")  # 治理发起用户（可空：院内批量治理）
    source_note_hash = Column(String(64), nullable=False)  # 原文 sha256 指纹（不存原文）
    structured = Column(Text, default="{}")  # JSON：脱敏+结构化结果
    entity_count = Column(Integer, default=0)  # PHI 脱敏实体数
    engine = Column(String(20), default="rule")  # llm / rule（兜底）
    status = Column(String(20), default="ready")  # ready / referenced / withdrawn
    prev_hash = Column(String(64), nullable=True)
    event_hash = Column(String(64), nullable=True)
    seq = Column(Integer, nullable=True)  # 存证链单调序（并发安全取前驱，UNIQUE 索引见 migration）
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)

    @property
    def structured_json(self) -> dict:
        return json.loads(self.structured or "{}")


class GovernanceConflict(Base):
    """治理冲突台账（P3-4 对标 FDP 数据治理：重复/矛盾检测 + 监管仲裁）。

    两类确定性冲突（规则检测，无 LLM）：
    - duplicate：同一原文指纹（source_note_hash）被重复治理登记 → 重复资产；
    - contradiction：同一患者跨院治理结果的稳定属性矛盾（如性别 男/女）。

    台账自身 sha256 存证链（prev_hash/event_hash 串联，与 federation_jobs 同款）：
    登记即入链、登记哈希不因仲裁改写；仲裁动作另经传播事件链
    （propagation_events，事件类型 conflict.adjudicated）留痕，双链可分别验证。
    """

    __tablename__ = "governance_conflicts"

    id = Column(String(36), primary_key=True)
    conflict_type = Column(String(20), nullable=False)  # duplicate / contradiction
    subject_type = Column(String(30), nullable=False)   # governed_record / patient_attribute
    subject_key = Column(String(120), nullable=False)   # 原文指纹 或 user:{id}:sex
    payload_a = Column(Text, default="{}")  # JSON：冲突一方快照（含 record_id）
    payload_b = Column(Text, default="{}")  # JSON：冲突另一方快照
    detail = Column(Text, default="")  # 人读描述
    status = Column(String(20), default="open")  # open / adjudicated / dismissed
    resolution = Column(Text, default="{}")  # JSON：{action, note, adjudication_event_id}
    adjudicator_id = Column(String(50), default="")
    adjudicated_at = Column(DateTime, nullable=True)
    prev_hash = Column(String(64), nullable=True)
    event_hash = Column(String(64), nullable=True)
    seq = Column(Integer, nullable=True)  # 存证链单调序（并发安全取前驱，UNIQUE 索引见 migration）
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)

    @property
    def payload_a_json(self) -> dict:
        return json.loads(self.payload_a or "{}")

    @property
    def payload_b_json(self) -> dict:
        return json.loads(self.payload_b or "{}")


class TriageItem(Base):
    """置信度分流台账（P1 · 对标 SAGEAgent 不确定性驱动的决策与人工在环）。

    智能体结论按置信度分流并留痕（不落姓名/原文/PHI，仅内部用户标识）：
    - auto     高置信自动通过（同一结论重复出现只累计 occurrences）；
    - pending  低置信进入医师/监管复核队列（同一结论仅一条在队，幂等）；
    - approved / rejected  人工复核结论（终态：同一结论再次出现只累计次数，
              不重新入队——复核决定对后续同名结论持续生效）。

    幂等键 = (source, subject_ref, conclusion_key)；人群级结论（如队列基线）
    subject_ref 为空，全平台共用一条。状态只会自动向「更需要人工关注」的方向
    迁移（auto → pending，分流阈值上调时），离开 pending 必须经过人工复核。

    confidence 为「补齐信息后结论不被改写」的估计（模型自报 + 规则校准）：
    基于在场证据的规则置信高；基于数据缺失的规则置信低（他院就诊/外购药即可改写）。

    分级：结论键/结论/依据说明/复核意见与用户标识组合即构成推断性健康评估
    （管理办法判级规则 2），按 4 级存储加密；conclusion_key 需等值去重，用确定性
    加密（小枚举集合，与 body_records.organ 同款权衡）。复核动作另经传播事件链
    留痕（propagation_events，事件类型 triage.reviewed），两链可分别验证。
    """

    __tablename__ = "triage_items"

    id = Column(String(36), primary_key=True)
    source = Column(String(30), nullable=False)  # cancer / health_alert
    subject_ref = Column(String(50), default="", index=True)  # 内部用户标识（不落 PHI）；人群级结论为空
    # P2.3 多租户：结论所属患者的医院租户（NULL=平台/患者侧用户）；医师/院管按本院 scope 复核
    hospital_id = Column(Integer, index=True, nullable=True)
    # 等保三级·存储加密：结论键（规则名/癌种+时相）与用户组合即推断性健康评估（4 级）；
    # 确定性加密——分流幂等去重按等值查找（小枚举集合）
    conclusion_key = Column(DeterministicString, nullable=False, index=True)
    conclusion = Column(EncryptedString, default="")  # 结论摘要（不含姓名/原文；4 级加密）
    confidence = Column(Float, nullable=False)
    threshold = Column(Float, nullable=False)  # 分流时生效阈值（口径留痕）
    basis = Column(String(30), default="")  # 置信度依据：presence/pattern/absence/model/population_baseline
    reason = Column(EncryptedText, default="")  # 置信度构成说明（含档案年龄等评估依据，4 级加密）
    status = Column(String(20), nullable=False, default="pending", index=True)  # auto/pending/approved/rejected
    occurrences = Column(Integer, default=1)  # 同一结论出现次数（留痕累计）
    last_seen_at = Column(DateTime, nullable=True)
    reviewer_id = Column(String(50), default="")
    review_note = Column(EncryptedText, default="")  # 复核意见（可能含临床判断，4 级加密）
    reviewed_at = Column(DateTime, nullable=True)
    review_prev_hash = Column(String(64), nullable=True)
    review_hash = Column(String(64), nullable=True)
    seq = Column(Integer, nullable=True)  # 存证链单调序（并发安全取前驱，UNIQUE 索引见 migration）
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class GovernanceRule(Base):
    """可演化治理规则表（P2 · 对标 SAGEAgent 语义记忆：规则「提出-检查-淘汰」）。

    治理规则（质保门评估分线 / 4 级数据域清单 / 冲突检测属性 / 分流阈值）登记为
    带版本的状态行：提案 → 金标集回放验证（指标不劣化才准上线）→ 上线/淘汰。
    - proposed  已提案且回放通过，待 regulator 上线；
    - rejected  回放劣化（提案即拒，或上线复验时劣化）——保留为「想改但被拒」的留痕；
    - active    生效中；每条规则键同一时刻至多一个 active 版本；
    - retired   被新版本替换或人工淘汰。
    无 active 版本时回落代码默认值（与规则表引入前行为逐字一致）。上线/淘汰动作
    另经传播事件链留痕（rule.activated / rule.retired，含存量对象受影响闭包）。
    全部版本行 sha256 链留痕：谁/何时/为什么改。
    """

    __tablename__ = "governance_rules"

    id = Column(String(36), primary_key=True)
    rule_key = Column(String(60), nullable=False, index=True)  # exchange.eval_threshold 等
    module = Column(String(30), nullable=False)  # 适用模块：exchange_qa / conflict / triage
    stage = Column(String(30), nullable=False)  # 适用阶段：apply / detect / triage
    action = Column(String(30), nullable=False)  # 行动方向：reject / detect / review
    params = Column(Text, default="{}")  # JSON 规则内容
    version = Column(Integer, nullable=False, default=1)
    status = Column(String(20), nullable=False, default="proposed", index=True)  # proposed/active/retired/rejected
    note = Column(String(500), default="")  # 为什么改
    source = Column(String(30), default="manual")  # manual / reflection（规则演化来源）
    replay_report = Column(Text, default="{}")  # JSON 回放报告（自动生成，随版本留痕）
    proposed_by = Column(String(50), default="")
    prev_hash = Column(String(64), nullable=True)
    event_hash = Column(String(64), nullable=True)
    seq = Column(Integer, nullable=True)  # 存证链单调序（并发安全取前驱，UNIQUE 索引见 migration）
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    activated_at = Column(DateTime, nullable=True)
    retired_at = Column(DateTime, nullable=True)

    @property
    def params_json(self) -> dict:
        return json.loads(self.params or "{}")

    @property
    def replay_report_json(self) -> dict:
        return json.loads(self.replay_report or "{}")


# ===========================================================================
# HPCV-GV1.0 专病数据集垂直链路（温州幽门螺杆菌队列 · 一主五源、三层六门、双标一裁）
#
# 平台库只存 HPCV 代理键（HPCV000001）+ 泛化人口学字段；姓名/证件号/手机号仅存在
# 于 ODS 文件层（data/hpcv/raw/），DWD 起不落直接标识符（课题脱敏规则）。
# 测量值/内镜文本/标注结论按 4 级存储加密或假名化+导出层 k≥10 匿名（见
# data_classification.py 台账备注）。数据链路：五源 CSV → mapper 归一 → 主索引
# R1-R4 → 有效人份 → S1-S5/E1-E5 预标 → 双标一裁 → G0-G5 门禁 → ADS 导出 → 数据产品。
# ===========================================================================


class HpcvResident(Base):
    """专病队列居民主索引（一主五源的「一主」）。

    由 ODS 居民主数据经 R1-R4 规则合并生成：一人一行、终身不变；
    合并动作另入 hpcv_merge_log（可回滚）与传播事件链（cohort.merged）。
    """

    __tablename__ = "hpcv_residents"

    id = Column(String(20), primary_key=True)  # HPCV000001 代理键（不落证件号/姓名）
    age = Column(Integer, nullable=False)
    gender = Column(String(10), nullable=False)  # 男/女
    community_code = Column(String(40), nullable=False)
    age_group = Column(String(10), nullable=False)  # 五岁年龄段（脱敏泛化）
    merge_status = Column(String(20), nullable=False, default="独立")  # 独立/待核（宁缺毋滥）
    dataset_version = Column(String(20), nullable=False, default="GV1.0")
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class HpcvScreeningVisit(Base):
    """筛查检测记录（一检一行；ODS 五源经 mapper 写法归一后的 DWD 事实表）。

    检测记录全量保留、永不删除（唯一居民、全量记录原则）；
    有效人份五条件判定落在 valid_person（目标库内/四项授权/结果有效/已回传/非重复）。
    """

    __tablename__ = "hpcv_screening_visits"

    id = Column(String(20), primary_key=True)  # visit_id V000001
    resident_id = Column(String(20), nullable=False, index=True)
    batch_id = Column(String(40), nullable=False)
    org_code = Column(String(40), nullable=False)
    org_type = Column(String(20), nullable=False, default="社区")
    register_channel = Column(String(20), nullable=False)  # 现场/接诊弹窗/公卫回流
    # 等保三级·存储加密：症状评分/报警标志/UBT 测量值/判定（4 级，假名化健康数据）
    symptom_score = Column(EncryptedString, nullable=False, default="0")
    alarm_flag = Column(EncryptedBoolean, nullable=False, default=False)
    test_method = Column(String(10), nullable=False)  # C13 / C14
    dob_value = Column(EncryptedString, nullable=True)  # C13 超基准值 ‰（灰区 [3.8,4.2)）
    dpm_value = Column(EncryptedString, nullable=True)  # C14 每分钟衰变数（灰区 [90,110)）
    test_judge = Column(EncryptedString, nullable=False, default="")  # P/N/G/X（写法归一后）
    box_code = Column(String(40), nullable=False, default="")
    retest_flag = Column(Boolean, nullable=False, default=False)
    retest_result = Column(EncryptedString, nullable=True)  # P/N（复检回传后重判）
    auth_informed = Column(Boolean, nullable=False, default=False)
    auth_personal = Column(Boolean, nullable=False, default=False)
    auth_datause = Column(Boolean, nullable=False, default=False)
    auth_followup = Column(Boolean, nullable=False, default=False)
    auth_complete = Column(Boolean, nullable=False, default=False)
    valid_person = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class HpcvEndoscopy(Base):
    """内镜精查记录（一次精查一行；E1-E5 由 R-E1~E5 规则从文本报告重判）。

    内镜所见与病理文本按 4 级存储加密、不出域；导出仅含结构化分级
    （课题边界：内镜图像与病理切片原始文件不入集）。
    """

    __tablename__ = "hpcv_endoscopies"

    id = Column(String(20), primary_key=True)  # E000001
    resident_id = Column(String(20), nullable=False, index=True)
    referral_no = Column(String(40), nullable=False, default="")
    hospital_code = Column(String(40), nullable=False, default="")
    visit_time = Column(String(10), nullable=False, default="")  # YYYY-MM-DD
    atrophy_type = Column(String(10), nullable=False, default="")  # 木村-竹本 C1/C2/C3/O1/O2/O3
    # 等保三级·存储加密：内镜诊断与病理文本（4 级，仅院内及明确授权场景）
    diagnosis_text = Column(EncryptedText, nullable=False, default="")
    endo_class = Column(String(10), nullable=False, default="")  # E1-E5（规则重判，空=转 A 类人工）
    biopsy_flag = Column(Boolean, nullable=False, default=False)
    pathology_text = Column(EncryptedText, nullable=False, default="")
    cancer_flag = Column(EncryptedBoolean, nullable=False, default=False)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class HpcvTreatment(Base):
    """根除治疗记录（一次治疗一行；S3「已根除」判定的证据表）。"""

    __tablename__ = "hpcv_treatments"

    id = Column(String(20), primary_key=True)  # T000001
    resident_id = Column(String(20), nullable=False, index=True)
    regimen = Column(String(60), nullable=False, default="")
    start_date = Column(String(10), nullable=False, default="")
    end_date = Column(String(10), nullable=False, default="")
    retest_date = Column(String(10), nullable=False, default="")
    # 等保三级·存储加密：复查结果与根除判定（4 级，健康状况）
    retest_result = Column(EncryptedString, nullable=False, default="")  # 阴性/阳性/空
    eradicated = Column(EncryptedBoolean, nullable=False, default=False)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class HpcvFollowUp(Base):
    """推流随访记录（一次推送一行；推流率/到诊率/应答率的统计基础）。"""

    __tablename__ = "hpcv_follow_ups"

    id = Column(String(20), primary_key=True)  # F000001
    resident_id = Column(String(20), nullable=False, index=True)
    referral_no = Column(String(40), nullable=False, default="")
    push_channel = Column(String(20), nullable=False, default="")
    respond_flag = Column(Boolean, nullable=False, default=False)
    visit_status = Column(String(10), nullable=False, default="")  # V1 到诊/V2 待随访/V3 失访
    follow_round = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class HpcvLabel(Base):
    """队列标注（一条标注一行；「双标一裁」的载体）。

    label_value/pre_label/arbitrate_result 为健康结论，按 4 级存储加密；
    label_class 为标注分层（A 高风险双标全检 / B 中风险交叉复核 / C 低风险预标+抽检），
    A 类与分歧标注经 triage 分流进人工复核队列（复核=仲裁，结论回写本表）。
    """

    __tablename__ = "hpcv_labels"

    id = Column(String(20), primary_key=True)  # L000001
    resident_id = Column(String(20), nullable=False, index=True)
    label_type = Column(String(20), nullable=False)  # 感染状态 / 内镜分级 / 胃癌结局
    # 等保三级·存储加密：感染状态/内镜分级结论（4 级，推断性健康评估）
    label_value = Column(EncryptedString, nullable=False, default="")
    pre_label = Column(EncryptedString, nullable=False, default="")
    annotator_1 = Column(String(20), nullable=False, default="RULE")
    annotator_2 = Column(String(20), nullable=False, default="")
    disagree = Column(Boolean, nullable=False, default=False)
    arbiter = Column(String(20), nullable=False, default="")
    arbitrate_result = Column(EncryptedString, nullable=False, default="")
    label_version = Column(String(10), nullable=False, default="LB1.0")
    label_class = Column(String(10), nullable=False, default="C")  # A/B/C 分层
    # 标签可用性状态机（训练消费方按此过滤）：prelabel 规则预标待人工标注 /
    # annotated 已人工标注 / arbitrating 分歧仲裁中 / certified 双标一致或仲裁终态（训练可用）
    status = Column(String(20), nullable=False, default="prelabel")
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class HpcvConsent(Base):
    """四项授权台账（一人四行：知情同意/个人信息/数据使用/随访）。

    入集充分条件：四项授权齐备，缺一即不计有效人份（G3 门禁）；
    撤回授权 15 日内全链路生效、按版本化语义从下一版本起移除（cohort.consent_withdrawn 事件）。
    """

    __tablename__ = "hpcv_consents"

    id = Column(Integer, primary_key=True, index=True)
    resident_id = Column(String(20), nullable=False, index=True)
    consent_type = Column(String(20), nullable=False)  # informed/personal/datause/followup
    granted = Column(Boolean, nullable=False, default=False)
    granted_at = Column(DateTime, nullable=True)
    withdrawn_at = Column(DateTime, nullable=True)
    dataset_version = Column(String(20), nullable=False, default="GV1.0")
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class HpcvMergeLog(Base):
    """主索引合并日志（R1-R4；合并留痕可回滚，事件另入传播链）。

    谁/何时/依据哪条规则合并了哪两条记录；「唯一居民、全量记录」：
    居民记录一份，检测记录永不删除。
    """

    __tablename__ = "hpcv_merge_log"

    id = Column(Integer, primary_key=True, index=True)
    rule = Column(String(10), nullable=False)  # R1/R2/R3/R4
    confidence = Column(Float, nullable=False, default=0.0)
    from_key = Column(String(40), nullable=False, default="")  # 被合并的源人员键
    to_resident = Column(String(20), nullable=False, default="")  # 归并后的主索引
    action = Column(String(20), nullable=False, default="")  # 自动合并/人工确认/待核
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class HpcvGateRun(Base):
    """数据集质量门禁运行证书（G0-G5；一批一行，证书哈希入存证链）。

    每批数据依次通过六道门禁方可入集；门禁结果与月度六项指标随批留痕，
    证书 sha256 串联（prev_hash/event_hash），供数据产品上架时引用（质保证书）。
    """

    __tablename__ = "hpcv_gate_runs"

    id = Column(String(36), primary_key=True)
    batch_id = Column(String(40), nullable=False, default="GV1.0-DEMO")
    results = Column(Text, nullable=False, default="[]")  # JSON [{gate,item,value,threshold,passed}]
    passed_count = Column(Integer, nullable=False, default=0)
    total_count = Column(Integer, nullable=False, default=0)
    metrics = Column(Text, nullable=False, default="{}")  # JSON 月度六项指标
    certificate_hash = Column(String(64), nullable=False, default="")
    prev_hash = Column(String(64), nullable=True)
    event_hash = Column(String(64), nullable=True)
    seq = Column(Integer, nullable=True)  # 存证链单调序（并发安全取前驱，UNIQUE 索引见 migration）
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)

    @property
    def results_json(self) -> list:
        return json.loads(self.results or "[]")

    @property
    def metrics_json(self) -> dict:
        return json.loads(self.metrics or "{}")


class HpcvCohortRecord(Base):
    """一人一档导出视图（ADS · 去标识 + k≥10 匿名后的可流通形态）。

    面向使用方（数据产品封装/科研/AI 训练）的宽表：约 28 字段，一人一行；
    字段级脱敏（出生日期→年龄段、住址→社区代码、检测日期→年月）+
    k≥10 匿名与最小单元格抑制（导出 API 前置校验）。级联自 DWD 规则预标结果。
    """

    __tablename__ = "ads_hpcv_gv10"

    id = Column(String(20), primary_key=True)  # resident_id 代理键
    age_group = Column(String(10), nullable=False, default="")
    gender = Column(String(10), nullable=False, default="")
    district_code = Column(String(10), nullable=False, default="330302")
    community_code = Column(String(40), nullable=False, default="")
    cohort_batch = Column(String(40), nullable=False, default="")
    test_count = Column(Integer, nullable=False, default=0)
    symptom_score = Column(Integer, nullable=False, default=0)  # T0 问卷症状评分（V1.1 因子输入）
    first_test_month = Column(String(10), nullable=False, default="")
    latest_method = Column(String(10), nullable=False, default="")
    latest_dob_value = Column(String(20), nullable=False, default="")  # C13 ‰（导出层）
    latest_dpm_value = Column(String(20), nullable=False, default="")  # C14 DPM（导出层）
    latest_judge = Column(String(4), nullable=False, default="")
    severity_grade = Column(String(4), nullable=False, default="")  # 0/1/2/3 四级（半开区间）
    push_level = Column(String(4), nullable=False, default="")  # 1-4 推流级别
    retest_count = Column(Integer, nullable=False, default=0)
    infection_state = Column(String(10), nullable=False, default="")  # S1-S5/A类人工
    state_basis = Column(String(10), nullable=False, default="")
    treatment_history = Column(String(4), nullable=False, default="否")
    endoscopy_flag = Column(String(4), nullable=False, default="否")
    endoscopy_class = Column(String(10), nullable=False, default="")
    pathology_flag = Column(String(4), nullable=False, default="否")
    cancer_flag = Column(String(4), nullable=False, default="否")
    push_flag = Column(String(4), nullable=False, default="否")
    respond_flag = Column(String(4), nullable=False, default="")
    visit_status = Column(String(10), nullable=False, default="")
    auth_complete = Column(String(4), nullable=False, default="否")
    valid_person = Column(String(4), nullable=False, default="否")
    dataset_version = Column(String(20), nullable=False, default="GV1.0")
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class TrainingDatasetManifest(Base):
    """训练数据集构建清单（WP1 / Spec §3.6.3）。

    只持久化聚合统计与 feature_schema JSON（本体版本 + 特征契约哈希 +
    规模 + 标签就绪度快照），不存行级数据与标签明文；created_by 由路由从
    登录身份写入，不信任请求体。
    """

    __tablename__ = "training_dataset_manifests"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task = Column(String(64), nullable=False, index=True)
    ontology_version = Column(String(16), nullable=False)
    feature_contract_hash = Column(String(80), nullable=False)
    dataset_version = Column(String(32), nullable=True)
    n_rows = Column(Integer, nullable=False, default=0)
    n_features = Column(Integer, nullable=False, default=0)
    n_certified_labels = Column(Integer, nullable=False, default=0)
    feature_schema = Column(Text, nullable=False)
    created_by = Column(String(64), nullable=False, default="")
    created_at = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)


class Concept(Base):
    """术语概念（P3 本体落库）：跨编码系统的最小语义单位。

    双时态（effective_time/obsolete_time）：可回答「某概念在 T 时刻的定义/
    映射」，版本化不再依赖代码常量。system = ICD-10 / LOINC / SNOMED / 自建。
    """

    __tablename__ = "concepts"

    id = Column(Integer, primary_key=True, index=True)
    system = Column(String(30), nullable=False, index=True)  # ICD-10/LOINC/SNOMED/自建
    code = Column(String(50), nullable=False, index=True)
    display = Column(String(200), nullable=False, index=True)  # 规范名（中文）
    definition = Column(String(500), default="")
    effective_time = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    obsolete_time = Column(DateTime, nullable=True)  # 废弃时刻（双时态）

    synonyms = relationship("ConceptSynonym", back_populates="concept")


class ConceptSynonym(Base):
    """术语同义词：同义词缺失会直接降低 Ask-数链意图命中率（ask.py 子串
    硬匹配升级为查表匹配的数据源）。"""

    __tablename__ = "concept_synonyms"

    id = Column(Integer, primary_key=True, index=True)
    concept_id = Column(Integer, ForeignKey("concepts.id"), nullable=False, index=True)
    synonym = Column(String(200), nullable=False, index=True)  # 同义词/简称/别名
    lang = Column(String(10), default="zh")
    type = Column(String(20), default="同义词")  # 同义词/简称/别名/历史名

    concept = relationship("Concept", back_populates="synonyms")


class ConceptRelationship(Base):
    """术语关系边（is-a / part-of / 诱发 / 禁忌等），本体的图骨架。

    双时态同 Concept；图查询（多跳/子图）由 P4 图存储承接，本表先承载
    存储与单跳查询。
    """

    __tablename__ = "concept_relationships"

    id = Column(Integer, primary_key=True, index=True)
    source_id = Column(Integer, ForeignKey("concepts.id"), nullable=False, index=True)
    target_id = Column(Integer, ForeignKey("concepts.id"), nullable=False, index=True)
    relationship_id = Column(String(40), nullable=False, index=True)  # is-a/part-of/...
    effective_time = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    obsolete_time = Column(DateTime, nullable=True)


class ConceptMap(Base):
    """术语映射（concept_map）：跨编码系统对齐（如 自建症状 ↔ LOINC/ICD）。"""

    __tablename__ = "concept_maps"

    id = Column(Integer, primary_key=True, index=True)
    source_concept_id = Column(Integer, ForeignKey("concepts.id"), nullable=False, index=True)
    target_concept_id = Column(Integer, ForeignKey("concepts.id"), nullable=False, index=True)
    map_type = Column(String(20), default="等价")  # 等价/宽到窄/窄到宽
    effective_time = Column(DateTime, default=lambda: datetime.now(UTC), nullable=False)
    obsolete_time = Column(DateTime, nullable=True)
