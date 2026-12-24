# 本体能力升级任务清单（TODO）

| 项目 | 内容 |
|---|---|
| 清单版本 | v1.1 |
| 状态 | 全部完成并上线（WP1–WP8 全部交付；线上无审核人模拟 certified 快照与术语同义词缺口已于 2026-12-24 二次复验收口；仅 T2.13 等 3 项明确不做的 P2 可选项保持未勾选） |
| 基线提交 | `4399718`（2026-12-18） |
| 依据方案 | `docs/本体升级方案.md`、`docs/本体升级决策记录.md` |
| 对应规格 | `docs/本体升级Spec.md`（v1.1） |
| 估算总量 | 约 22–30 人日（单人 4–5 周，两人并行约 2–2.5 周）；进度落后可经负责人书面批准降级为 12–16 人日 MVP（见 Spec §9 / 决策记录） |

> 使用说明：
> 1. 每完成一项把 `[ ]` 改为 `[x]`，并在“提交/备注”列记录 commit 短哈希与命令结果；
> 2. 一个工作包（WP）内按任务顺序做，WP 之间按下方依赖图推进；
> 3. 每个 commit 必须能独立通过现有 CI（backend tests + frontend build），中文 commit message；
> 4. 凡涉及“标准编码”“认证标签”一律遵守 Spec §1.3 非目标与 §9 已拍板决议：本轮不新增标准编码（仅既有 6 LOINC + 4 ICD-10，其余 `自建:`）、自由文本不标 `ICD-10:*`、不伪造 certified、`build_labels` 默认 `simulate_double=False`；
> 5. 权限相关测试必须在 `DEMO_MODE=false` 下验证 401/403/200（线上演示模式 `DEMO_MODE=true` 会放行角色守卫，不能作为“已鉴权”证据）。

---

## 0. 进度总览

| WP | 名称 | 优先级 | 估算 | 状态 | 关键产出 | 对应提交 | 备注 |
|---|---|---|---|---|---|---|---|
| WP1 | 本体契约可消费（对象详情/元信息/训练预览 API） | P0 | 3–4 人日 | ✅ 已完成 | `routers/ontology.py`、`training.py`（裁剪 T2 列）、`test_ontology_training_api.py` | `feat(本体): 对象契约元数据与训练预览接口` | 113 passed（HPCV 全套+本体+迁移+一致性）；`/preview` 本地库实测 n_ads_rows=1200/n_rows=0/n_certified=0；本地库已迁移至 `6f4a9c2e7b1d` |
| WP2 | 关系图补全（35 条）与邻接全覆盖 + 居民图加固 | P0 | 3–4 人日 | ✅ 已完成 | `relations.py`（7 新边/35 条）、`graph.py`（31 对象 resolver + 软关联 + resident_graph）、`routers/ontology.py`（居民图 403/401/429/审计/字段最小化）、`test_ontology_graph.py` | `feat(本体): 补全 HPCV 关系边与全对象邻接查询` | 102 passed（test_ontology + test_ontology_graph + test_ontology_training_api）；`tests/test_ontology.py tests/test_ontology_graph.py` 89 passed；本地库 `followup_endoscopy` 实测 245/245 命中；居民图 p95 < 500ms（夹具库实测）；T2.13 可选政策桥接本轮不做 |
| WP3 | 变更传播图驱动化与动作目录 | P0 | 3–4 人日 | ✅ 已完成 | `propagation.py`（EVENT_SOURCE_OBJECT 10 项、4 条 HPCV 规则 resolver、ACTION/动作目录、验链 report）、`routers/ontology.py`（`/actions`、`/events/verify`）、`test_ontology_propagation.py` | `feat(本体): 传播规则接入关系边并补 HPCV 事件` | 28 项新增测试 + 既有传播/冲突/分诊/规则演化/HPCV 集成共 118 passed；10 条规则 source_object 均规范 CDM 前缀（product→data_product、cohort→cohort_resident），动态 resolver 事件保持 `prefix:ref` 兼容 |
| WP4 | 术语与映射扩充、服务化（全自建 + 审核记录） | P1 | 4–5 人日 | ✅ 已完成 | `data/ontology/terminology_seed.json`（86 概念/293 同义词/76 关系/20 映射）、`coding_allowlist.json`、`docs/术语编码审核记录.md`（第 4 节 76 个自建术语逐条登记）、术语 API（search/concepts/maps/seed）、`test_ontology_terminology.py` | `feat(本体): 扩充受控词表并提供术语治理接口` | 56 passed（terminology + ontology + ontology_terminology）；本轮未新增标准编码（仅既有 6 LOINC + 4 ICD-10）；白名单外 SNOMED/ATC/未登记 LOINC·ICD 一律拒绝；外部审核人与内部审核人均占位待实名签署；`DEMO_MODE=false` 下 seed 401/403/200 + 审计留痕已验证 |
| WP5 | 契约门禁、版本化与训练清单持久化 | P1 | 3–4 人日 | ✅ 已完成 | `schema.py`（3.0/指纹/SYSTEM_COLUMNS/业务列映射）、`data/ontology/schema.lock.json`、`scripts/ontology_lock.py`、联邦两路由契约写入、`test_ontology_contracts.py` | `feat(本体): schema 3.0 列级契约映射与传播边口径修正` + `feat(本体): schema.lock.json 版本锁与 ontology_lock 校验脚本` + `feat(联邦): 任务创建持久化本体版本与特征契约哈希` + `test(本体): 新增契约门禁测试（列级/关系/术语/锁/任务）` | 19 项门禁全绿；相关套件 192 passed + 联邦 52 passed；迁移演练（副本 downgrade→upgrade 往返）hpcv_labels 1445/hpcv_residents 1200/hpcv_endoscopies 245 全保留；18 条无规则引用边改标 propagation=False 并说明 |
| WP6 | 标签防伪造、严格状态机与 ADS 单口径闭环 | **P0** | 3–4 人日 | ✅ 已完成（7.0–7.3 + T6.6 复验） | `pipeline.py`（`simulate_double=False`）、`routers/hpcv.py`（`/pipeline/run` 提权+审计）、状态机校验、`persist_pipeline` 保护、`test_hpcv_label_state.py` | `fix(HPCV): 堵住模拟认证漏洞并严格标签状态机` | 防伪造修复应尽早并行提交；HPCV 相关 76 passed（含新增 9 项），本地库 `hpcv_labels` 仍 1445 全 `prelabel` |
| WP7 | 前端 `/ontology` 分区呈现 | P1 | 3–4 人日 | ✅ 已完成（T7.1–T7.15） | `frontend/src/app/ontology/`、`api.ts` | `feat(前端): 本体页升级为契约/图谱/训练/术语/传播分区` | |
| WP8 | 文档、验收与上线 | P1 | 1–2 人日 | ✅ 已完成（T8.1–T8.7；线上库数据态差异已于 12/24 对账闭环） | `docs/本体升级验收报告.md`、线上复验记录 | `docs(本体): 补充升级验收报告与线上复验记录` | 二次复验：三任务 preview `n_rows=0 / n_certified_labels=0`，`q=胃痛` 命中 1 条 |

---

## 1. 开工前准备（DoR，全部完成才开始 WP1）

- [x] **T0.1** 确认工作区干净：`git status --short` 为空（`docs/本体升级方案.md`、`docs/本体升级Spec.md`、`docs/本体升级TODO.md`、`docs/本体升级决策记录.md` 先合入或随首个提交提交）。
- [x] **T0.2** 通读 `docs/本体升级方案.md`、`docs/本体升级Spec.md` 与 `docs/本体升级决策记录.md`，确认 §9 六项决议为已拍板口径（S1–S5 分歧裁定已写入，无需再等负责人回复；若业务方书面变更，先改 Spec/决策记录再实施）。
- [x] **T0.3** 确认本地回归基线：在 `backend/` 执行 `python -m pytest tests/test_ontology.py tests/test_hpcv_training.py tests/test_schema_consistency.py -q --no-cov` 全绿（应为既有通过态）。
- [x] **T0.4** 备份本地演示库：复制 `backend/yibao.db` 到 `backend/backups/yibao_pre_ontology_v3.db`，供 WP5 迁移演练/回滚使用（备份不进 git）。
- [x] **T0.5** 确认 `backend/.env` 可用且未被 git 跟踪（含天翼 LLM key；不打印、不提交）。
- [x] **T0.6** 确认术语编码口径：本轮**不新增任何标准编码**，标准概念冻结为既有 6 LOINC（`OBSERVATION_LOINC` 直接作为映射源数据）+ 4 ICD-10；新增概念全部 `自建:`；`data/ontology/coding_allowlist.json` 与 `docs/术语编码审核记录.md` 先落盘（标准码审核人占位如实标注，不得冒充实名校定）。
- [x] **T0.7** 确认本地代码事实用于实现对齐：`hpcv_screening_visits` 无 `referral_no`/就诊日期列；`hpcv_follow_ups.referral_no ↔ hpcv_endoscopies.referral_no` 实测 245/245 命中；`triage_items` 仅 5 条 `health_alert` 无 HPCV 项；`hpcv_consents` 的 `datause`/`followup` 各 9 人未授权（用于 403/过滤测试）；`HpcvResident` 无 `hospital_id/user_id` 租户列。
- [x] **T0.8** 建立 `DEMO_MODE=false` 权限测试夹具（`conftest.py` 或 `monkeypatch settings.DEMO_MODE`），确保后续 401/403 测试真实有效。

---

## 2. WP1 本体契约可消费（P0）

目标与 DoD 见 Spec §3.1、§4.1–§4.3、§8.1。对应方案 WP1。

### 2.1 训练构建器（`backend/app/services/hpcv/training.py`）

