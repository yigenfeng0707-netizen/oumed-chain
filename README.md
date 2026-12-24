# 浙江电信·医疗数链平台

> 医疗数据要素可信流通平台 —— **第二届全球技术创新大赛 · AI+医疗专题赛（赛道二）** 参赛项目
> 让医疗数据「**可用不可见、可控可计量**」

## 项目定位

**1 个可信医疗数据底座 + N 个医疗 AI 应用生态**：

- **底座（真实现）**：CDM 本体层（对标 NHS Foundry Ontology）→ 三家异构医院源 schema 映射归一 → 联邦学习（数据不出院）→ 差分隐私 → 审计存证链 → Solution Exchange 质保分发 → 数据产品流通 → 监管合规
- **应用生态**：泛癌卫士（Oncoformer 泛癌预测，温附医 Cell 2026 模型）、影像卫士（医师在环）、脑电卫士、档案管家、政策参谋、权益管家等 9 个医疗智能体，作为数据产品的消费方与民生价值出口
- **分层决策栈**：智能体的决策不由一个大模型包办，而按频率与风险分层——**判别路由**（高频意图走毫秒级判别头，不进 LLM）× **Schema 参数**（意图与参数联合抽取）× **置信度分流**（低置信结论进人工复核队列）× **规则演化**（治理规则提案→金标回放→上线/淘汰），与 L1/L2/L3 回写分级同构。见 [docs/Agent分层决策升级计划.md](docs/Agent分层决策升级计划.md)

> 对标案例：NHS England × Palantir Foundry 联邦数据平台（FDP）——FDP 解决了「连接」，
> 本平台同时解决「连接」与「数据主权」（原始数据不出院）。见
> [docs/FDP对标升级改造计划.md](docs/FDP对标升级改造计划.md)（已全部交付）。

## 核心模块

```
backend/
├── app/services/ontology/     # ⭐ CDM 本体层（P0：对象/关系/映射/图谱/传播/Ask-数链）
│   ├── schema.py              #   31 个统一对象 + 属性权威来源（CI 硬校验）
│   ├── mapping.py             #   物理表→CDM 映射注册表（新表未登记→测试红）
│   ├── propagation.py         #   变更传播引擎（对标"场次取消→联动更新"，事件入存证链）
│   ├── router.py              #   判别式路由（System 1：TF-IDF 字符判别头 + 双阈值门控）
│   └── ask.py                 #   Ask-数链（LLM 经本体问答 + Schema 参数抽取，对标 Ask FDP）
├── app/services/federated/    # ⭐ 联邦学习引擎（自研，纯CPU）
│   ├── data_generator.py      #   3家真异构源 schema（列名/单位/编码互异）
│   ├── mappers.py             #   源 schema→CDM 映射器（无映射层无法联邦——负向测试背书）
│   └── engine.py              #   FedAvg + 差分隐私(DP-FedAvg) + 联邦统计
├── app/services/exchange_qa.py # ⭐ Solution Exchange 质保门（四规则+质保证书入存证链）
├── app/services/triage.py     # ⭐ 置信度分流（结论带 confidence，低置信进人工复核队列）
├── app/services/rule_evolution.py # ⭐ 治理规则演化（提案→金标回放→上线/淘汰，事件入存证链）
├── app/services/lighthouse.py #   标杆场景 KPI 看板（三场景四段式，口径公开）
├── app/services/evidence.py   #   证据透明（全部对外 KPI 口径/样本/局限/版本）
├── app/routers/federation.py  #   联邦任务API + 审计存证链(sha256串联)
├── app/services/orchestrator  # 多智能体编排（9个医疗Agent，回写分级 L1/L2/L3）
└── ...                        # 影像/脑电/档案/政策/报销等业务域
frontend/src/app/ontology/     # ⭐ CDM本体页（对象目录/患者图谱/变更传播/Ask-数链/回写分级/标杆场景）
frontend/src/app/hpcv/         # ⭐ HPCV 幽螺专病队列页（五源/门禁/双标一裁/泛癌消费）
frontend/src/app/federation/   #   联邦协作网络看板
```

## 快速启动（比赛现场轻量模式，无 Docker 依赖）

```bash
# 后端（端口 8100，本机 8000 被系统占用）
cd backend
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
set DEMO_OFFLINE=true && uvicorn app.main:app --port 8100

# 前端
cd frontend
pnpm install && pnpm dev   # .env.local 已指向 http://localhost:8100
```

## 实验基准（种子固定可复现，启动后 GET /api/federation/benchmark）

