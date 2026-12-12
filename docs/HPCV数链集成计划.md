# HPCV-GV1.0 × 医疗数链 · 专病数据集垂直集成计划

> 把「燎原计划」第二组课题 **HPCV-GV1.0（温州幽门螺杆菌队列数据集）** 作为医疗数链平台
> 首条专病数据集垂直链路接入：五源归集 → CDM 映射 → 主索引合并 → G0-G5 门禁 →
> 双标一裁 → 数据产品上架 → 泛癌卫士消费 → 全程存证。
> 课题材料：`D:\APPs\大数据燎原1207课题研究\课题大数据高价培训\第二组-幽门螺杆菌高质量数据集`。

## 立论

课题的十二字方法论「一主五源、三层六门、双标一裁」与平台已有机制逐条同构：
主索引合并 ↔ CDM 患者图谱与传播事件链；G0-G5 门禁 ↔ Solution Exchange 质保门 +
可演化规则；双标一裁 ↔ 置信度分流（triage）人工复核队列；授权台账 ↔ 数据授权对象；
分级脱敏 ↔ 数据分类分级字段级台账；数据集供给 ↔ 数据产品目录与交易闭环。
课题缺的是一个能点开的系统，平台缺一个真实医院标准背书的场景——本集成双向补齐。

## 四个架构决策

1. **五源 ≠ 联邦**：一主五源是多源归集（聚成一个数据集），走 CDM 映射 + 中心治理管线；
   不碰 federated engine（`_build_split` 硬编码三院切片）。联邦留给二期多院建模
   （中心医院+附一+附二，对齐课题二期外部验证叙事）。
2. **双标一裁 = triage 分流的专病实例**：A 类（病理阳性/E5/规则冲突/标注分歧）
   confidence 0.50 → 人工复核队列；B 类（灰区复检/多源不一致）0.70；C 类（规则高置信）
   0.95 直通。复核=仲裁，review_hash 链 + `triage.reviewed` 传播事件=仲裁留痕。
3. **五项口径裁决 = 规则演化引擎的用例**：灰区区间、Kappa 分层门槛、k≥10、
   有效人份双口径、复检时限登记为可演化规则，默认值=课题建议值，医院 M1 标准冻结会
   确认后走「提案→金标回放→上线」。金标=演示数据集 16/16 门禁结果+五类注入缺陷。
4. **消费=泛癌卫士队列视图，不加新智能体**：按医院标准 V1.1 风险评分框架对 HPCV
   队列做胃癌风险分层（engine=`hpcv_risk_score`，source=`hpcv_gv10`），高风险结论进
   triage 医师在环；不强行映射 Oncoformer 17 列 EHR 特征（语义不匹配，不造假）。

## 范围边界（明确不做）

- ❌ HPCV 联邦训练（五源归集≠联邦；engine 分发留给二期多院）
- ❌ 筛查运营/劳务结算业务系统（翼能平台的地盘，数链不越位）
- ❌ 内镜影像原始文件（课题本期明确不入集，仅结构化结论）
- ❌ 新增智能体（泛癌卫士消费即可）；✅ 真实数据接入 profile（2026-12-08 交付：S0–S6 七表
  method=3/4 路径 + 2001 例本地验证，真实 CSV 不入 git 不入部署包；全量建设待伦理批件+标准冻结）

## 数据与表设计

输入：`data/hpcv/raw/` 五源差异化 CSV（由 `scripts/generate_hpcv_sources.py` 按课题
demo 同种子（42）再生成——逻辑值与课题演示数据逐项一致，源侧列名/编码/键格式真实异构：
公卫中文列+证件哈希、E护士英文列+EN- 前缀、社区拼音列、设备裸读数、院内内镜文本）。
加工：ODS 贴源（不可变留存）→ DWD 主索引 R1-R4 + 有效人份五条件 + S1-S5/E1-E5 规则
预标 + 模拟双标一裁 → ADS 一人一档 `ads_hpcv_gv10`。

新表 10 张（objects 7 个：cohort_resident / screening_visit / endoscopy_exam /
eradication_treatment / referral_followup / cohort_label / hpcv_cohort）：

| 表 | 中文 | 粒度 | 映射 |
|---|---|---|---|
| hpcv_residents | 队列居民主索引 | 一人一行 | cohort_resident (primary) |
| hpcv_screening_visits | 筛查检测记录 | 一检一行 | screening_visit (primary) |
| hpcv_endoscopies | 内镜精查 | 一次一行 | endoscopy_exam (primary) |
| hpcv_treatments | 根除治疗 | 一次一行 | eradication_treatment (primary) |
| hpcv_follow_ups | 推流随访 | 一次一行 | referral_followup (primary) |
| hpcv_labels | 队列标注 | 一条一行 | cohort_label (primary) |
| hpcv_consents | 四项授权台账 | 一人四行 | cohort_resident (supporting) |
| hpcv_merge_log | 主索引合并日志 | 一合并一行 | cohort_resident (supporting) |
| hpcv_gate_runs | 门禁运行与证书 | 一批一行 | hpcv_cohort (supporting) |
| ads_hpcv_gv10 | 一人一档导出视图 | 一人一行 | hpcv_cohort (primary, derived) |

合规口径：测量值/内镜文本/标注结论按 4 级存储加密（EncryptedString/EncryptedText）；
ADS 导出视图为去标识+ k≥10 匿名后的 3 级受控数据（查询可用）；全表逐字段登记
`data_classification.py`（CI 硬校验强制 100% 覆盖）。

## 分期与验收（DoD）

- **P0 数据链路主干**：五源差异化数据 + 10 表 + 迁移 + 7 处登记 + 管线 + 门禁 + 种子
  + API。DoD：全链路可跑；数字与课题演示逐项一致（1,200 居民 / 24 条 R2 合并 /
  Kappa 0.963 / 灰区闭环 93.02% / 有效人份 96.17% / 门禁 16/16）；五类注入缺陷全部
  被门禁拦截（金标测试）。
- **P1 分流与合规**：triage 双标一裁分流、四项授权台账与撤回事件、k≥10 匿名导出、
  `cohort.merged`/`cohort.consent_withdrawn` 传播事件。DoD：A 类标注→pending→仲裁→
  存证链闭环；授权撤回有事件留痕（下一版本生效语义）。
- **P2 流通与消费**：数据产品上架（provider=温州市中心医院，授权服务费口径）+ 购买
  补写授权 + 泛癌卫士队列风险分层 + 前端 hpcv 页 + evidence 条目。DoD：一条命令从
  五源 CSV 跑到泛癌结论；前端可演示。
- **P3 规则演化与材料**：G0-G5 阈值注册进 rule_evolution（六处）+ 金标用例；README、
  课题汇报联动页、魔搭部署验证。DoD：劣化阈值提案被金标回放自动拒绝。

## 已知风险与硬编码断言

- `test_ontology.py` 映射数断言（32→42）、`test_marketplace.py` 种子产品数（5→6）
  必须同步；`test_ontology.py` patient 出边与 `test_writeback.py` 智能体计数因不新增
  patient 边/智能体而不动。
- `rule_evolution.load_golden` 对金标文件整体 fail-closed：P3 新增规则键必须同步
  `data/governance_rule_golden.json`，否则现有四类规则提案全部被拒。
- 课题侧五项口径裁决尚待医院 M1 确认：所有阈值先按课题建议值落地，证据页如实披露
  「模拟数据、口径待医院确认」。