- [x] **T1.1** 新增 `label_status_counts` 计算：`build_training_dataset` 返回新增 `label_status_counts: dict[str, int]`（按传入 labels 的 `status` 计数；`labels is None` 时返回 `{}`，不改动 `n_certified_labels` 口径）。
- [x] **T1.2** 新增 `feature_contract_hash(task)` 计算（Spec §3.2 规则：对 `{"task", "feature_schema"}` 规范化 JSON 后 sha256，`feature_schema` 字段固定为 `name/time_point/role/unit/value_domain/term`；返回 `"sha256:..."`）；`build_training_dataset` 返回值新增 `feature_schema` 与该字段。
- [x] **T1.3** 新增 `load_ads_frame(db, task)`：从 `HpcvCohortRecord` 读取与任务相关的列并构造与现有测试 fixture 对齐的 DataFrame（`resident_id` 由 `id` 映射；**按 `task.feature_time_points` 裁剪 T2 列**如 `treatment_history`/`endoscopy_flag`/`pathology_flag`，返回 `(df, excluded_t2_columns)`）；**不得改动** `build_training_dataset` 对混排 T2 直接抛 `TrainingLeakageError` 的严格语义。
- [x] **T1.4** 新增 `load_labels_frame(db)`：读取 `HpcvLabel` 的 `resident_id,label_type,label_value,status`（仅服务内部使用，不返回行级明文）；`n_rows` 为可训练行数（仅 `status=="certified"` 可入训练集；全 prelabel 时 `n_rows=0`，`n_ads_rows=1200` 为 ADS 全量）。
- [x] **T1.5** 新增 `build_training_dataset_from_db(session, task)`：组合 T1.3/T1.4 调用 `build_training_dataset`；任务未知抛 `KeyError`/`ValueError` 由路由转 404。
- [x] **T1.6** 新增 `create_manifest(db, task, dataset, created_by, dataset_version=None)`：写入 `TrainingDatasetManifest`（表在 WP5 迁移落地；若先做 WP1，模型/迁移可随 T5.1 先合入或本任务与 WP5 同步）并返回 ORM 行；只写聚合与 `feature_schema` JSON，不写行级数据；`created_by` 由路由从登录身份传入，**不信请求体**。
- [x] **T1.7** 补/改测试：`tests/test_hpcv_training.py` 增加 `label_status_counts`、`feature_contract_hash` 稳定性与变更敏感性、`load_ads_frame` 裁剪 T2 后不 500 且原 `TrainingLeakageError` 测试仍通过的断言；既有防泄漏/白名单/空 certified 测试保持不变且全绿。

### 2.2 路由（`backend/app/routers/ontology.py`）

- [x] **T1.8** 扩展 `GET /api/ontology/objects/{object_key}`：属性新增返回 `time_point/role/unit/value_domain/term`；顶层新增 `schema_version`；`relations_out/relations_in` 条目补充 `resolver_type/dynamic`（若 WP2 字段尚未合并，可先按现有字段返回，不破坏兼容）。
- [x] **T1.9** 新增 `GET /api/ontology/meta`：返回 `{schema_version, fingerprint, counts:{objects,attributes,relations}, changelog}`；`schema_fingerprint()` 可先在 WP1 实现（与 T1.2 的同源函数一并落在 `schema.py`），待 WP2/WP4 定义稳定后由 WP5 重新计算并写入 `schema.lock.json`。
- [x] **T1.10** 新增 `GET /api/ontology/training/tasks`：登录会话可读，返回 `{ontology_version, tasks:[...]}`（字段见 Spec §4.3.1；`TASKS` 从 `services/hpcv/training.py` 上移到 `services/ontology/schema.py`，`training.py` 保留兼容导出）。
- [x] **T1.11** 新增 `GET /api/ontology/training/tasks/{task}/preview`：`require_roles("doctor","regulator","operator","hospital_admin")`；未知任务 404 `detail="未知训练任务：{task}"`；返回 Spec §4.3.2 聚合字段（含 `n_ads_rows`/`n_rows=0`/`excluded_t2_columns`），严禁返回 `X`/`y` 行数据、`resident_id` 列表或标签明文；加响应体量上限/短缓存/限流，防重复构建拖慢服务。
- [x] **T1.12** 新增 `POST /api/ontology/training/manifests` 与 `GET /api/ontology/training/manifests?task=&limit=`：**读/写均为 `require_roles("doctor","regulator","operator","hospital_admin")`**（读同样受限，禁止仅登录可读）；`created_by` 服务端取登录身份；写操作限流；`limit` 默认 20、范围 1–100；列表按 `created_at desc, id desc`。
- [x] **T1.13** 补充 OpenAPI/错误语义检查：404/403 均返回中文 `detail`，与 Spec §4.0 一致；权限测试在 `DEMO_MODE=false` 下验证。

### 2.3 测试（新增 `tests/test_ontology_training_api.py`）

- [x] **T1.14** 契约字段测试：`GET /api/ontology/objects/cohort_label` 返回 `status` 属性含 `role/value_domain/description` 且顶层含 `schema_version`；`observation.name` 为 `LOINC:*`，`encounter.diagnosis`/`condition.description` 的 `term` 为空串。
- [x] **T1.15** `meta` 测试：`schema_version == SCHEMA_VERSION`（本轮最终为 `3.0`）、指纹以 `sha256:` 开头、计数正确（`relations==35`）。
- [x] **T1.16** `training/tasks` 返回 3 个任务；未知任务 preview 404；`DEMO_MODE=false` 下普通 member / 无会话 401/403。
- [x] **T1.17** preview 在测试 fixture 含 `certified` 时 `n_certified_labels>0`、无 `certified` 时如实为 0 且 `label_gap` 含 `prelabel`、`n_rows==0`；T0/T1 任务返回 `excluded_t2_columns` 含 T2 列且不 500；响应 JSON 递归检查不含行级字段（如 `resident_id` 列表、`label_value`、`X`、`y`）。
- [x] **T1.18** `feature_contract_hash` 同 schema 两次一致、改动字段即变化；manifest 写入/列表/四角色（含读）权限/`created_by` 取登录身份（伪造 body 无效）/限流测试通过。
- [x] **T1.19** 运行：`python -m pytest tests/test_ontology.py tests/test_hpcv_training.py tests/test_ontology_training_api.py -q --no-cov` 全绿。

### 2.4 WP1 完成检查

- [x] **T1.20** 更新本清单勾选与总览状态；中文 commit 提交；本地全量测试无回归（至少改动相关套件全绿）。

---

## 3. WP2 关系图补全与邻接查询全覆盖（P0）

目标与 DoD 见 Spec §3.3、§4.4、§5.1、§8.1。对应方案 WP2。

### 3.1 关系定义（`backend/app/services/ontology/relations.py`）

- [x] **T2.1** 扩展 `CDMRelation` 字段：`resolver_type: str = "fk"`、`dynamic: bool = False`、`propagation: bool = True`（保留 `soft` 等既有字段；不破坏已有构造调用）。
- [x] **T2.2** 新增 **7 条**关系边（28 → **35**，逐条对齐 Spec §3.3 表格；原计划中 `screening_endoscopy`/`screening_followup`/`treatment_retest_screening`/`condition_term`/`medication_term` 因代码无真实桥键/未核定编码已删除，**不得**再加入）：
  - [x] `followup_endoscopy`（`referral_followup → endoscopy_exam`，soft，`referral_no`，实测 245/245 命中）
  - [x] `endoscopy_label`（`endoscopy_exam → cohort_label`，soft，`resident_id` + `label_type=="内镜分级"`）
  - [x] `cohort_label_ads`（`cohort_label → hpcv_cohort`，fk，`cohort_label.resident_id == hpcv_cohort.id` 逻辑外键）
  - [x] `patient_governed_record`（`patient → governed_record`，soft，`governed_records.user_id` 归一化）
  - [x] `product_exchange_app`（`data_product → exchange_app`，soft，`exchange_applications.product_id` 无物理 FK）
  - [x] `observation_term`（`observation → terminology`，soft、`propagation=False`，仅 `OBSERVATION_LOINC` 6 项）
  - [x] `propagation_event_source`（`propagation_event → *`，dynamic，`target="*"`）
- [x] **T2.3** 新增 `ISOLATED_EXEMPT: dict[str, str]`（默认空，若确有无关联对象则写明原因）与 `NEIGHBOR_UNSUPPORTED: dict[str, str]`（默认空）；导出给测试使用。
- [x] **T2.4** 检查对象连通性：除 `propagation_event`（动态边）外，31 个对象全部有入边或出边；`terminology`、`exchange_app`、`governed_record` 由 T2.2 消除孤立。
- [x] **T2.4b** 更新 `tests/test_ontology.py::test_relations_reference_defined_objects`：对 `dynamic=True` 或 `target=="*"` 的动态边跳过 `target in CDM_OBJECTS` 断言，非动态边仍严格校验；断言 `len(CDM_RELATIONS) == 35`（或在 WP5 门禁中断言）且不存在已删除的 5 个 key。

### 3.2 图解析（`backend/app/services/ontology/graph.py`）