> P0-2 真异构源映射交付后更新（2026-12-04）：三家医院源 schema 互异
> （列名/单位/编码），经 CDM 映射层归一后联邦建模——数字与旧口径同量级，
> 「最弱医院获益最大」的公平性叙事更强。

| 方案 | 全局测试 AUC |
|------|-------------|
| 三甲医院本地模型 | 0.6911 |
| 县医院本地模型 | 0.6881 |
| 社区中心本地模型 | 0.6711 |
| **联邦学习 FedAvg** | **0.6914** |
| 联邦+轻噪声差分隐私（σ=0.01） | 0.6819 |
| 集中训练上界（现实不可行） | 0.6909 |

- 联邦模型 **追平/超过集中训练上界**（数据不出院即获得大池化效果）
- 逐院公平性：三家医院全部获益（A +0.005 / B +0.004 / C +0.045——最弱院获益最大）
- DP 提供"隐私-效用"分档权衡：轻噪声档损失 ~0.01 AUC，强噪声单调退化
- 负向测试：去掉 CDM 映射层，三家源 schema 无法直接联合（tests/test_cdm_mapping.py）

## Docker 一键部署（生产形态，WSL Ubuntu-D）

```bash
./scripts/wsl-stack.sh up    # postgres(5433) + redis + chromadb + 后端(8100) + 前端(3000)
```

## 大赛关键信息

- 报名截止 **9月20日** → 初筛 9月下旬 → 初赛 9月底 → 决赛 10月中旬（温州鹿城）
- 报名：https://v.wjx.cn/vm/r8ktpyx.aspx ｜ 咨询：汤老师 18314853376
- 核心团队（报名口径）：队长冯亦根（总体架构 / AI 研发 / 商务落地）+ 核心高管庞晓燕（邵逸夫医院工程师 · 医疗信息化）；其余为非核心团队成员

## 路线图

### 比赛阶段（已完成）

- [x] 联邦学习引擎 + 基准实验（可复现数字）
- [x] 平台底座（FastAPI + Next.js，含 9 医疗智能体生态）
- [x] 联邦协作看板页 + 审计存证链
- [x] AI 病历治理 Copilot（本地 Qwen / 云端 LLM 双模：结构化 + PHI 脱敏）
- [x] 数据产品目录 + 授权交易闭环（含收益分成）+ 监管看板
- [x] UCI 真实数据集复验（AUC 0.9091 追平集中训练上界）
- [x] 魔搭创空间云端部署 + 5 分钟保活 + 三段备用演示视频
- [x] 新 BP（赛道二叙事）+ 路演 PPT + 答辩 QA 预案 + 软著×3 材料
- [x] 正式参赛片重渲染（10/11）：AI 素材去"AI生成"水印 + 核心团队 2 人口径成员卡，4K60fps 4分38秒；1080p 10.9MB 提交版

### 落地阶段（进行中，见 `docs/生产化改造计划.md`）