- [x] **T2.5** 重构 `neighbors` 为 `NEIGHBOR_RESOLVERS` 注册表分派；返回新增 `supported: bool`、`notes: list[str]`、`reason: str`（原 `nodes/edges/counts/relations_used` 字段与结构保持不变）；`supported=false` **仅表示未实现**（固定中文 `reason`），已实现但无关联返回 `supported=true`、`nodes=[]`、`notes` 说明。
- [x] **T2.6** 未注册对象兜底：`supported=false`、`reason="邻接解析尚未实现"`、空 nodes/edges（保留兜底能力；本轮 CI 目标为无未注册对象）。
- [x] **T2.7** 实现/补齐以下对象 resolver（逐项对齐 Spec §4.4.1 表格）：
  - [x] `hospital`（`hospital_encounter` 软关联、`hospital_node`、`hospital_job`）
  - [x] `encounter`（回指 patient + `encounter_condition`）
  - [x] `condition` / `medication`（仅回指患者/就诊，`notes` 说明未建术语绑定，不产生 `*_term` 边）
  - [x] `observation`（回指患者/就诊 + `observation_term`，仅 6 项 LOINC 映射）
  - [x] 9 类患者归属对象（沿用现有 `_OWNER_MODELS` 回指 + 新边，如 `archive_record`/`archive_document` 保持现有边）
  - [x] `policy`（`eeg_policy`、`imaging_policy` soft；按 `policy_link_count` 留痕，无实例返回空 + notes；不建临床边）
  - [x] `data_product`（`product_transaction` 下游 + `product_exchange_app`）
  - [x] `transaction`（`product_transaction` 入 + `transaction_payment` 出）
  - [x] `payment_order`（`transaction_payment` 回指）
  - [x] `federation_job`（`hospital_job` + 经 `distributed_job_updates` 的 `node_job`）
  - [x] `federated_node`（`hospital_node` 回指 + `node_job`）
  - [x] `propagation_event`（动态边解析 `source_object` 到目标对象节点）
  - [x] `exchange_app`（`product_exchange_app` 回指产品）
  - [x] `governed_record`（`patient_governed_record` 回指患者）
  - [x] `terminology`（仅经 `observation_term` 返回 observation 或明确 notes 说明）
  - [x] `cohort_resident`（6 条出边全展开；可选 `?types=` 过滤；上限 50）
  - [x] `screening_visit`（仅回指居民 + `cohort_resident_screening_visit`；`notes` 说明无 `referral_no`/日期桥键）
  - [x] `endoscopy_exam`（回指居民 + `followup_endoscopy` 入边 + `endoscopy_label`）
  - [x] `cohort_label`（回指居民 + `endoscopy_label` 入边 + `cohort_label_ads`）
  - [x] `eradication_treatment`（仅回指居民 + `cohort_resident_treatment` 入边；不连筛查）
  - [x] `referral_followup`（回指居民 + `followup_endoscopy` 出边）
  - [x] `hpcv_cohort`（`cohort_resident_cohort` 入边 + `cohort_label_ads` 入边）
  - [x] `patient`（委托现有 `patient_graph` 不变）
- [x] **T2.8** 实现去重与悬空边约束：节点按 id 去重、边按 `(source,target,relation)` 去重、只保留两端都在本次 nodes 中的边；每类节点上限沿用 `MAX_NODES_PER_TYPE=50`。
- [x] **T2.9** 实现软关联匹配规则（Spec §5.1）：`followup_endoscopy` 要求 `referral_no` 非空且两端均匹配；`endoscopy_label` 按 `resident_id` + `label_type=="内镜分级"`；`patient_governed_record` 对 `user_id` 归一化；`product_exchange_app` 按 `product_id`；`observation_term` 仅匹配 `OBSERVATION_LOINC` 6 项且 `propagation=False`。所有软边空结果 `supported=true` + `notes` 说明口径。
- [x] **T2.10** 新增 `resident_graph(db, resident_id)`：复用同一组装逻辑（只读；节点 7 类 + 仅基于真实桥键的边，仅保留两端在节点集内的边；居民不存在返回 `None` 由路由转 404）；**安全加固**：`hpcv_consents.datause` 未授权返回 403 信号、`followup` 未授权不返随访节点、成功读取审计（无 PHI）、30 次/分限流（429）、字段最小化（不返 age/gender/community/district/诊断病理原文/`label_value` 明文，`cohort_label` 仅类型+状态，`summary` 通用文案）。

### 3.3 路由（`backend/app/routers/ontology.py`）

- [x] **T2.11** `GET /api/ontology/objects/{object_key}/neighbors/{ref}`：响应新增 `supported/notes/reason`；对象不存在 404 保持；权限保持 `require_roles("doctor","regulator","operator","hospital_admin")`。
- [x] **T2.12** 新增 `GET /api/ontology/residents/{resident_id}/graph`：权限**仅 `require_roles("doctor","regulator","hospital_admin")`（不含 `operator`）**；居民不存在 404；`datause` 未授权 403；`followup` 未授权过滤随访节点；成功读取先写审计（无 PHI）再返回；超 30 次/分返回 429；响应结构与 neighbors 一致且字段最小化；`DEMO_MODE=false` 下验证 401/403/200。
- [ ] **T2.13** 可选（P2 延伸，**不纳入 DoD**，时间紧直接不做；本轮按决议不做）：政策只读桥接——将 `data/policy_knowledge.json` 12 篇演示政策元数据入 `policy_documents`（标 `provenance=demo_kb`，可同 WP5 revision 加 nullable `kb_id`），不建临床边、不写患者匹配、不冒充权威原文；时间允许时独立小提交。

### 3.4 测试（新增 `tests/test_ontology_graph.py`，扩展 `tests/test_ontology.py`）

- [x] **T2.14** 关系完整性/连通性测试：key 唯一、非动态边端点在 `CDM_OBJECTS`（`dynamic=True`/`target=="*"` 跳过）、总数 35、每个对象有边或在 `ISOLATED_EXEMPT`、每条非动态边有 resolver 或列入 `NEIGHBOR_UNSUPPORTED`；断言当前两者均为空（或按实际豁免表断言）；`observation_term` 标 `propagation=False`。
- [x] **T2.15** 参数化 neighbors 测试：对全部对象调用，断言响应含 `supported/reason/notes` 且注册对象 `supported=true`；HPCV 用夹具数据（含 `referral_no`）验证多跳路径：`cohort_resident → referral_followup → endoscopy_exam → cohort_label → hpcv_cohort` 经 `followup_endoscopy`/`endoscopy_label`/`cohort_label_ads` 存在，且 `followup_endoscopy` 在本地库 245/245 命中。
- [x] **T2.16** 无实例/空关联：返回 `supported=true`、`nodes=[]`、`notes` 有说明（不得伪装为不支持）；`terminology` 返回 `observation_term` 绑定说明。
- [x] **T2.17** `resident_graph` 测试：200/404/403（含 `operator` 403、`datause` 未授权 403）、`followup` 未授权无随访节点、成功读取审计落库、30 次/分 429、字段最小化断言（无年龄/性别/社区/区县/诊断病理原文/`label_value`）、节点/边去重、只保留两端在节点集内的边；打印耗时基准（演示库下 p95 < 500ms，测试可放宽阈值但需打印）。
- [x] **T2.18** 旧测试兼容：现有 `patient_graph`/neighbors 断言不回归；邻接旧响应结构（`nodes/edges/counts/relations_used` 字段与类型）快照测试。

### 3.5 WP2 完成检查

- [x] **T2.19** 更新清单；提交；运行 `python -m pytest tests/test_ontology.py tests/test_ontology_graph.py -q --no-cov` 全绿。

---

## 4. WP3 变更传播图驱动化与动作目录（P0）

目标与 DoD 见 Spec §4.6、§5.2、§5.3、§8.1。对应方案 WP3。

### 4.1 传播定义与引擎（`backend/app/services/ontology/propagation.py`）

- [x] **T3.1** 新增 `EVENT_SOURCE_OBJECT: dict[str, str]`（10 项，逐项对齐 Spec §5.2）：`encounter.cancelled→encounter`、`patient.transferred→patient`、`authorization.revoked→authorization`、`product.delisted→data_product`、`cohort.merged→cohort_resident`、`cohort.consent_withdrawn→cohort_resident`、`screening.positive→screening_visit`、`endoscopy.graded→endoscopy_exam`、`label.certified→cohort_label`、`treatment.completed→eradication_treatment`。
- [x] **T3.2** `execute_event` 改用 `EVENT_SOURCE_OBJECT` 为**目录规则事件**生成 `source_object=f"{canonical_key}:{source_ref}"`；写入前断言 key ∈ `CDM_OBJECTS`；修正旧的 `product:`/`cohort:` 前缀不一致（读取旧事件不报错，新目录事件一律规范）；**动态注册 resolver 的事件**（`conflict.adjudicated`、`triage.reviewed`、`rule.activated|retired|rejected` 及历史 `conflict:` 前缀事件）沿用既有 `prefix:ref` 逻辑，不强制前缀 ∈ `CDM_OBJECTS`（可标 `source_cdm=false`），避免打断既有业务。
- [x] **T3.3** 扩展 `PropagationRule`：新增 `relations: tuple[str, ...]`、`actions: tuple[str, ...]`；补齐现有 6 条规则的 `relations/actions` 声明（Spec §5.2 表格 1–6；规则 7–10 按实际修正）。
- [x] **T3.4** 新增 4 条 HPCV 规则及 resolver（Spec §5.2 表格 7–10，**已按真实桥键修正**）：
  - [x] `screening.positive`：查 `screening_visit` 阳性 → 经 `cohort_resident_screening_visit` 对所属居民 `flag_review`/`notify`（无 `referral_no`/日期桥键，不直接圈内镜/随访，note 说明）
  - [x] `endoscopy.graded`：查 `endoscopy_exam` → 经 `endoscopy_label` 标记 `cohort_label` 待复核/待认证、经 `followup_endoscopy` 对存在的 `referral_followup` 标记复核
  - [x] `label.certified`：查 `cohort_label` → 经 `cohort_label_ads` 标记 `hpcv_cohort` 同步导出复核、经 `cohort_resident_label` 通知居民、经 `endoscopy_label` 通知关联内镜
  - [x] `treatment.completed`：查 `eradication_treatment` → 经 `cohort_resident_treatment` 通知/标记居民（不直接圈筛查记录，note 说明）
  - 约束：新规则 actions 仅 `flag_review`/`notify`；源对象不存在返回 None → 路由 404 且不写事件；规则 `relations` 不得引用已删除的 5 个 key。
- [x] **T3.5** 新增动作目录 `ACTIONS: list[ActionSpec]`（`update/flag_review/notify`，含 `label/description/requires_review`）；`applied` 语义与 Spec §5.3 对齐。
- [x] **T3.6** `rules_catalog()`（或现有规则列表函数）返回每条规则的 `label/description/relations/actions`；`resolve`/dry-run 不写库（新增 `apply: bool = False` 或等价机制，保证 `resolve()` 零写入）。
- [x] **T3.7** 验链改造：排序键统一为 `(seq if seq is not None else -1, created_at, id)`（无 `seq` 旧事件排前，避免把 `seq=1` 排后误报断链）；**保留 `verify_chain(events) -> bool` 原签名与返回类型**（现有测试断言 `is True` 不破坏）；新增 `verify_chain_report(events) -> dict` 返回 `{valid, count, broken_at}`（`broken_at` 为断裂处事件 id，首条不匹配则第一条 id）。

### 4.2 路由（`backend/app/routers/ontology.py`）

- [x] **T3.8** 扩展 `GET /api/ontology/propagation/rules`：每条新增 `relations/actions`（现有字段不变）。
- [x] **T3.9** 新增 `GET /api/ontology/actions`：返回 `{"actions":[...]}`（登录会话）。
- [x] **T3.10** 新增 `GET /api/ontology/propagation/events/verify`：调 `verify_chain_report` 返回 `{valid,count,broken_at}`；权限登录会话。
- [x] **T3.11** `POST /api/ontology/propagation/events` 行为校验：未知事件/源对象不存在/受影响为空 → 404；成功响应保留 `source_object` 为规范 `object:ref`；动态注册事件仍可执行。

### 4.3 测试（新增 `tests/test_ontology_propagation.py`）

- [x] **T3.12** 规则目录测试：≥10 条；10 条目录规则 `source_object ∈ CDM_OBJECTS`；`relations` 全部存在于 `CDM_RELATIONS`（不得含已删除边）；非空时至少一条边与 `source_object` 直接相连；`actions ⊆ ACTIONS`。
- [x] **T3.13** `EVENT_SOURCE_OBJECT` 覆盖全部目录规则 event_type；目录规则 `execute_event` 产出的 `source_object` 前缀全部为合法 CDM key（特别断言 `product.delisted → data_product:`、`cohort.* → cohort_resident:`）；动态 resolver 事件（`conflict.adjudicated`/`triage.reviewed`/`rule.*` 及历史 `conflict:`）仍可执行且不因 CDM 校验失败。
- [x] **T3.14** dry-run 零写入：`resolve`/规则预演前后事件表行数、业务表不变。
- [x] **T3.15** 4 条 HPCV 新规则各一个夹具用例：源对象存在 → 受影响非空 → `execute_event` 入链 → `verify` 通过；源对象不存在 → None/404 且不写事件。
- [x] **T3.16** 验链测试：正常链 `valid=true`；篡改 `event_hash`/`prev_hash`/删中间事件后 `valid=false` 且 `broken_at` 指向正确；同 `created_at` 场景按 `seq` 排序不误判；含无 `seq` 旧事件与 `seq=1` 混排不误报；`verify_chain()` 仍返回 bool。
- [x] **T3.17** 既有传播测试不回归；运行 `python -m pytest tests/test_ontology_propagation.py -q --no-cov` 全绿。

### 4.4 WP3 完成检查

- [x] **T3.18** 更新清单；提交；相关套件全绿。

---

## 5. WP4 术语与映射扩充、服务化（P1）

目标与 DoD 见 Spec §3.4、§4.5、§5.5、§8.1。对应方案 WP4。

### 5.1 种子数据（`data/ontology/terminology_seed.json`，新）

- [x] **T4.0** 先落盘 `data/ontology/coding_allowlist.json`（仅既有 6 LOINC：`8480-6/39156-5/4548-4/2160-0/2951-2/718-7` + 4 ICD-10：`C16/C16.0/K25/K29`，含审核人/来源/日期字段，审核人占位如实标注）与 `docs/术语编码审核记录.md`（逐条登记编码、标准版本、核对来源、审核人实名与资质、日期；含 6 LOINC 单位/标本说明）。
- [x] **T4.1** 新建种子 JSON（UTF-8，结构见 Spec §3.4）；`terminology.py` 启动优先读文件：**文件缺失/损坏**回退 `_BUILTIN_SEED` 并中文日志告警（不阻塞启动）；**文件可解析但引用缺失**抛明确错误（不静默跳过）。
- [x] **T4.2** 扩充概念至 ≥60（**新增 ≥46 个全部 `system="自建"`，不新增任何标准码、不引入 SNOMED/ATC/药品标准码**；按 Spec §3.4 数量目标）：
  - [x] 标准概念冻结：仅既有 6 LOINC + 4 ICD-10（不扩充）
  - [x] 自建：症状扩充（上腹痛/腹胀/反酸/恶心/消瘦/贫血/黑便/吞咽困难等）、内镜分级 E1–E5、木村-竹本分型 C1–C3/O1–O3、HP 检测方法（C13/C14/血清学/病理等）、推流随访状态与复检结果、治疗方案类别（自建描述，不标 ATC）
  - [x] 数量兜底（本轮未启用降级，实际 86/293/76/20 均高于目标）：审核/工时不足须经负责人书面批准方可按 ≥35/80/8/8 验收，禁止凑数
- [x] **T4.3** 同义词 ≥150（口语、简称、英文缩写、历史名）；每条含 `text/lang/type`，挂在自建概念下。
- [x] **T4.4** 关系种子 ≥25（`is-a`、`part-of`、`禁忌`、`诱发`、`检查对应` 等，以自建概念层级为主，可引用既有 10 个标准概念作锚；source/target 必须为同批或库内概念 `(system,code)`；禁止虚构标准码间关系）。
- [x] **T4.5** 映射种子 ≥15；其中必须包含 `OBSERVATION_LOINC` 6 项自建特征名→LOINC（`systolic_bp→8480-6`、`bmi→39156-5`、`hba1c→4548-4`、`creatinine→2160-0`、`sodium→2951-2`、`hemoglobin→718-7`），其余映射端点限定为既有 10 个标准概念与自建概念（如自建症状→既有 ICD-10、内镜分级→自建标准概念），不得映射到未核定编码。

### 5.2 服务层（`backend/app/services/ontology/terminology.py`）

- [x] **T4.6** 种子加载/校验：按幂等键 `(system,code)`、`(concept_id,synonym,lang,type)`、`(source_id,target_id,relationship_id)`、`(source_id,target_id,map_type)` 写入；引用完整性校验失败报具体条目（不静默跳过）；**白名单校验**：任何 `system` 不在 `{LOINC, ICD-10, 自建}` 或 code 不在 `coding_allowlist.json` 的标准码一律抛明确错误；双时态字段写入 `effective_time=now(UTC)`、`obsolete_time=NULL`。
- [x] **T4.7** 种子加载返回统计 `created/skipped/synonyms_*/relationships_*/maps_*`（供 API 返回与日志）。
- [x] **T4.8** `invalidate_synonym_cache()`；`synonym_expansion(message, db)` 追加同义词 + `concept_maps` 本地别名对应规范名；表空/异常零副作用。
- [x] **T4.9** `resolve_term` 支持 `SYSTEM:CODE` 精确查询；`search_concepts(db, q, system, limit)` 实现 Spec §5.5.4 排序/去重/大小写不敏感；`get_concept_detail` 组装同义词/出/入关系/出/入映射（可含审核元数据）。
- [x] **T4.10** 检查 `main.py` 启动：`seed_terminology` 与 `init_db` **分两个 try/except**（术语加载失败只告警不阻塞启动）；新种子加载后调用 `invalidate_synonym_cache()`（如异步启动中尚未调用则补）。

### 5.3 路由（`backend/app/routers/ontology.py` 或新增 `ontology_terminology.py` 并注册到 `main.py`）

- [x] **T4.11** `GET /api/ontology/terminology/search?q=&system=&limit=`：`q` 必填且 `len(q.strip())>=1`（否则 422）、`limit` 默认 20 最大 100；返回 `{total, items:[...]}`（Spec §4.5.1）。
- [x] **T4.12** `GET /api/ontology/terminology/concepts/{concept_id}`：不存在 404；返回 Spec §4.5.2 全部字段。
- [x] **T4.13** `GET /api/ontology/terminology/maps?source=&target=`：`source/target` 可选 `SYSTEM:CODE`，非法 422；返回 `{items:[...]}`。
- [x] **T4.14** `POST /api/ontology/terminology/seed`：`require_roles("operator","regulator")`；幂等重载，返回统计；写后清缓存；`DEMO_MODE=false` 下越权 403。
- [x] **T4.15** 写操作（seed）沿用现有审计留痕模式记录操作者与统计。

### 5.4 `term` 绑定与 schema 更新

- [x] **T4.16** `schema.py` 更新 `term`：**仅 `observation.name→LOINC:*`**；`encounter.diagnosis`、`condition.description` 为自由文本，**移除 `ICD-10` 并置空 `""`**（描述注明“待结构化编码”），不得标 `ICD-10:*` 制造虚假精度；`SCHEMA_VERSION` 升 `3.0`、`SCHEMA_CHANGELOG` 追加条目（具体与 WP5 T5.2 同步一次完成，避免重复 bump）。
- [x] **T4.17** 为可绑定编码的 HPCV 属性（如 `test_method`、`endo_class`、`atrophy_type` 等）补 `自建:CODE` 绑定（须先在术语条目登记）；未登记/未核定前保持空并豁免说明；**不得新增标准码绑定**。
- [x] **T4.18** 检查 `services/ontology/ask.py` 同义词展开联动，确保 Ask 能命中新增术语/映射；相关测试更新。

### 5.5 测试（新增 `tests/test_ontology_terminology.py`）

- [x] **T4.19** 种子幂等：连续加载两次，第二次 `created/skipped` 统计正确、行数不增；数量断言（概念≥60、同义词≥150、关系≥25、映射≥15，且新增概念全 `自建:`、标准概念仅既有 10 个）；文件缺失回退内置种子 vs 文件可解析但引用缺失抛错。
- [x] **T4.20** 引用完整性：构造非法关系/映射种子断言加载失败并报错；正常种子全部通过；构造未在白名单内的标准码（如 `SNOMED:*`/`ATC:*`/未登记 `LOINC:*`）断言拒绝。
- [x] **T4.21** API 测试：search 命中“胃痛”→上腹痛（含同义词）、system 过滤、limit、空 q 422；concept 详情 404/200；maps 过滤与非法格式 422；seed 权限在 `DEMO_MODE=false` 下（member 403、operator 200）。
- [x] **T4.22** `synonym_expansion` 命中映射别名与同义词；`resolve_term("LOINC:8480-6")` 可用；`OBSERVATION_LOINC` 6 项映射存在断言；`encounter.diagnosis`/`condition.description` 的 `term == ""` 断言。
- [x] **T4.23** 既有 `test_ontology.py` 术语对象测试更新；运行 `python -m pytest tests/test_ontology_terminology.py tests/test_ontology.py -q --no-cov` 全绿。