- [x] **Agent 分层决策升级（2026-12-05 全部交付，见 [docs/Agent分层决策升级计划.md](docs/Agent分层决策升级计划.md)）**
  - 立论：判别模型管频率、Schema 生成管理解、冻结 LLM+记忆管风险、规则引擎管底线——与 L1/L2/L3 回写分级同构
  - [x] P0-1 判别式路由（2026-12-04 交付）：TF-IDF 字符判别头（8 类概率分布 + 双阈值门控），关键词未命中的改写问题直路由跳过 LLM——held-out Top-1 98.3% / 门控覆盖 90% / 单次预测 <10ms，12 项测试（语料 300 条固定 seed 可复现，高置信兜底类跳过 LLM 直达 NL2SQL）
  - [x] P0-2 Schema 参数抽取（2026-12-04 交付）：对标 Xing4.0「category+args」——三个查询参数化（患者姓名/交易状态/任务状态），规则层（枚举+中文别名+姓名匹配）→ LLM Schema 层增强；SQL 模板 {filters} 绑定 + 字符白名单防注入 + validate_sql 终审；评估集扩到 168 条四项加权（意图/参数/对象/回答）全 100%，15 项测试
  - [x] P1 置信度分流（2026-12-05 交付）：健康卫士规则预警 + 泛癌卫士结论逐条带 confidence（在场证据 0.90 / 时序模式 0.80 / 数据缺失 0.35 / 真模型按就诊序列支撑度与年龄推断偏差折算 / 队列基线 0.20——规则校准的启发式，**非临床验证的校准概率**），低于阈值（默认 0.60，可经规则表演化）进人工复核队列；结论类字段按 4 级加密存储（确定性加密结论键做幂等去重），医师/院管仅见本院患者；复核存证链 + `triage.reviewed` 传播事件链，复核为终态；分流只标注不拦截，结论照常下发；管理后台治理台可见队列并复核，26 项测试
  - [x] P2 治理规则演化（2026-12-05 交付）：质保门评估分线 / 4 级域清单 / 矛盾检测属性 / 分流阈值登记为可演化规则表——提案即自动跑金标集回放（准确率不降且误放行不增才准上线；金标不可用 fail-closed；上线前复验），劣化提案留痕为 rejected；上线 / 淘汰走传播事件链并处理存量影响（阈值上调后已自动通过的低置信结论回到队列、不再达标的在架应用标记复核）；无 active 版本回落代码默认值，存量质保门行为逐字不变；提案与上线分离（operator 提案、regulator 上线），34 项测试
  - [x] P3 材料联动（2026-12-05）：① README 项目定位段与核心模块树补「分层决策栈」表述并挂计划链接；② 证据透明页补 `ask_router` / `ask_params` / `triage` / `rule_evolution` 四项（口径/样本/局限公开）；③ 答辩 QA 未增补（赛事已结束，仓库内无答辩 QA 文档）；④ 软著联动已交付件七「数链医疗智能体决策治理系统 V1.0」全套材料（源代码 + 说明书 + 截图），并补齐《软著登记信息表（七件）》与[第二批目检清单](docs/软著申请/提交目检清单-第二批.md)；全量回归 855 passed / 1 skipped（M3 新增 62 项）
  - 对标：AgentJev（判别范式）/ 中国电信星辰 Xing4.0（Schema 统一协议，集团协同叙事）/ MICCAI SAGEAgent（成本感知+双重记忆）——证据强度声明见计划附言
- [x] **HPCV-GV1.0 专病数据集垂直集成（2026-12-08 交付，见 [docs/HPCV数链集成计划.md](docs/HPCV数链集成计划.md)）**
  - 立论：燎原课题第二组「幽门螺杆菌高质量数据集」作为平台首条专病数据链，走通全部既有机制——
    五源接入（方言真实异构）→ CDM 映射（10 表/7 对象/6 边，7 处登记 CI 硬校验）→ 主索引 R1-R4
    （合并日志+cohort.merged 传播链）→ 有效人份五条件 → S1-S5/E1-E5 规则预标 → 双标一裁
    （A 类/分歧/S4 经 triage 分流，复核=仲裁回写）→ G0-G5 门禁（证书入存证链）→ 一人一档
    k≥10 匿名导出 → 数据产品上架（授权服务费口径，只建不卖）→ 泛癌卫士胃癌风险分层消费
  - 可演化：dataset.gate_thresholds / dataset.anonymity_k 登记进规则演化（金标 v2，劣化即拒）
  - 金标对账：管线输出与课题演示逐列一致（1,200 居民 / Kappa 0.963 / 灰区闭环 93.02% /
    有效人份 96.17% / 门禁 16/16）；新增 42 项测试全绿
  - 真实数据接入 profile（2026-12-08 b1bf2bb）：医院 S0–S6 七表 method=3/4（血清/粪便）路径——
    R-S6 阳性转 A 类人工、灰区 S4 复检决策、根除=复查阴性；2001 例本地全链验证 15/16 门禁
    （G4 灰区闭环 0% 为诚实失败，需医院补复检）；「数据不出域」：真实 CSV 不入 git、不入部署包，
    路径由调用方传入，测试全用合成同构夹具（9 项）
  - 边界：演示数据（固定种子可复现）+ 真实接入 profile（本地验证）；五项口径裁决待医院 M1 确认；
    筛查运营/结算归翼能平台，数链不越位
- [x] **FDP 对标升级（2026-12-04 交付，见 [docs/FDP对标升级改造计划.md](docs/FDP对标升级改造计划.md)）**
  - P0 语义底座：CDM 本体层（22 对象/26 关系边/29 表映射 CI 硬校验）、真异构源映射（含负向测试）、变更传播引擎（事件入存证链）、Ask-数链（LLM 经本体问答 + 可解释面板）
  - P1 质保分发：Solution Exchange 四规则质量门（PHI 零残留/评估分数/数据分级/安全扫描）→ 质保证书入存证链 → 自动上架市场；一线自建通道 + [质保指南](docs/一线自建应用质保指南.md)；跨院采用/调用/评分统计
  - P2 回写分层与标杆场景：12 智能体 L1/L2/L3 分级登记（治理产物 L2 闭环：persist 直入正式资产）；三场景四段式 KPI 看板 + 测量脚本
  - P3 治理与证据：委托方治理台（审批/审计/报表一屏）；证据透明页（口径/样本/局限/版本 + NHS 案例引用声明）；「整合而非取代」接入清单（部署文档第 8 章）