### 5.6 WP4 完成检查

- [x] **T4.24** 更新清单；提交；**核对：本轮不新增标准编码**（仅既有 6 LOINC + 4 ICD-10），`coding_allowlist.json` 与 `docs/术语编码审核记录.md` 已落盘且审核人占位如实标注（T0.6）。

> **WP4 实测结果（2026-12-18）**：种子 `data/ontology/terminology_seed.json` 落盘 86 概念（6 LOINC + 4 ICD-10 + 76 自建）/ 293 同义词 / 76 关系 / 20 映射（含 OBSERVATION_LOINC 6 项）；`docs/术语编码审核记录.md` 第四节已逐条登记 76 个自建术语（外部顾问与内部审核人均占位：待实名签署，未视为已完成实名审核）；`tests/test_ontology_terminology.py` 19 项 + `tests/test_ontology.py` 31 项 + `tests/test_terminology.py` 6 项 = 56 passed；T4.18 核查：`ask.py` 经 `synonym_expansion` 联动同义词与映射本地别名（`test_ask_chain_with_synonym_expansion` 通过）。

---

## 6. WP5 契约门禁、版本化与训练清单持久化（P1）

目标与 DoD 见 Spec §3.2、§3.6、§8.1。对应方案 WP5。

### 6.1 Schema 版本与指纹（`backend/app/services/ontology/schema.py`）

- [x] **T5.1** 新增 `schema_fingerprint()`（包含对象/属性全部字段含 `since/deprecated_at/replaced_by`、关系全部字段、`TASKS` 定义；不包含 changelog 与 `SCHEMA_VERSION` 本身；规范化 JSON 规则见 Spec §3.2.2）；新增 `feature_contract_hash(task)`（与 T1.2 合并实现，避免两处定义）；**`TASKS` 常量从 `services/hpcv/training.py` 上移到 `services/ontology/schema.py`**（`training.py` 反向 import `schema.py` 并保留 `TASKS`/`available_tasks()` 兼容导出），避免 `schema_fingerprint()` 引用 `TASKS` 时循环导入。（已随 WP1 落地并实测）
- [x] **T5.2** `SCHEMA_VERSION` 升 `3.0`；`SCHEMA_CHANGELOG` 追加 `("3.0", <实施日期>, <说明>)`；`CDMObject`/`CDMAttribute` 增加可选字段 `since/deprecated_at/replaced_by`（默认空）；**同提交更新 `tests/test_ontology.py::test_ontology_schema_version` 的硬断言 `"2.0"` → `"3.0"`**。（已随 WP1 落地；changelog 条目 `("3.0", "2026-12-18", ...)`）
- [x] **T5.3** 新建 `data/ontology/schema.lock.json`（`{schema_version, fingerprint, updated_at}`）与脚本 `backend/scripts/ontology_lock.py`：
  - [x] `--check`：比较锁文件与当前定义，不一致非 0 退出（实测通过，指纹 `sha256:8031d9f5…`）；
  - [x] `--write`（可选开发辅助，JIT 紧张可只保留 `--check` 由人工更新）：校验版本变化且 changelog 末尾有对应条目后才允许写入，否则拒绝并提示流程（实测：指纹变化而版本未变时正确拒绝；3.0 首锁按规格走人工更新路径）。

### 6.2 迁移与模型（Alembic）

- [x] **T5.4** 检查 `backend/migrations/versions/` 当前 head 与 `models.py`；生成新 revision `<rev>_ontology_v3.py`（**`down_revision='b3d7f9a1c5e8'`**，实施前再跑 `alembic heads` 核对）：
  - [x] `federation_jobs` 增 `ontology_version VARCHAR(16) NULL`、`feature_contract_hash VARCHAR(80) NULL`
  - [x] `distributed_federation_jobs` 增同两列
  - [x] 新表 `training_dataset_manifests`（列/约束见 Spec §3.6.3）
  - [ ] 可选（仅在实施政策只读桥接时）：`policy_documents` 增 nullable `kb_id VARCHAR(64)`（P2 未实施，T2.13 同口径）
- [x] **T5.5** 更新 `backend/app/models.py`：对应列 + `TrainingDatasetManifest` 模型；确认 `tests/test_schema_consistency.py` 通过（alembic head 与 models 一致）；**联邦新列与写入代码同提交**。（迁移/模型随 WP1 提交 `6f4a9c2e7b1d`；联邦写入见 T5.6 同批提交）
- [x] **T5.6** 联邦任务创建处（服务/路由）记录 `ontology_version=SCHEMA_VERSION`（任务已知时同时写 `feature_contract_hash`；旧记录保持 NULL，不批量回填）。（`routers/federation.py` 与 `routers/federation_nodes.py` 两处创建点已写；响应透出两列）
- [x] **T5.7** 迁移演练：复制 `yibao.db` 到临时目录执行 `alembic upgrade head`，检查关键表行数保留（如 `hpcv_labels` 1445、`concepts` 等），旧库可启动；将结果记录到验收报告。（2026-12-23 实测：副本 `downgrade b3d7f9a1c5e8 → upgrade head` 往返，`hpcv_labels` 1445/`hpcv_residents` 1200/`hpcv_endoscopies` 245/`concepts` 14 全保留，`training_dataset_manifests` 重建、联邦契约列在位；演练副本已清理）

### 6.3 契约门禁测试（新增 `tests/test_ontology_contracts.py`）

- [x] **T5.8** **列级覆盖**：全部 CDM 主表，除去 `SYSTEM_COLUMNS` 显式白名单（每项注释理由）后，每个物理列必须被某属性 `source` 映射；先用脚本列出缺口（`users/eeg_records/imaging_records/body_records/body_archive_files/policy_documents/data_products/data_transactions/payment_orders/federation_jobs/distributed_federation_jobs/federated_nodes/propagation_events/exchange_applications/governed_records/concepts` 等），逐表补映射或加入白名单并在测试中说明；HPCV 七对象保持现有 100% 覆盖断言。（实测：补 30+ 业务列映射（全 role=neither 不动训练契约）+ `SYSTEM_COLUMNS` 25 表白名单；列级门禁全通过）
- [x] **T5.9** **关系覆盖**：`key` 唯一、总数 35；非动态边端点合法（`dynamic=True`/`target=="*"` 跳过）；每对象有边或在 `ISOLATED_EXEMPT`；非动态边 resolver 实现或 `NEIGHBOR_UNSUPPORTED`；每条边声明 `resolver_type` 合法；每条边被规则引用或标 `propagation=False` 且有说明。（实测：18 条无规则引用的图谱/派生边改标 `propagation=False` 并补 description 说明；门禁全通过）
- [x] **T5.10** **术语合法性**：全部 `term` 匹配允许格式且体系仅 `LOINC|ICD-10|自建`（`SNOMED`/`ATC` 不得出现）；具体 code 在种子/库中存在且在 `coding_allowlist.json` 白名单内（仅 6 LOINC + 4 ICD-10）；`SYSTEM:*` 仅 `observation.name → LOINC:*` 有映射机制（`OBSERVATION_LOINC`）；`encounter.diagnosis`/`condition.description` 的 `term` 必须为空。（门禁全通过）
- [x] **T5.11** **schema 锁**：断言 `lock.schema_version == SCHEMA_VERSION` 且 `lock.fingerprint == schema_fingerprint()`；缺失/不一致失败；防静默改定义（指纹变化必须伴随版本+changelog 条目）。（`test_schema_lock_matches` 通过）
- [x] **T5.12** **任务契约**：`TASKS`（来自 `schema.py`）每个任务 `feature_time_points/label_types` 合法；`feature_schema` 字段全部有 `time_point/role`；T0/T1 任务对混排 ADS 仍抛 `TrainingLeakageError`（与现有测试对齐），并验证 `load_ads_frame(db, task)` 裁剪 T2 列后 API 预览不 500。（门禁全通过）
- [x] **T5.13** 运行 `python -m pytest tests/test_ontology_contracts.py -q --no-cov` 全绿；并运行 `tests/test_schema_consistency.py` 全绿。（19 项全绿；192 项相关套件 + 52 项联邦测试全绿）

### 6.4 WP5 完成检查

- [x] **T5.14** 更新清单；分提交（schema/锁 → Alembic/models → CI 门禁 → manifest 接口接通），每个提交过 CI；记录迁移演练结果。（2026-12-23 分四提交：`be8ba40` schema 列映射+传播边口径 → `5f76f04` schema 锁+脚本 → `e8d4fd2` 联邦契约写入 → `8cc09c6` 契约门禁测试；Alembic/models 已随 WP1 提交；manifest 路由 T1.12 已随 WP1 接通；迁移演练见 T5.7）

> **WP5 实测结果（2026-12-23）**：`SCHEMA_VERSION=3.0` + 指纹锁 `sha256:8031d9f58872fd55ccecdeec9d2065c35a39dbbeeccf67f1ec5e6673e5c87c27`（`data/ontology/schema.lock.json` + `scripts/ontology_lock.py --check/--write`）；列级门禁覆盖全部 CDM 主表（业务列 30+ 补映射，系统列白名单 25 表逐项注理由）；关系边 35 条全量契约校验（18 条查询边 `propagation=False`）；`test_ontology_contracts.py` 19 项全绿；相关套件 192 passed + 联邦 52 passed；迁移演练副本往返通过（行数全保留）。

---

## 7. WP6 标签防伪造、严格状态机与 ADS 单口径闭环（P0/P1）

目标与 DoD 见 Spec §5.4、§8.1。对应方案 WP6。**P0 防伪造修复（7.0）应与 WP1 并行尽早提交，不得等第 3 周。**

### 7.0 防伪造（P0，先于一切认证能力）