- [ ] P0 安全合规：~~生产鉴权（JWT+RBAC）~~ ✅（双模鉴权 + 五角色 RBAC）；~~等保三级整改（代码侧）~~ ✅（审计留存 180 天归档 + 敏感字段 AES-256-GCM 存储加密 + 登录失败指数退避锁定 + SQLite 在线备份脚本 + 安全响应头/TLS 1.3 反代模板）；~~数据分类分级制度~~ ✅（[管理办法](docs/数据分类分级管理办法.md)：GB/T 39725×GB/T 43697 双框架 + 字段级台账 `app/data_classification.py` 42 表 100% 覆盖 CI 硬校验）；PIA 评估双审签署（外部）、等保测评初测（外部）；625 测试全绿
- [ ] P1 联邦真实部署：~~医院侧节点程序~~ ✅（[Node Agent 独立包](backend/node_agent/)：Docker 单容器 + 本地训练 + AES-GCM 参数加密上行 + 平台 Coordinator（FedAvg 聚合/节点鉴权/存证链），16 项测试全绿，[部署与抓包演练方案](docs/联邦节点部署与演练方案.md)）；~~节点认证与传输安全（mTLS/密钥轮换）~~ ✅（enc2 信封多版本密钥环 + [轮换脚本](backend/scripts/rotate_federation_key.py)（泄露后历史密文永久不可解）+ nginx mTLS 模板与证书一键签发，18 项安全测试含 socketpair 真实握手中间人拒绝验证）；~~断点续训与容错~~ ✅（恶意参数余弦检测 422 拒绝不落库 + 任务 pause/resume 断点续训（final_auc 与不间断一致）+ last_seen 存活可见性/任务 progress，6 项容错测试，[拔节点演练步骤](docs/联邦节点部署与演练方案.md)）；~~正式隐私预算核算~~ ✅（零依赖 RDP 矩会计 + 任务 result.privacy 形式化 (ε, δ) 报告，8 项测试含已知值对照与集成互验）；双机实操演练、内部安全评审待办
- [ ] P2 平台生产化：~~PostgreSQL 迁移~~ ✅（[Alembic 迁移体系](backend/migrations/)：baseline 全量表 + 连接串统一读 DATABASE_URL，SQLite 开发/PG 生产同一套脚本，迁移幂等与 metadata 一致性测试，docker PG16 实测 + 应用读写冒烟通过，`cd backend && python -m alembic upgrade head`）；监控告警（[deploy/monitoring](deploy/monitoring/)：Prometheus 抓取 + 告警规则 + Grafana 看板，compose `--profile monitoring`）；~~多租户~~ ✅（医院级租户隔离：hospitals 租户表 + users/nodes/jobs.hospital_id 归属（增量迁移 b7d2e8f4a1c9）+ token 签名 payload 绑定租户（向后兼容旧格式）+ 管理面租户守卫——hospital_admin 列表 scope 过滤/跨租户写 403/非本院任务 404 隐藏 + 医院租户 CRUD（超管）+ 计费计量日报 `tenant_usage_daily`（federated_jobs/node_updates 同事务 upsert）+ `/api/admin/tenants/usage` 报表，10 项测试覆盖"租户 A 无法访问租户 B 任何资源"与计量精确一致）；~~存证链外部锚定~~ ✅（[chain_anchor.py](backend/app/services/chain_anchor.py)：联邦+交易双链尖合并 → RFC 3161 可信时间戳（零依赖 DER 编码，freetsa.org 默认）+ [定时锚定调度器](backend/app/services/anchor_scheduler.py)（每日，TSA 不可达降级 offline 留痕可补锚）+ 管理端锚定/令牌查询与公开视图（不泄露令牌），12 项测试全绿；司法鉴定效力意见属外部待办）；~~LLM 服务生产化~~ ✅（[压测+生产化报告](docs/LLM并发压测报告.md)：全局并发限流 8 路覆盖主备/视觉通道（`LLM_MAX_CONCURRENCY`）+ Chroma ONNX 启动预热 + 病历结构化准确率评估集 200 条标注对照——实测 99.94%（验收 ≥95%），评估集生成器/评分模块/评测脚本可复现）；双机演练、等保测评、内部评审待办
- [ ] P3 商业化：计费对账、数据交易所挂牌、软著受理 + 专利