- [x] **T6.0a** `pipeline.build_labels(..., simulate_double: bool = False)` 默认值由 `True` 改为 **`False`**；仅显式 `simulate_double=True`（测试/独立演练，带水印）时可返回 `certified`，否则一律 `prelabel`。
- [x] **T6.0b** `run_and_verify → run_pipeline → build_labels` 固定传 `simulate_double=False`；线上路径永不产生模拟 `certified`。
- [x] **T6.0c** `routers/hpcv.py` 的 `POST /api/hpcv/pipeline/run` 收紧为 `require_roles("operator","regulator")` 并写审计日志；**与 T6.0a/6.0b 同一提交**（`DEMO_MODE=true` 时 `require_roles` 会放行，不能只靠鉴权）。
- [x] **T6.0d** `store.persist_pipeline` 重跑时**不得删除/覆盖已 `certified` 或 `arbitrating` 的标签**（按居民+标签类型保留人工审核态，仅重建其余；原实现重跑先删全表需改）。
- [x] **T6.0e** `build_labels` 进入人工复核队列的标签（A 类、`disagree=True`、感染状态 S4 灰区）置 **`arbitrating`**，其余真实路径置 `prelabel`；不自动产生 `certified`。

### 7.1 状态机集中校验（S5 严格口径）

- [x] **T6.1** 新增 `LABEL_TRANSITIONS = {"prelabel": {"arbitrating"}, "annotated": {"arbitrating"}, "arbitrating": {"certified", "annotated"}, "certified": set()}` 与 `validate_transition(current, nxt)`（非法抛专用异常/ValueError）；状态值枚举校验。
- [x] **T6.2** `arbitrate_label`（`routers/hpcv.py`）改用 `validate_transition`：`approve` **仅允许 `arbitrating→certified`**，`reject` **仅允许 `arbitrating→annotated`**，其他状态一律 409 中文 detail；审核人取登录 token 身份（不信任 body 的 `reviewer_id`）；`triage_items` 依赖与 `arbitrate_label` 现状保留。
- [x] **T6.3** `withdraw_consent` 等其他写 label 的入口检查是否需要状态校验（按现有行为不破坏，补注释说明）。

### 7.2 ADS 单口径

- [x] **T6.4** 新增服务函数 `sync_ads_from_label(db, label)`（`services/hpcv/store.py` 或新 `labels.py`）：仅 `label_type in {"感染状态","内镜分级"}` 且 `status=="certified"` 时，把 `label_value` 写入 ADS 对应字段；`arbitrate_label` approve 路径复用（替换/封装现有回写逻辑）。
- [x] **T6.5** `pipeline.build_ads` 的 `infection_state` 取值优先级改为：同居民 `status=="certified"` 的感染状态标签 `label_value` > `states` 预标值；`endoscopy_class` 同理优先认证内镜分级标签值，缺失回退原规则值；确保 `arbitrate approve` 后重跑 `build_ads` 保留认证终值。
- [x] **T6.6** 确认不伪造线上演示库 `certified` 数据（保持 `0/1445 prelabel`）；`/preview` 继续如实返回 `n_certified_labels=0`、`n_rows=0` 与 `label_gap`；外部真实双标证据（外院 100 例 κ=0.9085、5 例仲裁）仅作外部证据，不与本地 0/1445 混淆。**进度备注（2026-12-18）**：本地 `backend/yibao.db` 已复核 `hpcv_labels` 为 1445 全 `prelabel`（`certified=0`），`persist_pipeline` 已拒收 `simulated=True` 演练标签；`/preview` 端点属 WP1（`routers/ontology.py` 契约/训练预览接口）实现；**2026-12-18 复验回填**：本地 `yibao.db` 经 `/api/ontology/training/tasks/gastric_risk_t0t1/preview` 实测 200，`n_ads_rows=1200`、`n_rows=0`、`n_certified_labels=0`、`label_status_counts={'prelabel':1445,'annotated':0,'arbitrating':0,'certified':0}`、`label_gap="认证标签 0/1200（全部 prelabel）；训练集 y 为空——数据缺口如实披露"`、`excluded_t2_columns=['treatment_history','endoscopy_flag','pathology_flag']`、`leakage_check=passed`；`endo_assist_t2` 不裁剪 T2（excluded=[]）且 `n_rows=0`。本地库已由 Alembic 迁移至 `6f4a9c2e7b1d`，未写入任何 certified。

### 7.3 测试（新增 `tests/test_hpcv_label_state.py`）

- [x] **T6.7** 迁移矩阵测试：所有合法迁移通过、非法迁移抛错；状态值非法报错；`build_labels` 默认与 `run_and_verify` 不产生任何 `certified`；显式 `simulate_double=True` 仅测试/演练路径。
- [x] **T6.8** API 测试：`DEMO_MODE=false` 下 `/pipeline/run` 非 `operator/regulator` 403、授权角色 200 且写审计；对非 `arbitrating` 标签调用 approve/reject 返回 409 且 label/ADS 未变；`arbitrating` approve 200 且同步 ADS；reject → `annotated`；body 伪造 `reviewer_id` 无效。
- [x] **T6.9** `build_ads` 测试：构造含 certified 标签的夹具数据，构建 ADS 后 `infection_state`/`endoscopy_class` 取认证值；无 certified 时回退 `states` 预标值。
- [x] **T6.10** 仲裁 approve → 重跑 `build_ads` 保留终值；`persist_pipeline` 重跑不删/不覆盖 `certified`、`arbitrating` 标签（端到端/服务级测试）；既有 `test_hpcv_*` 全量不回归。
- [x] **T6.10b** 测试适配：`tests/test_hpcv_integration.py::test_arbitrate_downgrade_writes_final_value` 改为 fixture 直接注入 `arbitrating` 的 E5 标签；`test_arbitrate_flow` 保持 disagree/arbitrating 路径；认证标签 fixture 直接注入（仅测试层），用于验证 training 闭环并标“模拟数据”。
- [x] **T6.11** 运行 `python -m pytest tests/test_hpcv_label_state.py tests/test_hpcv_training.py tests/test_hpcv_integration.py -q --no-cov` 及全部 HPCV 相关测试全绿。

### 7.4 WP6 完成检查

- [x] **T6.12** 更新清单；提交；确认与 WP5 迁移的配合（若 WP5/WP6 同 sprint 可将模型变更合并同一 revision，避免重复迁移）；复核本地库 `hpcv_labels` 仍全 `prelabel`。

---

## 8. WP7 前端 `/ontology` 分区呈现（P1）

目标与 DoD 见 Spec §6、§8.1。对应方案 WP7。**前置条件**：WP1–WP4 后端接口字段定稿（可先用已合入的接口并行开发）。

### 8.1 API 客户端类型与函数（`frontend/src/lib/api.ts`）

- [x] **T7.1** `OntologyAttribute` 类型增加 `time_point/role/unit/value_domain/term`；新增/扩展类型：`OntologyMeta`、`TrainingTask`、`TrainingPreview`、`TrainingManifest`、`TerminologyConcept`、`TerminologyConceptDetail`、`TerminologyMapRow`、`ResidentGraph`、`PropagationRule`（含 `relations/actions`）、`ActionSpec`、`ChainVerify`、neighbors 响应的 `supported/notes/reason`。
- [x] **T7.2** 新增/复用 API 函数：`getOntologyMeta`、`getTrainingTasks`、`getTrainingPreview`、`createTrainingManifest`、`listTrainingManifests`、`getOntologyResidentGraph`、`getOntologyNeighbors`（如无则新增）、`searchTerminology`、`getTerminologyConcept`、`getTerminologyMaps`、`reseedTerminology`、`getPropagationActions`、`verifyPropagationEvents`；保持现有函数签名不破坏旧调用。

### 8.2 页面分区（`frontend/src/app/ontology/page.tsx`，拆分为独立组件文件如需要）

- [x] **T7.3** 顶部概要：标题/说明 + `schema_version`/指纹短显示/对象数/关系数（调 `/meta`）；加载错误有提示，不白屏。
- [x] **T7.4** Tab 结构（6 个：对象与契约 / 关系与图 / 训练契约 / 术语映射 / 变更传播 / 扩展能力；默认「对象与契约」）；保留现有 Ask-数链、回写分级、标杆 KPI、证据透明至「扩展能力」。
- [x] **T7.5** **对象与契约**：
  - [x] 对象目录列表 + 详情属性表新增列：训练契约（T0/T1/T2、feature/label 徽章）、单位、值域、术语绑定、权威来源（Spec §6.2 列顺序）；`neither`/空值显示 `—`。
  - [x] 关系入/出边展示，可点击触发 neighbors 查询并在结果区展示节点/边/关系使用列表。
- [x] **T7.6** **关系与图**：
  - [x] 患者跨域图谱（现有能力保留）。
  - [x] HPCV 队列图：输入/选择 `resident_id` → 调 `/residents/{id}/graph`，用现有 ECharts 力导向图展示 7 类节点与边（基于真实桥键，无 `screening_endoscopy` 等已删边）；展示节点数/边数/关系使用列表；仅对 `doctor`/`regulator`/`hospital_admin` 展示调用入口，`operator`/403/429/404/空态显示后端固定中文提示。
  - [x] 邻接查询结果：**仅当 `supported === false`** 显示提示条“该对象邻接查询暂未实现：{reason}”（禁止 `!supported`，以免旧后端 `undefined` 被误判为不支持）；`supported=true` 空结果展示 `notes`。
- [x] **T7.7** **训练契约**：
  - [x] 任务列表（3 个任务）→ 选择任务调 preview；统计卡展示 `n_ads_rows`（1200）与 `n_rows`（可训练行数，全 prelabel 为 0）、`n_features`、`n_certified_labels`、`label_status_counts`。
  - [x] `label_gap` 用醒目但不误导的提示展示（不得隐藏）；`leakage_check` 以通过/失败标签展示。
  - [x] `feature_schema` 表格带 T0/T1/T2 与 role 徽章、单位、值域、术语（`observation.name` 显示 `LOINC:*`，自由文本显示 `—`）；展示 `excluded_t2_columns` 与 `feature_contract_hash`。
  - [ ] manifest 页面/按钮为可选（可延后，不阻塞 DoD）。
- [x] **T7.8** **术语映射**：
  - [x] 搜索框 + 系统过滤 + 结果列表（调 search）；点击查看概念详情（同义词/出/入关系/出/入映射）；映射区可查 `maps`。
  - [x] 重载种子按钮仅 `operator`/`regulator` 角色可见（按现有用户信息 hook 判断），成功后刷新并提示 created/skipped 统计，失败展示错误。
- [x] **T7.9** **变更传播**：
  - [x] 规则下拉展示 `relations` 路径与 `actions` 标签（含 `/actions` 动作目录映射）；源对象引用输入 + 可选 payload JSON + 执行按钮（loading 防重复点击）。
  - [x] 结果表：`source_object`（等宽字体）、受影响对象列表、存证哈希；事件列表展示。
  - [x] “验证事件链”按钮调 `/events/verify`，展示 `valid/count`；`valid=false` 高亮 `broken_at`。
- [x] **T7.10** **扩展能力**：原 Ask-数链、智能体回写分级、标杆 KPI、证据透明保持功能不回归。
- [x] **T7.11** 交互与错误态：所有异步请求有 loading/错误/空态；区域级错误处理（某接口失败不影响其他 Tab）；旧后端缺字段时对新增字段做可选兜底避免白屏。
- [x] **T7.12** 视觉与性能：继续用现有 Tailwind 卡片与 ECharts，不新增重依赖；Tab 切换/数据加载做懒加载或按需请求；长文本可截断/title 提示。

### 8.3 构建与自检

- [x] **T7.13** 本地 Windows 构建：`cd frontend; $env:NEXT_DISABLE_STANDALONE='1'; $env:NEXT_PUBLIC_API_URL=''; $env:ENABLE_API_PROXY='1'; pnpm build` 成功（注意 Windows 必须加 `NEXT_DISABLE_STANDALONE=1` 防 symlink EPERM）。
- [x] **T7.14** 本地 `next start -p 3199` 后 `/ontology` 返回 200；因 AuthGate 客户端渲染，SSR 文本不可见时检查 `.next` 构建 chunk 含新增模块标识（如“训练契约”“术语映射”“HPCV 队列图”）。
- [x] **T7.15** 检查页面不因缺登录/403 崩溃；管理员账号下按 Tab 逐项手动验证 DoD（Spec §8.1 WP7）。**（2026-12-23 Edge 实测：新建 hospital_admin 账号 wp7admin@oumed.cn 登录，全 6 Tab 逐项验证通过——见下方记录）**

### 8.4 WP7 完成检查

- [x] **T7.16** 更新清单；提交；确认旧页面能力（Ask、回写分级、KPI、证据透明）可用。

> **本地验证记录（2026-12-23）**：`pnpm build` 通过（`/ontology` 4.52 kB，6 分区经 `next/dynamic` 代码分割）；`next start -p 3199` 后 `/ontology` 200，构建 chunk 含「对象与契约/训练契约/术语映射/HPCV 居民专病链图」标识。后端实测（DEMO_OFFLINE，`/api/ontology/*`）：meta 200（v3.0，31 对象/307 属性/35 关系边）、training preview 200（n_ads_rows=1200、n_rows=0、n_features=11）、terminology search 200、maps 200（20 条）、residents/HPCV000001 200（5 节点/5 边）、HPCV000143 403「居民未授权数据使用，禁止查询」、不存在居民 404、连续 31 次触发 429「请求过于频繁，请稍后再试」、events/verify 200 valid=true。**T7.15 管理员逐 Tab 手动验证完成（Edge 浏览器 + 本地双服务，hospital_admin 账号）**：① 登录页正常无白屏，登录后进入 /admin；② 顶部概要条 v3.0/sha256:8031d/31 对象/307 属性/35 关系边/4 条变更正常；③ 对象与契约：对象目录 31 卡片、患者属性表 7 列（训练契约/单位值域/术语绑定/版本/权威来源）正常；④ 关系与图：患者跨域图谱按钮保留、HPCV 链图 HPCV000001 查得 5 节点·5 边 + 5 类关系使用列表；⑤ 训练契约：3 任务卡（gastric_risk_t0t1 / gastric_outcome_t0t1 如实披露 n=0 待回填 / endo_assist_t2）+ 预览统计 ADS 1200/可训练 0（认证标签为 0，y 为空）/特征 11/认证标签 0/prelabel:1445 全披露；⑥ 术语映射：幽门螺杆菌命中 2 条、概念详情（同义词/描述）打开正常、跨体系映射总表渲染；⑦ 变更传播：10 条规则卡（relations 路径 + actions 标签）、执行区（源对象引用 11 + payload JSON）、事件列表 conflict.adjudicated→1 对象+哈希、验证事件链返回绿色「链条连续 ✓ 共 1 个事件，全部哈希校验通过」；⑧ 扩展能力：Ask-数链面板、智能体回写分级表（L1·5/L2·6/L3·1）、标杆 KPI 看板（病历治理 99.94%/联邦 AUC 0.6914/数据产品 8 件在售）、证据透明（联邦基准/UCI/Synthea 口径·样本·局限·来源）全部保留无回归。WP7 DoD 全部达成。

---

## 9. WP8 文档、验收与上线（P1）

目标与 DoD 见 Spec §8.3。对应方案 WP8。

- [x] **T8.1** 新增 `docs/本体升级验收报告.md`：记录实测数字（对象/属性/关系 35 条/术语计数、schema 3.0 指纹、门禁结果、Alembic 迁移演练、API 实测结果、`label_gap` 诚实结论、HPCV 队列图/术语/传播链演示说明）；**必须如实披露**：①本地演示库 `0/1445 prelabel` 与外院 100 例（κ=0.9085、5 例仲裁、行级不出院）是两回事；②线上 `DEMO_MODE=true` 时角色守卫放行，403 测试在 `DEMO_MODE=false` 下验证；③术语标准码仅既有 10 个、其余 `自建:`，审核记录真实/占位审核人状态；④可选政策桥接是否实施；⑤既有 HPCV 接口鉴权与真实人工双标列为后续工单。
- [x] **T8.2** 更新 `docs/本体驱动模型训练提升方案.md` 顶部状态说明（已落地项/由本方案承接），避免两份文档口径冲突；确认 `docs/本体升级方案.md`、`docs/本体升级Spec.md`、`docs/本体升级TODO.md` 关系边总数 **35** 条口径与实现一致（不得出现 `39` 作为当前口径）。
- [x] **T8.3** 本地全量回归：`cd backend; python -m pytest -q`（含覆盖率 ≥63%，目标 ≥74%）全绿、1 skipped 以内；记录通过数与覆盖率。
- [x] **T8.4** 推送 `main`（中文 commit），等待 GitHub Actions：`CI` success、`Deploy to ModelScope` success；若 CI 失败按日志修复后重推。
- [x] **T8.5**（线上库首验数据态差异已于 2026-12-24 二次复验对账闭环，见报告披露①②） 线上复验（带浏览器 UA：`-UserAgent 'Mozilla/5.0'`，base `https://gsym236998-oumed-chain-demo.ms.show`），逐项勾选 Spec §8.3 清单 1–14：
  - [x] `/api/health` 200
  - [x] `/api/ontology/meta` → `schema_version=="3.0"`、指纹非空、`counts.relations==35`
  - [x] `/api/ontology/objects/cohort_label` → 属性含契约字段、顶层 `schema_version`；另核 `encounter.diagnosis`/`condition.description` 的 `term` 为空、`observation.name` 为 `LOINC:*`
  - [x] `/api/ontology/training/tasks` → 3 个任务
  - [x] `/api/ontology/training/tasks/gastric_risk_t0t1/preview` → `leakage_check=="passed"`、`n_ads_rows==1200`、`excluded_t2_columns` 非空、哈希 `sha256:` 开头均✅；首验旧快照曾 `n_rows=1198`，**对账后三任务复验均为 `n_rows=0`、`n_certified_labels=0`**（提交 `1684eb8` 先备份后回退无审核人模拟 certified）
  - [x] `/api/ontology/terminology/search?q=胃痛` → 首验旧快照曾 `total:0`，容器冷启动幂等补种后二次复测 **`total=1`**（命中「上腹痛」，同义词含「胃痛」）
  - [x] `/api/ontology/terminology/maps?source=自建:systolic_bp` → 命中 `LOINC:8480-6`
  - [x] `/api/ontology/propagation/rules` → ≥10 条且每条含 `relations/actions`，无已删边
  - [x] `/api/ontology/actions` → 3 个动作
  - [x] `/api/ontology/propagation/events/verify` → `valid=true`
  - [x] `/api/ontology/residents/HPCV000001/graph` → 线上（`DEMO_MODE=true`）`supported=true`、5 节点 5 边、无敏感字段明文✅；`operator`/`datause` 403 与 429 限流已在本地 `DEMO_MODE=false` 验证（见报告第二节）；线上无鉴权 200 属 DEMO_MODE 预期（披露③）
  - [x] `/ontology`、`/knowledge` → 均 200✅；构建 chunk 含新增模块标识（本机构建验证过）
  - [x] 线上 `hpcv_labels` 复核 → **线上现为 `prelabel:1437 / arbitrating:8 / certified:0`**（首验 `certified:1437` 旧模拟快照已安全回退；8 条 `arbitrating` 留合法复核队列）
- [x] **T8.6** 将线上复验结果、CI/Deploy 运行号、commit 范围写入 `docs/本体升级验收报告.md`；清理临时文件（如 `frontend/in` 等），确认 `git status` 干净。
- [x] **T8.7**：清单最终状态——WP1–WP8 全部完成并上线，T8.5 线上库口径差异已按「0 伪造认证标签」原则收口，本清单归档。

---

## 10. 依赖关系与推荐提交顺序

```
T0 准备
  │
  ├──► WP6-7.0 防伪造（P0：build_labels 默认 False + /pipeline/run 提权 + 审计）与 WP1 并行尽早提交
  ▼
WP1 契约 API/训练预览 ───────────────┐
  │                                  │
  ├──► WP2 关系图(35 条)/邻接/居民图加固 ──► WP3 传播（依赖 WP2 的关系 key）
  │                                  │
  ├──► WP4 术语种子/审核/白名单/API ────► WP5 门禁（术语合法性校验依赖 WP4）
  │                                  │
  └──────────────► WP5 版本/锁/迁移/清单持久化 ──► WP6 严格状态机/ADS 单口径
                                     │
WP1+WP2+WP3+WP4+WP5+WP6 ──────────► WP7 前端 ──► WP8 文档/CI/线上复验
  （可选 P2 政策只读桥接：时间允许时独立小提交，不阻塞 DoD）
```

推荐提交（每个提交独立过现有 CI，按需合并小提交）：

1. `docs(本体): 新增本体升级方案、技术规格、任务清单与决策记录`（本四份文档）
2. `fix(HPCV): 堵住模拟认证漏洞并严格标签状态机`（WP6 7.0 防伪造 + T6.1–T6.3/T6.0e，**P0 尽早**；可与 #3 并行/合并）
3. `feat(本体): 对象契约元数据与训练预览接口`（WP1，先合并 T1.1–T1.11 + 测试；manifest 路由依赖迁移时拆出或随 #6）
4. `feat(本体): 补全 HPCV 关系边与全对象邻接查询`（WP2，35 条 + 居民图加固）
5. `feat(本体): 传播规则接入关系边并补 HPCV 事件`（WP3）
6. `feat(本体): schema 3.0 指纹锁与 Alembic 迁移、训练清单持久化`（WP5 模型/迁移/清单部分 + T1.12 接通）
7. `feat(本体): 扩充受控词表并提供术语治理接口`（WP4，含审核记录与白名单）
8. `test(本体): 新增列级/关系/术语/锁契约门禁`（WP5 测试部分）
9. `fix(HPCV): 标签状态机校验与 ADS 单口径`（WP6 剩余部分）
10. `feat(前端): 本体页升级为契约/图谱/训练/术语/传播分区`（WP7）
11. `docs(本体): 补充升级验收报告与线上复验记录`（WP8）
（可选）`feat(本体): 政策只读桥接（demo_kb）`（P2，独立小提交，不阻塞 DoD）

> 依赖说明：若单人顺序实施，可先做 WP1（不含 manifest 路由）→ WP2 → WP3；WP5 迁移落地后补 T1.12/manifest 与 T5.8–T5.13；WP4 完成后启用 schema 锁（T5.3/T5.11）。WP6 与 WP5 同 sprint 可合并一次 Alembic revision；**但 7.0 防伪造修复不得延后**。若进度落后，可经负责人书面批准采用 12–16 人日降级 MVP（见 Spec §9 / 决策记录），但 P0 底线（契约/35 边/传播/术语白名单+审核/居民图加固/WP6 防伪造与严格状态机）不得裁。

---

## 11. 常用验证命令（Windows PowerShell）

```powershell
# 中文输出编码（避免控制台乱码）
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new()

# 后端（在 backend 目录，使用项目 venv）
cd D:\APPs\温州AI医疗比赛\oumed-chain\backend
.\.venv\Scripts\python.exe -m pytest tests\test_ontology.py tests\test_ontology_contracts.py tests\test_ontology_training_api.py tests\test_ontology_terminology.py tests\test_ontology_propagation.py tests\test_ontology_graph.py tests\test_hpcv_training.py tests\test_hpcv_label_state.py tests\test_schema_consistency.py -q --no-cov

# 全量回归（含覆盖率门槛 ≥63%）
.\.venv\Scripts\python.exe -m pytest -q

# schema 锁脚本（WP5 完成后）
.\.venv\Scripts\python.exe scripts\ontology_lock.py --check

# 迁移演练（WP5，先复制库再跑）
.\.venv\Scripts\alembic.exe upgrade head

# 前端本地构建（Windows 必须禁用 standalone）
cd D:\APPs\温州AI医疗比赛\oumed-chain\frontend
$env:NEXT_DISABLE_STANDALONE='1'; $env:NEXT_PUBLIC_API_URL=''; $env:ENABLE_API_PROXY='1'; pnpm build

# 线上复验（带浏览器 UA，避免 403）
$h = @{ 'User-Agent' = 'Mozilla/5.0' }
$base = 'https://gsym236998-oumed-chain-demo.ms.show'
Invoke-RestMethod -Uri "$base/api/ontology/meta" -Headers $h | ConvertTo-Json -Depth 5
```

---

## 12. 风险与阻塞登记（实施中实时更新）

| 日期 | 风险/阻塞 | 影响 WP | 处理/决策 | 状态 |
|---|---|---|---|---|
| 2026-12-18 | 线上 `DEMO_MODE=true` 使角色守卫放行；既有 HPCV 接口（`/labels`、`/cohort`、`/cohort/export`、`/labels/{id}/arbitrate`）无角色校验 | WP1/WP2/WP4/WP6 | 权限矩阵测试在 `DEMO_MODE=false` 下验证并在验收报告如实披露；既有 HPCV 接口鉴权另立安全工单，不阻塞本轮 | 已登记（后续工单） |
| 2026-12-18 | 真实医学/医保顾问实名签署术语审核记录未到位 | WP4 | 本轮不新增标准码（仅既有 6 LOINC + 4 ICD-10）；自建概念由内部审核人签署；标准码占位审核人如实标注，不冒充实名核定，上线前更新 | 已登记（外部依赖） |
| 2026-12-18 | 本地 `hpcv_labels` 全 `prelabel`（`certified=0`），`triage_items` 仅 5 条 `health_alert` 无 HPCV 项 | WP6/WP7/WP8 | 如实披露 `n_rows=0`/`label_gap`；认证→训练闭环仅在测试 fixture/CI/独立 sandbox 验证并标“模拟数据”；现场不承诺仲裁成功；外院 100 例 κ=0.9085 仅作外部证据 | 已登记（不伪造数据） |
| 2026-12-18 | 进度落后风险（估算 22–30 人日） | 全局 | 可经负责人书面批准采用 12–16 人日降级 MVP（砍政策桥接/无桥键边/术语大扩/属性时态/manifest 页/`--write`）；P0 底线（契约/35 边/传播/术语白名单+审核/居民图加固/WP6 防伪造与严格状态机）不得裁 | 预案 |

**常见风险提醒**：
- **列级覆盖一次性全量**：先用脚本列出未映射列，逐表补映射或加 `SYSTEM_COLUMNS` 白名单（每项注理由），不把历史系统列误算为临床契约；
- **术语编码准确性**：本轮**不新增任何标准编码**（冻结既有 6 LOINC + 4 ICD-10），新增全部 `自建:`；自由文本 `term` 置空不标 `ICD-10:*`；`coding_allowlist.json` + `docs/术语编码审核记录.md` 必落盘；
- **Alembic 迁移旧库**：务必先在 `yibao.db` 副本演练，保留备份；模型与迁移同步（`down_revision='b3d7f9a1c5e8'`），`test_schema_consistency` 必须通过；
- **HPCV 软关联**：仅保留真实桥键（`followup_endoscopy` 经 `referral_no`，245/245 命中）；`screening_endoscopy`/`screening_followup`/`treatment_retest_screening` 已删；解析条件写死在 resolver 并在 notes 标明口径，空结果如实返回 `supported=true`；
- **模拟认证漏洞与状态机**：`build_labels` 默认 `simulate_double=False`；`/pipeline/run` 限 `operator/regulator` + 审计；`persist_pipeline` 重跑保护 `certified`/`arbitrating`；`approve` 仅 `arbitrating→certified`、`reject` 仅 `arbitrating→annotated`，非法 409；测试 fixture 注入 `certified`/`arbitrating`；
- **居民图隐私**：仅 `doctor/regulator/hospital_admin` + `datause` 403 + `followup` 过滤 + 成功审计 + 30 次/分限流 + 字段最小化；`DEMO_MODE=true` 下角色守卫不生效，403 测试必须在 `DEMO_MODE=false` 验证并在报告披露；
- **动态传播事件**：仅约束 10 条目录规则的 `source_object ∈ CDM_OBJECTS`，动态注册 resolver 事件（`conflict.adjudicated`/`triage.reviewed`/`rule.*` 及历史 `conflict:`）沿用前缀逻辑，不能被误伤；
- **标签认证缺口**：线上库保持诚实披露 `0 certified`（`n_rows=0`、`n_ads_rows=1200`），不得为演示写入伪造认证数据；外院 100 例 κ=0.9085 仅作外部证据；
- **Windows 构建坑**：`pnpm build` 必须带 `NEXT_DISABLE_STANDALONE=1`；`next start` 验证页面时注意 `.next` 构建缓存，先重新 build；前端 `supported` 判断用 `=== false`/`!== false`，禁止 `!supported`。

---

## 13. 变更记录

| 日期 | 版本 | 变更 |
|---|---|---|
| 2026-12-18 | v1.0 | 首版：依据 `docs/本体升级方案.md` 与 `docs/本体升级Spec.md` 形成可执行任务清单（8 个工作包、开工准备、验证命令、依赖与提交顺序、风险登记） |
| 2026-12-18 | v1.1 | 按专家团 + 决策模型两轮决议同步 Spec v1.1：关系边 39→35（删无桥键边/术语软边、增 `followup_endoscopy`、`product_exchange_app` 改 soft）；术语仅 `observation.name→LOINC:*`、自由文本置空、新增审核记录与白名单、种子缺失回退与引用缺失抛错语义；居民图三角色 + 授权/审计/限流/最小化；manifest 读收紧四角色 + `created_by` 取登录身份；`verify_chain()->bool` 保留 + `verify_chain_report` + 排序键修正 + 动态 resolver 兼容；`TASKS` 上移 `schema.py`；`load_ads_frame(db, task)` 裁剪 T2 与 `n_rows=0` 口径；WP6 新增 P0 防伪造章节与严格状态机、fixture 适配、`/pipeline/run` 提权+审计、`persist_pipeline` 保护；政策桥接降为 P2 可选；新增 `DEMO_MODE=false` 权限矩阵；测试矩阵/验收项/风险与提交顺序同步，补充降级 MVP 选项 |
