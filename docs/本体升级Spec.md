# 本体能力升级规格说明（Spec）

| 项目 | 内容 |
|---|---|
| 规格版本 | v1.1 |
| 状态 | 已决策，待实施（Ready） |
| 基线提交 | `4399718`（2026-12-18） |
| 依据文档 | `docs/本体升级方案.md`、`docs/本体升级决策记录.md` |
| 任务清单 | `docs/本体升级TODO.md` |
| 适用代码 | `oumed-chain/backend`、`oumed-chain/frontend`、`oumed-chain/data`、`oumed-chain/backend/migrations` |

---

## 1. 目的与范围

### 1.1 目标

将现有 CDM 本体从“定义齐全的目录 + 演示级传播”升级为可被训练、联邦、问答、前端直接消费的契约层，具体交付：

1. 训练契约元数据可查询、训练任务可预览、特征契约可哈希、本体版本可追溯；
2. CDM 对象全部接入关系图，HPCV 专病队列支持多跳图查询，邻接查询不再静默返回空结果；
3. 变更传播规则基于关系边定义，源对象引用统一为合法 CDM key（目录规则），动作有目录，事件链可验证且兼容既有布尔返回值；
4. 术语层扩充为受控词表（本轮新增概念全部使用 `自建:` 体系，不新增标准编码），关系/映射入库，`observation.name` 绑定 `LOINC:*`，并提供查询/维护接口；
5. 修复标签管线中“默认模拟双标生成 certified”与非法状态迁移漏洞，线上演示库保持诚实披露 `0/1445 prelabel`；
6. `/ontology` 页面可展示对象契约、HPCV 队列链、训练契约、术语映射、传播链验证。

> 六项原待确认事项的最终决议与依据见 §9 与 `docs/本体升级决策记录.md`。

### 1.2 范围内

- `backend/app/services/ontology/schema.py`、`relations.py`、`graph.py`、`propagation.py`、`terminology.py`
- `backend/app/services/ontology/router.py`（判别路由语料如需扩展）
- `backend/app/services/ontology/ask.py`（同义词/映射扩展联动）
- `backend/app/services/hpcv/training.py`、`pipeline.py`、`store.py`
- `backend/app/routers/ontology.py`、`hpcv.py`、`main.py`
- `backend/app/models.py`、`backend/migrations/versions/`（Alembic）
- `backend/tests/`、`backend/scripts/`
- `frontend/src/lib/api.ts`、`frontend/src/app/ontology/`
- `data/ontology/`（新增种子/锁文件/标准编码白名单）、`docs/`（含 `docs/术语编码审核记录.md`、`docs/本体升级决策记录.md`）
- 可选延伸（不纳入本轮 DoD）：`backend/app/services/policy_seed.py`、`data/policy_knowledge.json` 的只读桥接

### 1.3 范围外（Non-goals）

- 不引入图数据库，继续使用 SQLAlchemy 邻接表 + 显式 resolver；
- 不做 OMOP 全量迁移（仅保留后续视图层映射设计）；
- 不用 LLM 自动扩写术语或生成标准编码直接入库（可生成候选，须人工审核后写入种子）；
- 本轮不新增任何标准医学术语编码（不新增 LOINC/ICD-10 编码，不引入 SNOMED/ATC），不修改既有 6 个 LOINC 与 4 个 ICD-10 标准概念；
- 不修改既有患者授权/隐私合规范围，也不伪造居民授权数据；
- 不在线上演示库伪造 `certified` 标签（测试/独立 sandbox 可用 fixture 构造并带模拟水印）；
- 本轮不做多院/租户级居民隔离（HPCV 为单院合成队列，各表无 `hospital_id/user_id`，如实说明）；
- 本轮不做政策对象与临床对象的临床边（可选只读桥接除外）。

### 1.4 术语与缩写

| 术语 | 含义 |
|---|---|
| CDM | Canonical Data Model，平台统一语义数据模型 |
| CDM 对象/属性 | `CDM_OBJECTS` 中的 Object Type / Property 定义 |
| 训练契约 | 属性的 `time_point/role/unit/value_domain/term` 元数据及训练任务定义 |
| 关系边 | `CDM_RELATIONS` 中的有向边定义 |
| resolver | `graph.py` 中按对象类型解析邻居/按传播事件解析受影响对象的实现函数 |
| HPCV | 幽门螺杆菌专病队列（一主五源 + ADS 导出） |
| 认证标签 | `hpcv_labels.status = certified`，可进入训练集 |
| manifest | 训练数据集构建清单（版本/契约哈希/规模/标签就绪度快照） |

---

## 2. 需求总览

| ID | 需求 | 优先级 | 工作包 | 验收摘要 |
|---|---|---|---|---|
| FR-01 | 对象详情返回完整训练契约元数据与 schema 版本 | P0 | WP1 | 属性含 5 个契约字段，顶层含 `schema_version` |
| FR-02 | 提供本体元信息（版本/指纹/changelog/计数） | P0 | WP1/WP5 | `GET /api/ontology/meta` 返回 3.0 + 非空指纹 |
| FR-03 | 提供训练任务列表与只读预览 | P0 | WP1 | 3 个任务；预览含聚合、`feature_schema`、哈希、`label_gap` |
| FR-04 | 补全 HPCV/孤立对象关系边 | P0 | WP2 | 关系边 28→35（新增 7 条，桥键以真实列为准）；无孤立对象（动态边覆盖 `propagation_event`） |
| FR-05 | `neighbors` 全对象覆盖并显式标记 `supported` | P0 | WP2 | 任一对象返回 `supported`；未实现为 `supported=false + reason`；空结果为 `supported=true + notes` |
| FR-06 | 新增 HPCV 队列居民多跳图 | P0 | WP2 | `GET /api/ontology/residents/{id}/graph` 返回 7 类节点；仅 `doctor/regulator/hospital_admin`；授权校验 + 审计 + 限流 + 字段最小化 |
| FR-07 | 传播规则图驱动化、≥10 条、目录规则源对象引用合法 | P0 | WP3 | 规则含 `relations/actions`；10 条目录规则 `source_object` 为合法 CDM key；动态注册事件不受破坏 |
| FR-08 | 动作目录与事件链校验接口 | P0 | WP3 | `/actions` 返回 3 类动作；`/events/verify` 按 `(seq, created_at, id)` 验链；保留 `verify_chain() -> bool` 兼容 |
| FR-09 | 术语种子扩充 + 关系/映射入库 + 术语 API | P1 | WP4 | 概念≥60、同义词≥150、关系≥25、映射≥15（新增全为 `自建:`；标准码仅既有 6 LOINC + 4 ICD-10）；API 可查可重载 |
| FR-10 | CDM 属性 `term` 统一格式并可校验 | P1 | WP4/WP5 | 仅 `observation.name="LOINC:*"`；`encounter.diagnosis`/`condition.description` 留空；全部非空 `term` 匹配 `SYSTEM:CODE` 或 `SYSTEM:*` 且存在性校验通过 |
| FR-11 | 新增四类 CI 契约门禁（列/关系/术语/schema 锁） | P1 | WP5 | `test_ontology_contracts.py` 全绿；含标准编码白名单与审核记录校验 |
| FR-12 | 本体版本/特征契约哈希持久化到训练与联邦记录 | P1 | WP5 | Alembic 新列/新表；manifest 写/读均限四角色；`created_by` 取登录身份 |
| FR-13 | 标签状态迁移校验 + ADS 单口径（仲裁终值优先） | P1 | WP6 | 仅 `arbitrating→certified/annotated`；非法迁移 409；approve 后重跑 `build_ads` 保留终值 |
| FR-16 | 堵住模拟认证与管线越权漏洞 | P0 | WP6 | `build_labels` 默认 `simulate_double=False`；线上重跑固定 False；`POST /pipeline/run` 提权并审计；重跑不删已认证/仲裁中标签 |
| FR-14 | `/ontology` 分区展示契约/图谱/训练/术语/传播 | P1 | WP7 | 页面 Tab 完整、构建通过、线上可访问 |
| FR-15 | 文档、验收报告、CI 与线上复验闭环 | P1 | WP8 | CI success + Deploy success + 线上复验通过 |
| NFR-01 | 向后兼容：只增字段、Alembic 迁移、旧测试不回归 | 必须 | 全部 | 全量 pytest 通过；schema consistency 通过 |
| NFR-02 | 安全：训练预览只返回聚合；队列/邻接/写接口按角色控制；居民图叠加授权校验/成功审计/限流/字段最小化；`DEMO_MODE=false` 下验证 403 | 必须 | WP1/WP2/WP4/WP5/WP6 | 403/审计/429/脱敏符合规格 |
| NFR-03 | 性能：队列图/邻接在本地演示数据下 p95 < 500ms | 必须 | WP2 | 基准测试打印耗时 |
| NFR-04 | 测试覆盖率：全量 pytest 覆盖率 ≥63%（目标 ≥74%） | 必须 | WP5/全部 | 覆盖率门槛通过 |
| NFR-05 | 中文注释/中文 commit；不伪造数据与标准编码；评审留痕 | 必须 | 全部 | 评审检查 / `docs/术语编码审核记录.md` |

---

## 3. 数据与模型规格

### 3.1 `CDMAttribute` 契约字段

现有字段（`schema.py`）：

```python
name: str
label: str
dtype: str            # string / int / float / bool / datetime / json
description: str
source: str           # "table.field" / "derived:..." / "external:..."
time_point: str = ""  # T0 / T1 / T2 / 空=不适用
role: str = "neither" # feature / label / neither
unit: str = ""
value_domain: str = ""
term: str = ""
```

**规格约束**：

1. `time_point` 取值限定 `"" | "T0" | "T1" | "T2"`；`role` 取值限定 `"feature" | "label" | "neither"`。
2. `term` 格式：`^(LOINC|ICD-10|SNOMED|ATC|自建):(\*|[A-Za-z0-9._\-]+)$`；**本轮只允许使用 `LOINC`、`ICD-10`、`自建` 三个体系**（`SNOMED`/`ATC` 暂缓，CI 白名单拒绝）。
   - `SYSTEM:CODE`：精确绑定一个概念；该 `(system, code)` 必须在本轮标准编码白名单（`data/ontology/coding_allowlist.json`）内且已在术语种子/库中存在。
   - `SYSTEM:*`：多态属性，表示按行值查映射表/术语表；必须存在对应映射机制（见 §3.4）。
3. 本轮 `term` 的最终处理（决策 S1）：
   - **仅** `observation.name`：`LOINC` → `LOINC:*`（按行值查 `OBSERVATION_LOINC` 6 项映射）；
   - `encounter.diagnosis`、`condition.description` 当前是自由文本，**移除 `ICD-10` 绑定并置空 `""`**，在描述中注明“待结构化编码”；不得标 `ICD-10:*` 制造虚假精度；
   - 标准概念仅保留既有 6 个 LOINC（`8480-6/39156-5/4548-4/2160-0/2951-2/718-7`）与 4 个 ICD-10（`C16/C16.0/K25/K29`），不新增标准码；每个标准码须在 `docs/术语编码审核记录.md` 登记审核人/来源/日期。
4. 可新增的 HPCV 绑定：`test_method`、`endo_class`、`atrophy_type` 等**只能**使用 `自建:CODE`；未登记前保持空并通过“未绑定说明”豁免（见 §3.2 WP5 门禁规则）。`reviewed_by/reviewed_at/source_version` 随术语种子记录，无真实审核人签字不得扩充标准码。
5. `CDMAttribute` 新增可选字段（默认空，向后兼容）：
   - `since: str = ""`（引入版本，如 `"3.0"`）
   - `deprecated_at: str = ""`（废弃版本/日期）
   - `replaced_by: str = ""`（替代属性名）
6. `CDMObject` 同样新增 `since/deprecated_at/replaced_by` 可选字段。
7. 对象详情 API 属性返回必须包含：`name,label,dtype,description,source,time_point,role,unit,value_domain,term`。

### 3.2 版本、指纹与 schema 锁

1. `SCHEMA_VERSION`：本轮升级为 `"3.0"`；`SCHEMA_CHANGELOG` 追加 `("3.0", <日期>, <说明>)`。
2. `schema_fingerprint() -> str`：
   - 对 `CDM_OBJECTS`（排序后的 key，含对象 key/label/kind/description/primary_tables 及属性全部字段含 `since/deprecated_at/replaced_by`）+ `CDM_RELATIONS`（全部字段）+ `TASKS` 定义做规范化 JSON：
     - `ensure_ascii=False`、`sort_keys=True`、`separators=(",", ":")`；
     - 返回 `"sha256:" + sha256(canonical_json.encode("utf-8")).hexdigest()`。
   - **不包含** `SCHEMA_CHANGELOG` 文本与 `SCHEMA_VERSION` 本身（避免仅改版本号就改变实现指纹）。
   - **循环导入处理**：`TASKS` 原定义在 `services/hpcv/training.py` 且该模块反向 import `schema.py`；本轮将 `TASKS` 常量上移到 `schema.py`，`training.py` 从 `schema` 导入并保留 `TASKS` 别名及 `available_tasks()` 等既有接口（`get_task()`/`list_tasks()` 行为不变），避免循环导入。`feature_schema` 构造逻辑仍归 `training.py`。
3. `feature_contract_hash(task) -> str`：
   - 对 `{"task": task, "feature_schema": feature_schema}` 做同样规范化 JSON 后 sha256，返回 `"sha256:..."`；
   - `feature_schema` 元素字段：`name, time_point, role, unit, value_domain, term`；
   - 同一 schema 两次计算一致；字段变化即变化。
4. 锁文件 `data/ontology/schema.lock.json`：

```json
{
  "schema_version": "3.0",
  "fingerprint": "sha256:...",
  "updated_at": "2026-12-18"
}
```

5. 生成/更新脚本 `backend/scripts/ontology_lock.py`：
   - `--check`：不写文件，比较当前指纹/版本与锁文件，不一致退出码非 0；
   - `--write`：若指纹与现有锁文件不同，则要求 `SCHEMA_VERSION` 相对锁文件版本发生变化且 `SCHEMA_CHANGELOG` 末尾新增了与当前版本对应的条目，否则拒绝写入并提示流程；
   - 写入后 CI 测试断言锁文件与当前定义一致；
   - 说明：`--write` 为开发辅助脚本，若排期紧张可仅保留 `--check`，由人工按流程更新锁文件，但 CI 门禁 `test_schema_lock_matches` 不可省略。
6. CI 门禁规则：`tests/test_ontology_contracts.py::test_schema_lock_matches` 断言 `lock.schema_version == SCHEMA_VERSION` 且 `lock.fingerprint == schema_fingerprint()`；任何对象/属性/关系/任务变更未更新锁文件即失败。

### 3.3 `CDMRelation` 扩展与关系目录

**数据结构扩展**（`relations.py`）：

```python
@dataclass(frozen=True)
class CDMRelation:
    key: str
    source: str
    target: str                 # 动态边允许 "*"
    label: str
    cardinality: str            # 1:1 / 1:N / N:1 / N:M
    description: str = ""
    soft: bool = False
    resolver_type: str = "fk"   # fk / soft / dynamic
    dynamic: bool = False       # True 时 target 可为 "*"
    propagation: bool = True    # False 表示仅查询边、不参与传播
```

**新增关系边（7 条，总数 28 → 35）**：

> 依据代码实查（决策记录 §四.1）：`hpcv_screening_visits` **没有** `referral_no`，也没有就诊日期列（仅 `batch_id`/`created_at`）；`hpcv_follow_ups.referral_no ↔ hpcv_endoscopies.referral_no` 是本地库中真实可用的桥键（245/245 内镜均命中随访）；`hpcv_treatments.retest_date` 与筛查 `created_at` 无同日或之后匹配（0 条）。因此原方案/规格中的 `screening_endoscopy`、`screening_followup`、`treatment_retest_screening` 解析依据不成立，本轮删除；`condition_term`（自由文本）与 `medication_term`（未核定 ATC/药品编码）依据不足，也删除。

| key | source → target | 基数 | resolver_type | soft | 解析依据 |
|---|---|---|---|---|---|
| `followup_endoscopy` | `referral_followup → endoscopy_exam` | 1:N | soft | True | `referral_followup.referral_no == endoscopy_exam.referral_no` 且非空（**新增的真实桥键**） |
| `endoscopy_label` | `endoscopy_exam → cohort_label` | 1:N | soft | True | `resident_id` 相同 + `label_type=内镜分级` |
| `cohort_label_ads` | `cohort_label → hpcv_cohort` | N:1 | fk | False | `hpcv_cohort.id == cohort_label.resident_id`（`cohort_label.resident_id` 逻辑外键） |
| `patient_governed_record` | `patient → governed_record` | 1:N | soft | True | `governed_records.user_id` 与患者标识归一化匹配（无物理外键） |
| `product_exchange_app` | `data_product → exchange_app` | 1:N | soft | True | `exchange_applications.product_id`（该列无物理外键，故为 soft） |
| `observation_term` | `observation → terminology` | N:M | soft | True | `observation.name` 行值 → `OBSERVATION_LOINC` 6 项映射；**仅查询边**（`propagation=False`） |
| `propagation_event_source` | `propagation_event → *` | N:1 | dynamic | True | `propagation_event.source_object` 解析到任意 CDM 对象；`dynamic=True`、`target="*"` |

> 说明：关系总数由 39 修正为 **35**。原计划的关系数写 39 是基于不存在的桥键与未核定术语边，现已按代码事实纠偏。`tests/test_ontology.py::test_relations_reference_defined_objects` 需对 `dynamic=True` 或 `target == "*"` 的动态边跳过 `target in CDM_OBJECTS` 断言；非动态边仍严格校验。

**边与对象覆盖规则**：

1. 每条关系 `key` 唯一；非动态边 `source/target` 必须在 `CDM_OBJECTS` 中。
2. 每个 CDM 对象必须有 ≥1 条关联边（入边或出边）；确无业务关联的进入 `ISOLATED_EXEMPT: dict[str, str]`（对象 key → 原因），CI 断言其存在于该表且原因非空。
3. 每条非动态关系必须有 `graph.py` 的邻接支持或显式进入 `NEIGHBOR_UNSUPPORTED: dict[str, str]`（key → 原因）；本轮目标为两者皆空（全部支持）。
4. `resolver_type` 与实际解析方式匹配；CI 仅校验声明字段合法性与覆盖，不做动态行为断言（行为由接口测试覆盖）。
5. `propagation=True` 的边参与传播解析；`observation_term` 设为 `propagation=False`（术语映射仅用于查询/问答，不向概念传播临床变更）。

### 3.4 术语种子与数据模型

**种子文件**：`data/ontology/terminology_seed.json`（UTF-8，含审核元数据；`terminology.py` 保留 `_BUILTIN_SEED` 内置兜底；启动时优先加载文件，文件缺失/损坏时回退内置并日志告警，**不得阻塞启动**）。

```json
{
  "concepts": [
    {
      "system": "LOINC",
      "code": "8480-6",
      "display": "收缩压",
      "definition": "跨院特征对齐锚",
      "reviewed_by": "待医学/医保顾问实名核定",
      "reviewed_at": "2026-12-18",
      "source_version": "LOINC 2.80（待复核）",
      "synonyms": [
        {"text": "血压", "lang": "zh", "type": "同义词"},
        {"text": "高压", "lang": "zh", "type": "同义词"}
      ]
    }
  ],
  "relationships": [
    {
      "source": {"system": "ICD-10", "code": "C16.0"},
      "target": {"system": "ICD-10", "code": "C16"},
      "relationship_id": "is-a"
    }
  ],
  "maps": [
    {
      "source": {"system": "自建", "code": "systolic_bp"},
      "target": {"system": "LOINC", "code": "8480-6"},
      "map_type": "等价"
    }
  ]
}
```

> 代码模型 `Concept` 现有字段之外，审核元数据可落在种子 JSON 与 `docs/术语编码审核记录.md`；若落库，仅新增 nullable 列（`reviewed_by/reviewed_at/source_version`）并走 Alembic，或先以文档+种子 JSON 为审核依据（实现选其一，不得跳过审核记录）。示例中的 `reviewed_by` 占位值不得冒充已完成实名审核，上线前由项目负责人指定真实审核人并更新审核记录。

**数量目标（本轮 DoD，维持规模但全部新增概念使用 `自建:`）**：

| 实体 | 当前 | 本轮下限 | 覆盖方向（本轮约束） |
|---|---|---|---|
| 概念 `concepts` | 14 | ≥60 | 既有 6 LOINC + 4 ICD-10 保持不动；其余 ≥46 个新增概念**全部 `system=自建`**：症状、内镜分级、萎缩分型、检测方法、随访状态、慢病风险因素等；不新增标准编码 |
| 同义词 `concept_synonyms` | 28 | ≥150 | 口语表达、简称、英文缩写、历史名（主要挂在自建概念下） |
| 关系 `concept_relationships` | 0 | ≥25 | is-a / part-of / 禁忌 / 诱发 / 检查对应（端点为既有 14 标准概念 + 自建概念，可含自建层级关系） |
| 映射 `concept_maps` | 0 | ≥15 | 端点限定为既有 10 个标准概念（6 LOINC + 4 ICD-10）与自建概念；`OBSERVATION_LOINC` 6 项必须入库；不得映射到未核定编码 |

> 质量兜底（决策记录 S1）：若审核/工时不足，由项目负责人书面批准后可按下限 **概念 ≥35 / 同义词 ≥80 / 关系 ≥8 / 映射 ≥8** 验收；禁止用未审核标准码或虚构映射凑数。所有自建概念也须填写 `docs/术语编码审核记录.md`（内部审核人、依据、日期）。

**编码录入规则**：

1. 标准编码（LOINC/ICD-10/SNOMED/ATC）不得臆造或由 LLM 生成直接入库；本轮**冻结**在既有 6 个 LOINC（`OBSERVATION_LOINC`）与 4 个 ICD-10（`_ICD_SEED`），不新增 ATC/SNOMED；未核定概念一律用 `自建:` 体系表达。标准码扩充须先登记 `docs/术语编码审核记录.md`（编码、标准版本、核对来源、审核人实名与资质、日期）并写入 `data/ontology/coding_allowlist.json`，CI 校验种子/属性 `term` 不得出现白名单外的标准码。
2. `(system, code)` 唯一；同义词 `(concept_id, synonym, lang, type)` 幂等；关系 `(source_id, target_id, relationship_id)` 幂等；映射 `(source_id, target_id, map_type)` 幂等。
3. `concept_maps` 必须包含 `OBSERVATION_LOINC` 的 6 项映射（自建特征名 → LOINC 概念）：
   - `systolic_bp → LOINC:8480-6`、`bmi → LOINC:39156-5`、`hba1c → LOINC:4548-4`、`creatinine → LOINC:2160-0`、`sodium → LOINC:2951-2`、`hemoglobin → LOINC:718-7`。
   - 6 项 LOINC 编码已核对无误；仍需在审核记录中写明单位/标本（如收缩压 mmHg、HbA1c %、肌酐 μmol/L 等）与概念锚定说明。
4. 双时态字段 `effective_time/obsolete_time` 保持可用；种子写入 `effective_time=now(UTC)`，`obsolete_time=NULL`。
5. `terminology.py`：
   - `synonym_expansion(message, db)`：在原同义词基础上加入 `concept_maps` 的本地别名（如特征名/同义词）→规范名；
   - 种子重载/写入后调用 `invalidate_synonym_cache()`；
   - `resolve_term` 支持按 `SYSTEM:CODE` 精确查询。
6. 种子文件加载语义：文件缺失/JSON 损坏 → 回退 `_BUILTIN_SEED` 并日志告警；文件可解析但其中关系/映射引用的 `(system, code)` 不存在 → 抛明确错误并列出具体条目（不静默跳过）。
7. 无对外术语 API 的现状本轮补齐（见 §4.5）。
8. `main.py` 启动时把 `seed_terminology(db)` 与 `init_db()` 分置两个独立 `try/except`，术语种子失败只告警不阻塞服务启动（失败时保留常量降级路径）。

### 3.5 训练任务与清单

**任务注册表**（`TASKS` 常量上移至 `services/ontology/schema.py`，由 `services/hpcv/training.py` 导入并保留 `TASKS`/`available_tasks()` 等既有导出；现有 3 个任务保持兼容）：

| task | 标题 | feature_time_points | label_types | exclude_features |
|---|---|---|---|---|
| `gastric_risk_t0t1` | 胃癌风险分层（T0/T1 特征，防泄漏） | T0, T1 | 感染状态 | `latest_judge/latest_dob_value/latest_dpm_value/test_judge` |
| `gastric_outcome_t0t1` | 胃癌结局预测（T0/T1；结局标签当前 n=0，已登记待回填） | T0, T1 | 胃癌结局 | 同上（不含 `test_judge`） |
| `endo_assist_t2` | 内镜文本→E1-E5 辅助判读（T2 输入可用，仅限判读类任务） | T0, T1, T2 | 内镜分级 | `()` |

**构建规格**：

1. `load_ads_frame(db, task=...)`：读取 `HpcvCohortRecord` 全部列，按 CDM 属性名对齐（含 `resident_id` 对应 `id`）；**必须按任务 `feature_time_points` 裁剪宽表特征列**——ADS 含 `treatment_history`、`endoscopy_flag`、`pathology_flag` 等 T2 feature 列，若整表直接交给 `build_training_dataset` 会触发 `TrainingLeakageError` 导致 T0/T1 预览 500。裁剪掉的 T2 列名放入返回的 `excluded_t2_columns`；`build_training_dataset` 自身的严格抛错语义保持不变（`test_hpcv_training.py` 既有断言不破坏）。
2. `load_labels_frame(db)`：读取 `HpcvLabel` 的 `resident_id,label_type,label_value,status`（经 ORM 类型解密；仅在服务内部使用，不返回 API 明文）。
3. `build_training_dataset_from_db(session, task)`：组合上述两步并调用 `build_training_dataset`。
4. `build_training_dataset(task, ads, labels=None)` 返回值新增：
   - `label_status_counts: dict[str, int]`（按 `status` 计数，基于传入 `labels`；`None` 时为空 dict）；
   - `feature_contract_hash: str`（见 §3.2）；
   - `feature_schema: list[dict]`（每项含 `name,time_point,role,unit,value_domain,term`）。
5. 行为不变：`role="label"` 列永不进特征；仅 `status=="certified"` 标签进入 `y`；无 certified 时 `y` 为空、`n_certified_labels=0`。`n_rows` 为按认证标签可用行过滤后构建出的训练行数（全 prelabel 时为 **0**）；ADS 全量行数另见 `n_ads_rows=1200`。
6. `create_manifest(db, task, dataset, created_by)`：写入 `training_dataset_manifests`，内容为聚合统计与 `feature_schema` JSON，不含行级数据/标签明文；`created_by` 由路由层从登录身份（`Depends` 返回的 actor）取得，**不信任请求体**（DEMO 模式或无法解析身份时记 `anonymous`/`demo`）。

### 3.6 数据库变更（Alembic revision）

新增 revision（`backend/migrations/versions/<rev>_ontology_v3.py`，`down_revision='b3d7f9a1c5e8'`——对应当前 head，实施前以 `alembic heads` 再核对）：

1. `federation_jobs` 新增列（新列与写入 `ontology_version`/`feature_contract_hash` 的代码**同一提交**）：
   - `ontology_version VARCHAR(16) NULL`
   - `feature_contract_hash VARCHAR(80) NULL`
2. `distributed_federation_jobs` 新增列（同上，与联邦新列写入同提交）：
   - `ontology_version VARCHAR(16) NULL`
   - `feature_contract_hash VARCHAR(80) NULL`
2.1 可选（仅当实施政策只读桥接时，可与本 revision 同批加）：`policy_documents` 新增 nullable 列 `kb_id VARCHAR(64) NULL`（保留原 `id` 自增主键与既有列；`eeg_policy`/`imaging_policy` 暂不建外键）。不做政策桥接则不加此列。
3. 新表 `training_dataset_manifests`：

| 列 | 类型 | 约束 |
|---|---|---|
| `id` | Integer | PK, autoincrement |
| `task` | String(64) | NOT NULL, index |
| `ontology_version` | String(16) | NOT NULL |
| `feature_contract_hash` | String(80) | NOT NULL |
| `dataset_version` | String(32) | NULL |
| `n_rows` | Integer | NOT NULL, default 0 |
| `n_features` | Integer | NOT NULL, default 0 |
| `n_certified_labels` | Integer | NOT NULL, default 0 |
| `feature_schema` | Text | NOT NULL（JSON 字符串） |
| `created_by` | String(64) | NOT NULL, default `""` |
| `created_at` | DateTime | NOT NULL, default UTC now |

4. `models.py` 同步模型/列定义；`tests/test_schema_consistency.py` 必须通过。
5. 迁移需在 `backend/yibao.db` 的副本上演练 `alembic upgrade head`，验证旧数据保留、可启动、关键接口正常。

---

## 4. 接口规格

### 4.0 通用约定

- 前缀：`/api/ontology`；JSON UTF-8；字段命名 snake_case。
- 鉴权沿用现有依赖（最终口径见决策记录）：
  - 目录/元信息/关系/术语读/规则读：`SessionDep`（登录会话）；
  - 邻接查询：`require_roles("doctor", "regulator", "operator", "hospital_admin")`（现有行为）；
  - 训练预览、训练清单写、**训练清单读（按权限收紧）**：`require_roles("doctor", "regulator", "operator", "hospital_admin")`；
  - **居民队列图**：`require_roles("doctor", "regulator", "hospital_admin")`（**不含 `operator`**），并叠加居民授权校验、成功读取审计、限流、字段最小化（见 §4.4.2）；
  - **`POST /api/hpcv/pipeline/run`**：收紧为 `require_roles("operator", "regulator")` 并写审计日志（须与 §5.4 的 `simulate_double=False` 同批上线）；
  - 术语种子重载：`require_roles("operator", "regulator")`；
  - 越权沿用现有 403 行为与 `AccessDenialLog` 审计记录（`require_roles` 自动记录）。
- **`DEMO_MODE` 行为说明（重要）**：当前 `settings.DEMO_MODE` 默认 `true` 且线上部署未显式关闭；`deps.require_roles`/`require_session`/`SessionDep` 在演示模式下会直接放行并返回演示身份。因此：
  - 新端点的权限测试必须在 `DEMO_MODE=false` + 有效/无效角色 token 下验证 401/403/200；演示模式下权限不生效是既有全站行为，不得把它当作“已鉴权”；
  - 居民图额外叠加授权校验、限流与字段最小化（在 DEMO 模式也生效），降低匿名可遍历风险；
  - 线上是否关闭 `DEMO_MODE` 及既有 HPCV 接口鉴权加固列为后续工单（见决策记录 §五），不阻塞本轮 DoD 但必须在验收报告如实披露。
- 错误格式：`HTTPException(status_code, detail="中文说明")`：
  - 404：对象/任务/概念/居民不存在；403：角色不足；409：非法状态迁移/冲突；422：参数校验失败。
- 向后兼容：旧响应字段不删除、不改名；只新增字段（如 `supported/notes/schema_version/relations/actions`）。

### 4.1 对象详情扩展

`GET /api/ontology/objects/{object_key}`

响应（在现有基础上新增，示例）：

```json
{
  "key": "cohort_label",
  "label": "队列标注",
  "description": "...",
  "kind": "entity",
  "primary_tables": ["hpcv_labels"],
  "schema_version": "3.0",
  "attributes": [
    {
      "name": "status",
      "label": "可用性状态",
      "dtype": "string",
      "description": "prelabel/annotated/arbitrating/certified——训练集构建器仅接受 certified",
      "source": "hpcv_labels.status",
      "time_point": "",
      "role": "neither",
      "unit": "",
      "value_domain": "",
      "term": ""
    }
  ],
  "relations_out": [
    {"key": "cohort_label_ads", "target": "hpcv_cohort", "label": "同步导出", "cardinality": "N:1", "soft": false}
  ],
  "relations_in": [
    {"key": "cohort_resident_label", "source": "cohort_resident", "label": "队列标注", "cardinality": "1:N", "soft": false}
  ]
}
```

- `relations_out/relations_in` 条目可选新增 `resolver_type`、`dynamic`。
- 对象不存在返回 404。

### 4.2 本体元信息

`GET /api/ontology/meta`

```json
{
  "schema_version": "3.0",
  "fingerprint": "sha256:...",
  "counts": {"objects": 31, "attributes": 260, "relations": 35},
  "changelog": [
    {"version": "1.0", "date": "2026-12-04", "notes": "..."},
    {"version": "3.0", "date": "2026-12-18", "notes": "..."}
  ]
}
```

- 权限：登录会话（`SessionDep`）。
- `counts.attributes` 为全部对象属性总数；`counts.relations` 为 `len(CDM_RELATIONS)`。

### 4.3 训练契约 API

#### 4.3.1 `GET /api/ontology/training/tasks`

- 权限：登录会话。
- 响应：

```json
{
  "ontology_version": "3.0",
  "tasks": [
    {
      "key": "gastric_risk_t0t1",
      "title": "胃癌风险分层（T0/T1 特征，防泄漏）",
      "feature_time_points": ["T0", "T1"],
      "label_types": ["感染状态"],
      "exclude_features": ["latest_judge", "latest_dob_value", "latest_dpm_value", "test_judge"]
    }
  ]
}
```

#### 4.3.2 `GET /api/ontology/training/tasks/{task}/preview`

- 权限：`require_roles("doctor","regulator","operator","hospital_admin")`（`DEMO_MODE=false` 下验证 403）。
- 路径参数：`task` 必须在 `TASKS` 中，否则 404 `detail="未知训练任务：{task}"`。
- 行为：只读从 DB 构建数据集，返回聚合与 schema；**不返回** `X`/`y` 行数据、`resident_id` 列表或标签明文（不得返回任何行级数据）。响应体设体积上限，聚合结果可做短时缓存/按会话限流，避免重复构建 1200 行宽表导致 DoS。
- 响应（以本地演示库全 `prelabel` 为例）：

```json
{
  "task": "gastric_risk_t0t1",
  "title": "胃癌风险分层（T0/T1 特征，防泄漏）",
  "ontology_version": "3.0",
  "feature_contract_hash": "sha256:...",
  "n_ads_rows": 1200,
  "n_rows": 0,
  "n_features": 17,
  "n_certified_labels": 0,
  "label_status_counts": {"prelabel": 1200, "annotated": 0, "arbitrating": 0, "certified": 0},
  "label_gap": "认证标签 0/1200（全部 prelabel）；训练集 y 为空——数据缺口如实披露",
  "feature_schema": [
    {"name": "age_group", "time_point": "T0", "role": "feature", "unit": "", "value_domain": "", "term": ""}
  ],
  "excluded_t2_columns": ["treatment_history", "endoscopy_flag", "pathology_flag"],
  "leakage_check": "passed"
}
```

- 说明：
  - `n_ads_rows`：ADS 总行数（本地 1200）；`n_rows`：构建结果 `X` 的**可训练行数**（按 `status=="certified"` 可用标签过滤后；全 prelabel 时为 **0**，不得写成 1200）；
  - `n_features`：特征列数；
  - `label_status_counts`：按传入 `labels` 的 `status` 计数；无标签数据时为空对象 `{}`；
  - `label_gap`：当 `n_certified_labels == 0` 时给出明确缺口说明；否则可为 `""` 或就绪说明；
  - `feature_schema` 字段完整包含 `name,time_point,role,unit,value_domain,term`；
  - `excluded_t2_columns`：因任务时点白名单被裁剪的 T2 feature 列（T0/T1 任务非空，`endo_assist_t2` 可为空），不得把 T2 列静默带入或在 `load_ads_frame` 处报错 500；
  - `leakage_check`：裁剪后仍经 builder 时点/角色校验，通过为 `"passed"`。

#### 4.3.3 `POST /api/ontology/training/manifests`

- 权限：`require_roles("doctor","regulator","operator","hospital_admin")`；写操作加限流。
- 请求体（不再信任客户端传入的 `created_by`；如兼容旧客户端可忽略该字段）：

```json
{"task": "gastric_risk_t0t1", "dataset_version": "GV1.0"}
```

- 行为：服务端按当前 `SCHEMA_VERSION` 从 DB 构建数据集（只读）并写入 manifest 快照；`created_by` 取当前登录身份（`actor["public_id"]`，演示模式或缺失时记 `"anonymous"`/`"demo"`）；返回 201/200（实现任选其一，建议 201）：

```json
{
  "id": 1,
  "task": "gastric_risk_t0t1",
  "ontology_version": "3.0",
  "feature_contract_hash": "sha256:...",
  "dataset_version": "GV1.0",
  "n_rows": 0,
  "n_features": 17,
  "n_certified_labels": 0,
  "feature_schema": [...],
  "created_by": "demo",
  "created_at": "2026-12-18T12:00:00+00:00"
}
```

- 任务未知 404；非法请求 422；`n_rows` 口径同 §4.3.2（全 prelabel 为 0）。

#### 4.3.4 `GET /api/ontology/training/manifests?task=&limit=`

- 权限：**与预览一致**，`require_roles("doctor","regulator","operator","hospital_admin")`（原“登录会话”默认已按决策 S3 收紧）；`limit` 默认 20，范围 1–100。
- 响应：`{"items": [manifest...]}`，按 `created_at desc, id desc`；仅含聚合快照与 `created_by`，不含行级数据。

### 4.4 图与邻接 API

#### 4.4.1 `GET /api/ontology/objects/{object_key}/neighbors/{ref}`（扩展）

- 权限：现状 `require_roles("doctor","regulator","operator","hospital_admin")`。
- `object_key` 不存在 → 404（现有）。
- 响应（旧字段 `nodes/edges/counts/relations_used` 与类型**一律保留**，仅新增 `supported/notes/reason`）：

```json
{
  "nodes": [
    {"id": "screening_visit:S1", "object": "screening_visit", "object_label": "筛查检测", "ref": "S1", "label": "...", "summary": "...", "date": ""}
  ],
  "edges": [
    {"source": "cohort_resident:R1", "target": "screening_visit:S1", "relation": "cohort_resident_screening_visit"}
  ],
  "counts": {"screening_visit": 1},
  "relations_used": ["cohort_resident_screening_visit"],
  "supported": true,
  "reason": "",
  "notes": []
}
```

- 语义固定（决策 Q5）：
  - 未实现对象：`supported=false`、`reason="邻接解析尚未实现"`（固定中文，不含模块名/SQL/表名/堆栈），`nodes=[]`、`edges=[]`；
  - 已实现但实例不存在/无关联：HTTP 200，`nodes=[]`、`supported=true`、`notes` 可含固定文案 `"对象实例不存在或无关联实例"`；
  - 前端判断必须用 `supported !== false`（兼容旧后端缺少该字段时视为已支持），不得用 `!supported` 把旧后端 `undefined` 误判为未实现；
  - 增加旧响应结构快照测试（字段集合/类型不回归）。
- 邻接节点每类上限沿用 `MAX_NODES_PER_TYPE = 50`。

**对象 → 邻接解析规格（本轮必须全部 supported=true）**：

| 对象 | 返回邻居（关系 key） |
|---|---|
| `patient` | 委托 `patient_graph`（现有 10 类患者归属对象） |
| `hospital` | `hospital_encounter`（按名称软关联）、`hospital_node`、`hospital_job` |
| `encounter` | `patient_encounter`（入）、`encounter_condition`（出） |
| `condition`/`medication` | 回指对应患者/就诊；本轮无术语边（`condition.description` 为自由文本、药品编码未核定），`notes` 说明“未建立术语绑定” |
| `observation` | 回指对应患者/就诊 + `observation_term`（按 `OBSERVATION_LOINC` 6 项映射返回绑定概念节点；未命中则空 + `notes`） |
| `eeg_session`/`imaging_study`/`cancer_assessment`/`archive_document`/`archive_record`/`archive_attachment`/`coverage`/`authorization` | 现有回指患者（`_OWNER_MODELS`）+ 关系边映射 |
| `archive_record`/`archive_document` | `document_record` 等现有边 |
| `policy` | `eeg_policy`、`imaging_policy`（soft；按 `policy_link_count` 留痕，无实例返回空 + notes） |
| `data_product` | `product_transaction` 下游、`product_exchange_app` |
| `transaction` | `product_transaction` 上游 + `transaction_payment` 下游 |
| `payment_order` | `transaction_payment` 回指交易 |
| `federation_job` | `hospital_job`、`node_job`（经 `distributed_job_updates`） |
| `federated_node` | `hospital_node` 回指医院、`node_job` |
| `propagation_event` | `propagation_event_source`：按 `source_object` 解析目标对象节点（动态边） |
| `exchange_app` | `product_exchange_app` 回指产品 |
| `governed_record` | `patient_governed_record` 回指患者 |
| `terminology` | 作为概念节点集合；仅按 `observation_term` 返回被绑定的 `observation` 对象（无绑定则空 + `notes` 说明） |
| `cohort_resident` | 6 条出边：`cohort_resident_screening_visit`、`cohort_resident_endoscopy`、`cohort_resident_treatment`、`cohort_resident_followup`、`cohort_resident_label`、`cohort_resident_cohort`；可选 `?types=` 过滤（实现可选，非强制） |
| `screening_visit` | 仅入边回指居民（`cohort_resident_screening_visit`）；原 `screening_endoscopy`/`screening_followup` 因无 `referral_no` 桥键已删除，`notes` 可说明“筛查与内镜/随访无直接桥键” |
| `endoscopy_exam` | 入边回指居民 + `followup_endoscopy` 入边（经 `referral_no`）+ `endoscopy_label` 出边 |
| `cohort_label` | 入边回指居民 + `endoscopy_label` 入边 + `cohort_label_ads` 出边 |
| `eradication_treatment` | 仅入边回指居民（`cohort_resident_treatment`）；复查与筛查无可靠时间桥键，不建边 |
| `referral_followup` | 入边回指居民 + `followup_endoscopy` 出边（经 `referral_no`） |
| `hpcv_cohort` | 入边 `cohort_resident_cohort` + `cohort_label_ads` 入边 |

#### 4.4.2 `GET /api/ontology/residents/{resident_id}/graph`（新增）

**最终决议（Q3 + S4）**：本轮 HPCV 为单院合成队列，`HpcvResident` 及各 HPCV 表没有 `hospital_id`/`user_id` 租户列，**无法做租户过滤**，规格如实写明而不增加无效条件；安全靠权限收紧 + 授权校验 + 审计 + 限流 + 字段最小化。`HPCV000001…` 为连续可枚举 ID，必须正视。

- **权限**：`require_roles("doctor", "regulator", "hospital_admin")`——**不含 `operator`**；403 走统一越权处理（`require_roles` 自动落 `AccessDenialLog`）。`DEMO_MODE=false` 下验证 401/403/200；演示模式下的放行风险见 §4.0，不改变本端点自身的安全叠加。
- **居民数据使用授权校验（在 DEMO 模式也生效）**：读取 `hpcv_consents` 中该居民 `consent_type="datause"` 记录；无记录或 `granted=false` → 返回 **403**，固定文案 `"居民未授权数据使用，禁止查询"`（不区分“不存在/未授权”以外的细节，也不泄露其他字段）。本地库中 `datause` 未授权 9 人，可用于真实测试。
- **随访授权过滤**：若该居民 `consent_type="followup"` 未授权（`granted=false` 或无记录），响应中**不返回** `referral_followup` 节点及依赖它的 `followup_endoscopy` 边，`notes` 固定提示 `"居民未授权随访数据"`。本地库 `followup` 未授权 9 人。
- **成功读取审计（在 DEMO 模式也生效）**：每次允许的读取（含返回空结果）写一条只追加的访问审计记录（复用 `AccessDenialLog` 或新增轻量审计表/日志，记录 actor public_id、role、resident_id、时间、结果计数；**不记录**姓名/年龄/诊断/病理/标签原文等 PHI，`resident_id` 为伪匿名编号）；按合规要求先落审计再返回，审计写入失败返回 500，避免“无痕读取”。
- **限流**：按会话/来源 IP 限流（默认 30 次/分钟，滑动窗口或令牌桶，进程内实现即可），超限返回 **429**，固定文案 `"请求过于频繁，请稍后再试"`。限流同样不因 `DEMO_MODE` 失效。
- **字段最小化**：
  - 节点只返回：伪匿名居民 ID（`HPCV...`）、对象类型、对象 ID、时间（有则按脱敏日期精度）、状态/分级码（如 `endoscopy_class` 可返回 `E1–E5`，`cohort_label` 只返回 `label_type` 与 `status`，**不返回 `label_value` 明文**）；
  - **不返回** `age`/`gender`/`community_code`/`district_code`、`diagnosis_text`、`pathology_text`、`regimen` 等敏感/自由文本；`summary` 使用固定通用文案（如“筛查检测记录”“内镜检查记录”“队列标注（状态：prelabel）”），不拼接自由文本；
  - `notes` 只用固定中文提示，不含模块名、SQL、表名或异常堆栈。
- **行为**：按 `resident_id` 组装 HPCV 专病链图；居民不存在 404；不提供居民列表接口。
- **节点**：`cohort_resident`（1）、`screening_visit`（上限 50）、`endoscopy_exam`（上限 50）、`eradication_treatment`（上限 50）、`referral_followup`（上限 50，且须随访授权）、`cohort_label`（上限 50，`cohort_label` 入边同理按居民）、`hpcv_cohort`（1 个，若存在）。
- **边**：各对象与居民的主边 + `followup_endoscopy`（`referral_no` 匹配，随访未授权则不加）+ `endoscopy_label`（同居民 + `label_type=内镜分级`）+ `cohort_label_ads`（`resident_id` 对齐）；原 `screening_endoscopy`/`screening_followup`/`treatment_retest_screening` 已按代码事实删除。
- 响应结构与 neighbors 一致（`nodes/edges/counts/relations_used/supported/notes`），`supported=true`。
- 边生成约束：仅当两端节点都在本次返回的节点集合内才添加边，避免悬空边。
- 性能：本地演示数据下 p95 < 500ms（同步/异步 SQL 按现有风格实现，避免 N+1 循环逐条查询）。

**可选延伸（不纳入 DoD，决策 Q4/S2）**：若主线 WP 完成后有余力，以独立小提交实现政策对象只读桥接（`services/policy_seed.py` + `provenance=demo_kb`），仅把 `data/policy_knowledge.json` 的 12 篇**公开**演示政策写入 `policy_documents`（映射：字符串 `policy_00x` → 预留 `kb_id` 或按标题幂等，`id` 用自增数字序号，`tags` 逗号连接且 `≤200` 字符，`publish_date` 解析为日期）；**不**与 `eeg_policy`/`imaging_policy` 建临床边、**不**写患者匹配、**不**冒充权威政策原文。时间紧直接不做。该延伸不改变 `policy` 邻接的 `supported=true` 兜底语义（仅计数/空结果 + notes）。

### 4.5 术语 API

#### 4.5.1 `GET /api/ontology/terminology/search?q=&system=&limit=`

- 权限：登录会话；`q` 必填，`len(q.strip()) >= 1`（不满足 422），`limit` 默认 20，最大 100。
- 匹配：规范名/编码/同义词子串匹配（大小写不敏感），可按 `system` 精确过滤；按“精确规范名/编码 > 同义词命中 > 子串”排序，结果去重。
- 响应：

```json
{
  "total": 1,
  "items": [
    {
      "id": 12,
      "system": "自建",
      "code": "SYM-EPIGASTRIC-PAIN",
      "display": "上腹痛",
      "definition": "HPCV 症状因子口语表达",
      "synonyms": ["胃痛", "心口痛", "上腹部疼痛"]
    }
  ]
}
```

#### 4.5.2 `GET /api/ontology/terminology/concepts/{concept_id}`

- 权限：登录会话；不存在 404。
- 响应：

```json
{
  "id": 12,
  "system": "自建",
  "code": "SYM-EPIGASTRIC-PAIN",
  "display": "上腹痛",
  "definition": "...",
  "effective_time": "2026-12-18T00:00:00+00:00",
  "obsolete_time": null,
  "synonyms": [{"synonym": "胃痛", "lang": "zh", "type": "同义词"}],
  "relationships_out": [
    {"relationship_id": "is-a", "target": {"id": 3, "system": "ICD-10", "code": "K29", "display": "慢性胃炎"}}
  ],
  "relationships_in": [],
  "maps_out": [
    {"map_type": "等价", "target": {"id": 1, "system": "LOINC", "code": "8480-6", "display": "收缩压"}}
  ],
  "maps_in": []
}
```

#### 4.5.3 `GET /api/ontology/terminology/maps?source=&target=`

- 权限：登录会话；`source`/`target` 可选，格式 `SYSTEM:CODE`；格式非法 422。
- 响应：

```json
{
  "items": [
    {
      "map_type": "等价",
      "source": {"system": "自建", "code": "systolic_bp", "display": "收缩压特征"},
      "target": {"system": "LOINC", "code": "8480-6", "display": "收缩压"}
    }
  ]
}
```

#### 4.5.4 `POST /api/ontology/terminology/seed`

- 权限：`require_roles("operator","regulator")`；403 越权（审计由 `require_roles` 写入）。
- 请求体：无或 `{}`。
- 行为：幂等加载种子（概念/同义词/关系/映射），写入/跳过统计；写后调用 `invalidate_synonym_cache()`；响应可附加 `reviewed_missing`（若审核元数据缺失提示，不阻塞）。
- 种子内标准码只能来自既有白名单（6 LOINC + 4 ICD-10），其余新增概念 `system="自建"`；违反白名单返回 400 并指出条目，不写入。
- 响应：

```json
{
  "created": 0,
  "skipped": 14,
  "synonyms_created": 0,
  "synonyms_skipped": 28,
  "relationships_created": 0,
  "relationships_skipped": 0,
  "maps_created": 6,
  "maps_skipped": 0
}
```

### 4.6 传播 API

#### 4.6.1 `GET /api/ontology/propagation/rules`（扩展）

- 权限：登录会话。
- 每条规则新增 `relations`（关系 key 列表）、`actions`（动作 key 列表）：

```json
[
  {
    "event_type": "screening.positive",
    "source_object": "screening_visit",
    "label": "筛查阳性",
    "description": "筛查阳性 → 标记复核并通知所属居民（筛查与内镜/随访无直接桥键）",
    "relations": ["cohort_resident_screening_visit"],
    "actions": ["flag_review", "notify"]
  }
]
```

#### 4.6.2 `GET /api/ontology/actions`

- 权限：登录会话。
- 响应：

```json
{
  "actions": [
    {"key": "update", "label": "实际变更", "description": "引擎直接落库（applied=true）", "requires_review": false},
    {"key": "flag_review", "label": "标记复核", "description": "记录受影响对象，由人工/下游处理", "requires_review": true},
    {"key": "notify", "label": "通知留痕", "description": "仅记录与通知，不改业务数据", "requires_review": false}
  ]
}
```

#### 4.6.3 `POST /api/ontology/propagation/events`

- 权限：保持现状（登录会话）；行为扩展：
  - **目录规则事件（10 条）**：`source_object` 由 `EVENT_SOURCE_OBJECT[event_type]` + `:{source_ref}` 生成，必须为合法 CDM key；
  - **动态注册 resolver 的事件**：`conflict.adjudicated`、`triage.reviewed`、`rule.activated/retired/rejected` 等由模块在运行时写入 `propagation._RESOLVERS`，其源对象前缀不是 CDM key（库中已有 `conflict:` 事件）；`EVENT_SOURCE_OBJECT` 只约束目录规则，对这些事件沿用既有 `prefix:ref` 逻辑，**不得一刀切断言其在 `CDM_OBJECTS` 中而打断既有业务流程**。可给规则/事件标注 `source_cdm=false` 以显式区分；
  - 未知事件类型（未在目录且无已注册 resolver）/源对象不存在/受影响为空 → 404（保持现状）；
  - 响应字段沿用 `propagation._event_dict`（含 `source_object,payload,affected,affected_count,status,prev_hash,event_hash,created_at`）。

#### 4.6.4 `GET /api/ontology/propagation/events/verify`

- 权限：登录会话。
- 行为：取全部事件（或 `limit` 可选，默认最近 200 条，需覆盖全链时实现可全量），按 **`(seq if seq is not None else -1, created_at, id)`** 升序计算链连续性（无 seq 的旧事件排在前面，避免把 `seq=1` 旧事件排到无 seq 事件之后误报断链），返回：

```json
{"valid": true, "count": 1, "broken_at": null}
```

- 链断时 `valid=false`，`broken_at` 为断裂处事件 id（首条 prev_hash 不匹配时为第一条 id）；
- **兼容性**：现有 6 处调用/测试断言 `verify_chain(...) is True`。保留 `verify_chain(events) -> bool` 签名与返回值不变，新增 `verify_chain_report(events) -> dict`（`{valid,count,broken_at}`）供 API 使用；两者共用同一排序逻辑。API 实现不得改变 `verify_chain` 返回类型。

---

## 5. 业务规则规格

### 5.1 邻接与 `supported`

1. `graph.neighbors(db, object_key, ref)` 首先校验 `object_key in CDM_OBJECTS`（由路由层 404 处理）；内部按 `NEIGHBOR_RESOLVERS` 注册表分派。
2. 若对象未注册 resolver：返回 `supported=false`、`reason="邻接解析尚未实现"`、空 nodes/edges（兜底；本轮 CI 断言不存在此类对象，除非在 `NEIGHBOR_UNSUPPORTED` 中说明）。
3. 已注册 resolver 返回空结果时：`supported=true`，`notes` 可解释（如无转诊单号/无关联实例），不得让调用方误判为“功能未实现”。
4. 节点/边去重：同 id 节点只保留一次；边按 `(source,target,relation)` 去重；仅保留两端都在 nodes 中的边。
5. 软关联匹配规则（全部基于代码中真实存在的列）：
   - `followup_endoscopy`：`endoscopy_exam.referral_no == referral_followup.referral_no` 且 `referral_no != ""`（本地库 245/245 内镜可命中）；
   - `endoscopy_label`：同 `resident_id` 且 `cohort_label.label_type == "内镜分级"`；
   - `cohort_label_ads`：`hpcv_cohort.id == cohort_label.resident_id`；
   - `patient_governed_record`：`governed_records.user_id` 与患者标识归一化匹配（无物理外键，`soft=true`）；
   - `product_exchange_app`：`exchange_applications.product_id == data_product.id`（该列无物理外键，`soft=true`）；
   - `observation_term`：`observation.name` 行值规范化后命中 `OBSERVATION_LOINC` 6 项之一（如 `systolic_bp`/`bmi`/`hba1c`/`creatinine`/`sodium`/`hemoglobin`，大小写/别名归一化），只查映射表，不写库。
   - **已删除**（解析依据不成立，不得实现/不得声明）：`screening_endoscopy`、`screening_followup`（`hpcv_screening_visits` 无 `referral_no`）、`treatment_retest_screening`（`retest_date` 与筛查 `created_at` 实测 0 条匹配）、`condition_term`/`medication_term`（自由文本/编码未核定）。

### 5.2 传播规则目录（≥10 条）

| # | event_type | source_object | relations（声明的边） | actions | 受影响对象与行为 |
|---|---|---|---|---|---|
| 1 | `encounter.cancelled` | `encounter` | `encounter_condition`, `patient_medication`, `patient_eeg`, `patient_imaging`, `patient_authorization` | `flag_review`, `notify` | 沿用现有：诊断/同日用药/检查复核、相关授权通知 |
| 2 | `patient.transferred` | `patient` | `patient_authorization`, `patient_encounter`, `hospital_node` | `update`, `flag_review`, `notify` | 沿用现有：归属医院更新、授权复核、目标医院节点通知 |
| 3 | `authorization.revoked` | `authorization` | `patient_authorization` | `notify`, `flag_review` | 沿用现有：患者通知、同数据域授权复核 |
| 4 | `product.delisted` | `data_product` | `product_transaction`, `transaction_payment` | `update`, `flag_review`, `notify` | 沿用现有：产品下架更新、已成交交易复核、支付通知 |
| 5 | `cohort.merged` | `cohort_resident` | `()`（自身状态更新） | `update` | 沿用现有：队列居民主索引更新（合并日志留痕） |
| 6 | `cohort.consent_withdrawn` | `cohort_resident` | `cohort_resident_cohort` | `update`（授权台账）, `notify`, `flag_review` | 沿用现有：授权撤回、居民通知、ADS 待下一版本重跑移除 |
| 7 | `screening.positive` | `screening_visit` | `cohort_resident_screening_visit`（入边回指居民） | `flag_review`, `notify` | 所属居民标记复核/通知；筛查无 `referral_no` 与日期桥键，不直接圈内镜/随访（`note` 说明） |
| 8 | `endoscopy.graded` | `endoscopy_exam` | `endoscopy_label`, `followup_endoscopy` | `flag_review` | 同居民内镜分级标注标记待复核；经 `referral_no` 关联的随访标记复核（存在则加） |
| 9 | `label.certified` | `cohort_label` | `cohort_label_ads`, `cohort_resident_label`, `endoscopy_label` | `flag_review`, `notify` | ADS 导出标记复核；居民、关联内镜通知 |
| 10 | `treatment.completed` | `eradication_treatment` | `cohort_resident_treatment` | `flag_review`, `notify` | 所属居民标记复核/通知；治疗复查与筛查无可靠桥键，不直接圈筛查记录（`note` 说明） |

**规则约束**：

1. `EVENT_SOURCE_OBJECT` 为**目录规则事件**类型 → canonical CDM key 的唯一映射（上述 #1–#10）；`execute_event` 对目录事件按映射生成 `source_object = f"{canonical_key}:{source_ref}"`。动态注册 resolver 的事件（如 `conflict.adjudicated`、`triage.reviewed`、`rule.activated/retired/rejected`，以及历史 `conflict:` 前缀事件）沿用既有 `prefix:ref` 逻辑，不要求前缀在 `CDM_OBJECTS`；无映射且无已注册 resolver 的事件返回 None → 路由 404。
2. 规则 `source_object` 必须在 `CDM_OBJECTS`；`relations` 中每个 key 必须在 `CDM_RELATIONS`；当 `relations` 非空时，至少一条边的 `source` 或 `target` 等于 `source_object`；`actions` 必须是动作目录子集。
3. 新规则（#7–#10）默认只允许 `flag_review`/`notify`（不改临床核心值）；`update` 仅用于已上线且测试覆盖的规则。
4. 每条规则由独立 resolver 解析受影响对象并返回 `affected` 列表（结构 `{object,ref,action,note,applied}`），`resolve()`/`_run_resolver(apply=False)` 必须零写入。
5. `execute_event` 在应用变更后写入 `PropagationEvent` 并入 `hash_chain`；目录规则的 `source_object` 生成格式 `f"{canonical_key}:{source_ref}"`。
6. `verify_chain(events) -> bool` 保留原签名与布尔返回；新增 `verify_chain_report(events) -> dict`（`{valid,count,broken_at}`）供 API 使用；排序键统一为 `(seq if seq is not None else -1, created_at, id)`；`broken_at` 为断裂处事件 id（首条不匹配 prev_hash 则为第一条 id）。
7. 现有动态 resolver 注册（模块导入时写 `propagation._RESOLVERS`）必须保持可用；新增测试覆盖“目录事件规范 source_object + 动态事件兼容”两类路径。

### 5.3 动作目录

| key | label | 语义 | `applied` |
|---|---|---|---|
| `update` | 实际变更 | 引擎直接落库（白名单规则内） | true（实际写入） |
| `flag_review` | 标记复核 | 记录受影响对象，由人工/下游流程处理 | false |
| `notify` | 通知留痕 | 记录通知，不改业务数据 | false |

### 5.4 标签状态机与 ADS 单口径

**状态迁移表（最终决议 S5：严格状态机）**：

| 当前状态 | 允许迁移到 |
|---|---|
| `prelabel` | `arbitrating`（进入人工复核队列） |
| `annotated` | `arbitrating`（重新提交仲裁） |
| `arbitrating` | `certified`（approve）、`annotated`（reject） |
| `certified` | （无，终态） |

- 服务层函数：`validate_transition(current: str, nxt: str) -> None`（非法抛 `ValueError` 或专用异常）；`arbitrate_label` 中：
  - `approve` **只允许** 当前状态 `arbitrating` → `certified`；其他状态 409；
  - `reject` **只允许** 当前状态 `arbitrating` → `annotated`；其他状态 409；
  - 审核人身份必须取自登录 token（`actor["public_id"]`），不信任请求体中的 `reviewer_id`（如 `"AR-01"`）。
- **管线修复（防模拟认证漏洞）**：
  - `build_labels(..., simulate_double: bool = False)`：默认值由 `True` 改为 `False`；`simulate_double=True` 仅允许在显式测试/演练调用中传入，且生成的演练标签必须带模拟水印/独立库，**不得进入线上演示库**；`simulate_double=False` 时返回 `prelabel`。
  - `run_and_verify` → `run_pipeline` → `build_labels` 链路固定 `simulate_double=False`；`POST /api/hpcv/pipeline/run` 收紧为 `require_roles("operator","regulator")` 并写审计日志，且必须与默认值修复同一提交上线（`DEMO_MODE=true` 时角色守卫会放行，不能只靠鉴权）。
  - `persist_pipeline` 重跑时**不得删除/覆盖**已 `certified` 或 `arbitrating` 的标签（只重建可重建的预标/未认证部分；保留并跳过人工审核态），避免一次重跑把认证结果或待仲裁项清空。
  - 进入人工复核队列的标签（`label_class=="A"`、双标分歧 `disagree=True`、感染状态 `S4` 灰区）初态置 `arbitrating`；其余真实路径置 `prelabel`；不自动产生 `certified`。
  - `build_labels` 属初始状态生成，不逐条走 `validate_transition`，但状态值必须属于四态枚举且遵守上述分流。
  - 测试需要 `certified` 标签时由 fixture 直接注入（或显式走 `arbitrating → approve`），不通过线上管线生成；现有 `test_arbitrate_downgrade_writes_final_value` 取 `label_value=="E5"` 标签的做法需改为 fixture 注入 `arbitrating` 状态（否则严格状态机下会 409）。
- `sync_ads_from_label(db, label)`：
  - 仅 `label_type in {"感染状态", "内镜分级"}` 且 `status == "certified"` 时，把 `label.label_value` 写入 `ads_hpcv_gv10.infection_state` / `endoscopy_class`；
  - `arbitrate_label` approve 路径调用该函数（保持现有回写行为）；
  - `build_ads` 构造 ADS 时，`infection_state` 取值优先级：**同居民 `status=="certified"` 的感染状态标签 `label_value` > `states` 预标值**；`endoscopy_class` 同理优先认证的内镜分级标签值，缺失回退原规则值；
  - 保证“仲裁 approve → 重跑管线 `build_ads`”不丢失认证终值；`build_ads` 改动后需全量运行 `test_hpcv_*` 回归。
- **数据诚信**：线上演示库保持 `0/1445 prelabel`，不写入伪造 certified 数据；`label_gap` 如实显示缺口。本地 `triage_items` 当前只有 5 条 `health_alert`、无 HPCV 项，且无 HPCV 仲裁测试数据前现场不要演示“仲裁成功”；训练闭环在测试 fixture/CI/独立 sandbox 中验证（带“模拟数据”标识），不写线上库。外部真实双标证据（外院 100 例 κ=0.9085、5 例仲裁，行级不出院）在验收报告中与本地 0/1445 严格区分表述。

### 5.5 术语与同义词规则

1. 种子加载优先读 `data/ontology/terminology_seed.json`；文件缺失/JSON 损坏时回退内置 `_BUILTIN_SEED` 并日志告警（不阻塞启动）；文件可解析但关系/映射引用的概念不存在时抛明确错误并列出条目（不静默跳过）。
2. 幂等键：
   - 概念 `(system, code)`；
   - 同义词 `(concept_id, synonym, lang, type)`；
   - 关系 `(source_id, target_id, relationship_id)`；
   - 映射 `(source_id, target_id, map_type)`。
3. 引用完整性：种子关系/映射中的 `(system, code)` 必须在同批/库内概念中存在，否则加载失败并报出具体条目（不静默跳过）；标准码必须落在 `coding_allowlist.json`（既有 6 LOINC + 4 ICD-10），其余概念 `system="自建"`。
4. 搜索匹配大小写不敏感；中文子串直接匹配；结果排序按“规范名/编码精确 > 同义词精确 > 子串命中”，同分按 `system, code` 升序；结果去重。
5. `synonym_expansion` 追加原始命中的规范名、映射别名对应规范名；保留原消息语义；表为空/异常零副作用。
6. `concept_maps` 中 `OBSERVATION_LOINC` 6 项必须存在（各带单位/标本说明与审核记录），供 `observation.name`（`LOINC:*`）按行值解析。
7. 审核留痕：`docs/术语编码审核记录.md` 逐条记录 `system/code/display`、标准版本、核对来源、审核人实名与资质、日期；`data/ontology/coding_allowlist.json` 为机器可读白名单（含 6 LOINC + 4 ICD-10 及审核状态）；未审核/占位审核人的标准码不得入库，禁止用 LLM 生成编码直接入库。
8. 其他知识库/问答约束沿用：答案可溯源、不确定明确说明“知识库未覆盖”、固定免责声明；知识库慢路失败不阻塞、降级快路。

---

## 6. 前端规格（`/ontology`）

### 6.1 路由与结构

- 路由：`/ontology`（现有页面改造，保留登录/RBAC 行为）。
- 顶部：标题 + 概要（`schema_version / fingerprint 短显示 / 对象数 / 关系数`）+ 数据加载错误提示。
- Tab 分区（默认选中「对象与契约」）：

| Tab | 内容 | 主要接口 |
|---|---|---|
| 对象与契约 | 对象列表 + 详情属性表（新增契约列）+ 关系入/出边（可点击查询邻接）+ Schema 版本/指纹 | `/api/ontology/objects`, `/objects/{key}`, `/objects/{key}/neighbors/{ref}`, `/meta` |
| 关系与图 | 患者跨域图谱（现有）、HPCV 队列图（输入/选择 `resident_id` + 可视化；仅展示/调用对 `doctor`/`regulator`/`hospital_admin` 开放的居民图，`operator` 或 403/429 时展示错误提示）、邻接查询结果列表（`supported === false` 才提示未实现） | `/api/ontology/patients/{id}/graph`, `/api/ontology/residents/{id}/graph`, neighbors |
| 训练契约 | 任务列表 + 选择任务 → 预览统计卡（ADS 行数 `n_ads_rows`/可训练行数 `n_rows`/特征数/认证标签数/标签状态分布）、`label_gap` 警告、特征 schema 表格（T0/T1/T2 与 role 徽章）、`excluded_t2_columns`、`leakage_check`、`feature_contract_hash` | `/api/ontology/training/tasks`, `/training/tasks/{task}/preview` |
| 术语映射 | 搜索框 + 系统过滤 + 结果列表；点击查看概念详情（同义词/关系/映射）；写权重载按钮仅 `operator`/`regulator` 角色可见（`useUser`） | `/api/ontology/terminology/search`, `/concepts/{id}`, `/maps`, `/seed` |
| 变更传播 | 规则下拉（展示 `relations` 路径与 `actions` 标签）、源对象引用输入、可选 payload JSON、执行按钮、结果表（`source_object`/受影响对象/存证哈希）、事件列表、验证事件链按钮（`valid/count/broken_at`） | `/api/ontology/propagation/rules`, `/actions`, `/propagation/events`, `/events/verify` |
| 扩展能力 | 保留现有 Ask-数链、回写分级、标杆场景 KPI、证据透明 | 现有接口 |

### 6.2 对象属性表列规格

列顺序建议：属性名 / 中文名 / 类型 / 训练契约 / 单位 / 值域 / 术语绑定 / 权威来源。

- 训练契约：`time_point` 非空显示徽章（T0/T1/T2 不同颜色），`role` 非 neither 显示徽章（feature 蓝 / label 橙）；`neither` 可显示 `—`。
- 术语绑定：`term` 非空显示等宽标签；空显示 `—`。
- 长文本截断/ tooltip 或展开查看 `description`。

### 6.3 交互与状态

1. 所有异步请求：loading 态（现有 `Loader2` 风格）、错误态（展示后端 `detail` 或通用失败提示）、空态（“暂无数据”）。
2. 邻接未实现判断用 `supported === false`（不得写 `!supported`）：为 `false` 时显示提示条“该对象邻接查询暂未实现：{reason}”，不显示空图；`supported === true` 但 `nodes` 为空时展示空态与 `notes`。
3. 训练预览 `n_certified_labels == 0`：用醒目但不误导的提示展示 `label_gap`，不得隐藏；`leakage_check` 以通过/失败标签展示；`n_rows` 显示为可训练行数（全 prelabel 为 0），不得把 `n_ads_rows` 误标成训练行数。
4. 术语重载按钮：仅角色 `operator` / `regulator` 可见；成功后刷新搜索/详情数据并提示 created/skipped 数量；失败展示错误。
5. 传播执行：loading 防重复点击；成功后刷新事件列表并展示结果；`source_object` 以等宽字体显示；验证结果 `valid=false` 时高亮 `broken_at`。
6. 所有新增接口失败不应导致整页白屏（区域级错误处理；保留现有其他 Tab 可用）。

### 6.4 前端类型与 API 函数（`frontend/src/lib/api.ts`）

类型扩展/新增：

- `OntologyAttribute` 增加 `time_point, role, unit, value_domain, term`；
- `OntologyMeta`、`TrainingTask`、`TrainingPreview`（含 `n_ads_rows`/`n_rows`/`label_status_counts`/`excluded_t2_columns`/`feature_contract_hash`）、`TrainingManifest`、`TerminologyConcept`、`TerminologyConceptDetail`、`TerminologyMapRow`、`ResidentGraph`、`PropagationRule` 扩展 `relations/actions`、`ActionSpec`、`ChainVerify`、neighbors 响应 `supported/reason/notes`。

函数（命名可微调，但页面必须存在对应调用）：

- `getOntologyMeta()`
- `getTrainingTasks()`
- `getTrainingPreview(task)`
- `createTrainingManifest(payload)` / `listTrainingManifests(params)`（页面展示 manifest 列表为可选项，时间紧可不做前端页面，接口保留）
- `getOntologyResidentGraph(residentId)`
- `getOntologyNeighbors(objectKey, ref)`（如现有无独立函数则新增）
- `searchTerminology(params)` / `getTerminologyConcept(id)` / `getTerminologyMaps(params)` / `reseedTerminology()`
- `getPropagationActions()` / `verifyPropagationEvents()`

### 6.5 构建与兼容

- 本地 Windows 验证：`cd frontend; $env:NEXT_DISABLE_STANDALONE='1'; $env:NEXT_PUBLIC_API_URL=''; $env:ENABLE_API_PROXY='1'; pnpm build` 成功；
- CI 走 Linux `pnpm build`（含 standalone）；
- 不新增重型依赖，继续使用现有 `echarts` / `lucide-react` / Tailwind；
- 原有页面功能（Ask、回写分级、标杆 KPI、证据透明）保持可用。

---

## 7. 非功能要求

| 类别 | 要求 |
|---|---|
| 兼容性 | 旧 API 字段不删不改名（邻接仅增 `supported/reason/notes`）；`verify_chain()` 保持 `-> bool`；DB 迁移通过 Alembic，`test_schema_consistency` 通过；旧库里未迁移数据可读（新列 nullable） |
| 性能 | 本地演示数据（1200 居民/1653 筛查/245 内镜/1653 随访/1445 标注）下：`resident_graph`、`cohort_resident` 邻接 p95 < 500ms；`training preview` < 1s；每类节点上限 50 防止爆炸；预览响应体有上限、居民图限流 30 次/分 |
| 安全 | 训练预览/清单仅聚合，无行级数据/标签明文；训练清单读/写、预览限定四角色；居民图限定 `doctor/regulator/hospital_admin` + `datause` 授权校验 + 成功审计 + 限流 + 字段最小化（不返 age/gender/community/district/诊断病理原文/label_value 明文）；术语 seed 仅 `operator/regulator`；不记录 PHI 到日志；`DEMO_MODE=true` 的 RBAC 绕过风险在验收报告如实披露，权限测试在 `DEMO_MODE=false` 下验证 |
| 可观测性 | 关键失败（种子加载、预览、传播 resolver、验链、居民图审计/限流）记录中文日志；API 错误 detail 清晰且为固定中文，不含模块名/SQL/表名/堆栈 |
| 测试 | 新增/扩展测试全绿；全量 pytest 覆盖率 ≥63%（目标 ≥74%）；前端 build 通过 |
| 数据诚信 | 未认证标签不入训练（`y` 空如实返回）；`build_labels` 默认 `simulate_double=False`，线上永不生成模拟 certified；测试/演示 fixture 与线上演示库分离且带“模拟数据”标识；标准编码仅用白名单既有 10 个，其余 `自建:` 并有审核记录 |
| 代码规范 | 中文 commit、中文注释说明设计意图；遵循现有路由/服务/测试风格 |

---

## 8. 验收标准与测试矩阵

### 8.1 工作包 DoD

| WP | DoD |
|---|---|
| WP1 | 对象详情含 5 契约字段 + `schema_version`；`/meta`、`/training/tasks`、`/preview` 可用；预览不含行级数据/`resident_id`/`label_value` 原文；`load_ads_frame` 按任务裁剪 T2 列并返回 `excluded_t2_columns`；`n_rows` 为可训练行数（全 prelabel 为 0）、`n_ads_rows=1200`；角色 403（`DEMO_MODE=false` 实测）；哈希稳定；测试通过 |
| WP2 | 关系 **35** 条且无孤立对象（动态边覆盖，测试对 `dynamic/target="*"` 跳过）；`neighbors` 全对象 supported=true，旧字段结构快照通过，`supported=false` 兜底语义正确；`followup_endoscopy` 245/245 命中；`resident_graph` 多跳正确，仅 `doctor/regulator/hospital_admin`，`datause` 未授权 403、`followup` 未授权不返随访、成功审计落库、429 限流、字段最小化断言通过、404 正确、耗时达标；测试通过 |
| WP3 | 规则 ≥10 条且含 `relations/actions`；10 条目录规则 `source_object` 全部合法 key；动态事件（`conflict.adjudicated`/`triage.reviewed`/`rule.*`）兼容不被破坏；`/actions` 与 `/events/verify` 可用；`verify_chain() -> bool` 兼容保留，排序键 `(seq if seq is not None else -1, created_at, id)`；新旧规则测试通过 |
| WP4 | 种子达到数量下限（≥60/150/25/15，新增概念全 `自建:`；标准码仅既有 6 LOINC + 4 ICD-10）；`docs/术语编码审核记录.md` 与 `coding_allowlist.json` 落盘；引用完整性校验（缺失回退 vs 引用缺失抛错区分）；术语 API 4 个 + 权限；仅 `observation.name="LOINC:*"`，`encounter.diagnosis`/`condition.description` 留空；Ask 同义词扩展命中映射 |
| WP5 | `SCHEMA_VERSION=3.0`（同步修改 `test_ontology_schema_version` 硬断言）；`TASKS` 上移 `schema.py` 无循环导入；指纹/锁文件/`--check` 可用；四类 CI 门禁通过；Alembic 迁移（`down_revision='b3d7f9a1c5e8'`）在旧库副本演练成功；manifest 写/读限四角色且 `created_by` 取登录身份；联邦新列与写入同提交；`test_schema_consistency` 通过 |
| WP6 | **防伪造**：`build_labels` 默认 `simulate_double=False`，`run_and_verify`/`/pipeline/run` 固定 False，`/pipeline/run` 限 `operator/regulator` 并审计，`persist_pipeline` 重跑不删 `certified`/`arbitrating`；**状态机**：仅 `arbitrating→certified/annotated`，非法迁移 409，审核人取自 token；approve 后 ADS 更新；重跑 `build_ads` 保留认证终值；`/preview` 如实显示 0 certified；现有仲裁测试改为 fixture 注入 `arbitrating`；全量 `test_hpcv_*` 回归通过 |
| WP7 | `/ontology` 6 个 Tab + 交互符合 §6（`supported === false` 判断、`n_rows` 口径、居民图角色/403 提示）；本地 build/线上 200；无白屏；旧能力保留 |
| WP8 | 验收报告落盘（含 `DEMO_MODE=true` 风险披露、本地 0/1445 与外院 100 例外部证据严格区分、术语审核状态）；CI success、Deploy success；线上复验清单全部通过并记录证据；可选政策桥接如未做须在报告说明 |

### 8.2 测试矩阵

| 测试文件 | 类型 | 关键用例 | 门禁 |
|---|---|---|---|
| `tests/test_ontology.py`（扩） | 单测/API | 契约字段返回、`/meta`、关系合法性、对象连通/豁免、术语对象测试 | 必过 |
| `tests/test_ontology_contracts.py`（新） | 静态契约 | 列级覆盖（含白名单理由）、关系 resolver 覆盖、term 格式/存在性、标准编码白名单（仅 6 LOINC + 4 ICD-10，自由文本 term 为空）、schema 锁/版本、任务契约、规范字段枚举 | 必过 |
| `tests/test_ontology_training_api.py`（新） | API/集成 | tasks 列表；preview 200/404/403（`DEMO_MODE=false`）；T0/T1 预览不因 T2 列 500 且 `excluded_t2_columns` 非空；`n_rows=0`/`n_ads_rows=1200`；空 certified 如实；`label_gap`；哈希稳定/变化；manifest POST/GET 四角色 + `created_by` 取自登录身份 + 列表 GET 非登录会话被拒；不泄漏行数据/`resident_id`；响应体量上限 | 必过 |
| `tests/test_ontology_terminology.py`（新） | 单测/API | 种子幂等；文件缺失回退内置 vs 引用缺失抛错；关系/映射引用完整性；白名单拒未核定标准码；search 排序/过滤/校验；concept 详情；maps；seed 权限；`synonym_expansion` 命中映射 | 必过 |
| `tests/test_ontology_propagation.py`（新） | 单测/API | 10 条规则元数据校验；目录规则 `EVENT_SOURCE_OBJECT` 合法；动态 resolver 事件（`conflict.adjudicated`/`triage.reviewed`/`rule.*` 与历史 `conflict:` 事件）仍可执行；dry-run 零写；4 条新规则执行入链；source_object 规范；verify 通过/断链检测；`verify_chain` 仍返回 bool；排序含无 `seq` 旧事件不误报 | 必过 |
| `tests/test_ontology_graph.py`（新） | API/集成 | 全对象 neighbors `supported`/`reason`/`notes` 与旧字段快照；`followup_endoscopy` 桥键命中；HPCV 多跳路径与边两端存在；resident graph 200/404/403（`operator` 403）；`datause` 未授权 403；`followup` 未授权无随访节点；成功读取落审计；429 限流；节点字段最小化（无 age/gender/community/diagnosis_text/pathology_text/label_value 明文）；性能基准打印 | 必过 |
| `tests/test_hpcv_training.py`（改） | 单测 | 新返回字段（`label_status_counts`、`feature_contract_hash`、`feature_schema`）不破坏既有断言；`load_ads_frame` 裁剪 T2 列且 builder 严格抛错仍在 | 必过 |
| `tests/test_hpcv_label_state.py`（新） | 单测/API | 迁移表合法/非法；arbitrate 仅 `arbitrating` 可 approve/reject，其余 409；审核人取自 token；`build_labels` 默认 `simulate_double=False`；`/pipeline/run` 限权；`persist_pipeline` 重跑不删 certified/arbitrating；approve 同步 ADS；`build_ads` 优先认证标签；reject→annotated；fixture 注入 certified 训练闭环（带模拟标识） | 必过 |
| `tests/test_schema_consistency.py`（沿用） | 迁移 | Alembic head 与 models 一致 | 必过 |
| 全量 `pytest -q` | 回归 | 全部测试 + 覆盖率 ≥63% | CI |
| 前端 `pnpm build` | 构建 | Next.js standalone 构建成功（CI） | CI |
| 线上 smoke | 手工/脚本 | 见 §8.3 | 发布验收 |

### 8.3 上线后复验清单（带浏览器 UA）

1. `GET /api/health` → 200；
2. `GET /api/ontology/meta` → `schema_version == "3.0"`、`fingerprint` 非空、`counts.relations == 35`；
3. `GET /api/ontology/objects/cohort_label` → 属性含 `time_point/role/value_domain`，顶层 `schema_version`；`encounter.diagnosis`/`condition.description` 的 `term` 为空，`observation.name` 为 `LOINC:*`；
4. `GET /api/ontology/training/tasks` → 3 个任务；
5. `GET /api/ontology/training/tasks/gastric_risk_t0t1/preview` → `leakage_check == "passed"`、`n_certified_labels == 0`、`n_rows == 0`、`n_ads_rows == 1200`、`excluded_t2_columns` 非空、`label_gap` 含 `prelabel`、`feature_contract_hash` 以 `sha256:` 开头；
6. `GET /api/ontology/terminology/search?q=胃痛` → 命中含同义词概念；
7. `GET /api/ontology/terminology/maps?source=自建:systolic_bp` → 命中 `LOINC:8480-6`；
8. `GET /api/ontology/propagation/rules` → ≥10 条，每条含 `relations/actions`；确认不再出现 `screening_endoscopy`/`screening_followup`/`treatment_retest_screening`/`condition_term`/`medication_term`；
9. `GET /api/ontology/actions` → 3 个动作；
10. `GET /api/ontology/propagation/events/verify` → `valid=true`；既有 `conflict:` 等动态事件仍可正常执行；
11. `GET /api/ontology/residents/<真实ID>/graph`：授权居民（如 `HPCV000001`）带 `doctor/regulator/hospital_admin` 会话 → `supported=true`、含 `followup_endoscopy`/`endoscopy_label`/`cohort_label_ads` 边且无敏感字段明文；`operator` 会话在 `DEMO_MODE=false` 下 403；`datause` 未授权居民（本地 9 人之一）403；重复请求触发 429；成功访问产生审计记录。线上当前 `DEMO_MODE=true`，角色 403 在本地/独立环境以 `DEMO_MODE=false` 验证并在报告如实说明；
12. `GET /ontology` 与 `GET /knowledge` → 200；页面构建 chunk 含新增模块标识（如“训练契约”“术语映射”）；
13. 线上库复核：`hpcv_labels` 仍为 1445 条全 `prelabel`（`certified=0`）；触发一次 `/pipeline/run`（若执行）不得产生任何 `certified`；默认不在线上重跑管线；
14. 记录上述结果到 `docs/本体升级验收报告.md`。

---

## 9. 已决策事项（原待确认事项，2026-12-18 专家团 + 决策模型裁定）

> 评审过程、专家意见摘要、两轮决策模型裁定与代码事实核对见 `docs/本体升级决策记录.md`。以下六项**已拍板**，实施以此为准。

| # | 事项 | 最终决议 | 关键约束 / 依据 |
|---|---|---|---|
| 1 | 标准术语编码范围与审核人 | 本轮不新增标准编码：标准概念冻结在既有 6 个 LOINC（`OBSERVATION_LOINC` 直接映射）与 4 个 ICD-10；新增概念全部 `自建:`；不引入 SNOMED/ATC；`encounter.diagnosis`、`condition.description` 为自由文本，**移除 `ICD-10` 绑定并留空**；仅 `observation.name` 保留 `LOINC:*`；建立 `docs/术语编码审核记录.md` + `data/ontology/coding_allowlist.json`，标准码须医学/医保顾问实名校定后方可增加；LLM 不得直接生成编码入库。数量下限维持 ≥60/150/25/15，不足时经负责人书面批准可降为 ≥35/80/8/8，禁止凑数 | 临床术语专家 + 决策模型第 1 轮 A（0.92）、第 2 轮 S1 A（0.90）；自由文本标 `ICD-10:*` 属虚假精度 |
| 2 | 训练预览与清单权限 | 预览、manifest 写、**manifest 读**均为 `require_roles("doctor","regulator","operator","hospital_admin")`；`created_by` 服务端取登录身份、不信任请求体；预览仅返回聚合/schema，禁止行级数据与标签明文，并有响应体量上限/短缓存/限流 | 第 1 轮 A（0.90）、第 2 轮 S3 A（0.92 收紧读权限）；红队 + 合规专家 |
| 3 | HPCV 居民图权限 | 仅 `doctor/regulator/hospital_admin`（**不含 `operator`**）；叠加：`hpcv_consents.datause` 未授权 403、`followup` 未授权不返随访节点、成功读取审计（无 PHI）、限流 30 次/分（429）、节点字段最小化（不返 age/gender/community/district/诊断病理原文/`label_value` 明文）；不提供居民列表；单院合成队列无租户列，**如实说明无法租户过滤**，不伪造医院过滤；`DEMO_MODE=true` 的 RBAC 放行风险写入报告并另立工单 | 第 1 轮 A（0.78）、第 2 轮 S4 A（0.93）；合规安全专家 + 红队 |
| 4 | 政策对象与知识库打通 | 降级为**可选延伸（不纳入 DoD）**：核心 WP 完成后如余力，独立小提交做只读桥接 `provenance=demo_kb`（12 篇公开演示政策写入 `policy_documents`，预留 nullable `kb_id`）；不与 EEG/影像 `policy` 建临床边、不写患者匹配、不冒充权威政策原文；时间紧直接不做 | 第 1 轮 A（0.88）、第 2 轮 S2 A（0.88）；临床专家反对硬连、红队认为可砍、架构师评估 0.5–1 人日 |
| 5 | 旧邻接响应兼容 | 只增字段：保留 `nodes/edges/counts/relations_used` 字段与类型，新增 `supported/reason/notes`；`supported=false` 仅表示未实现（固定中文原因，不含模块/SQL/表名/堆栈），空结果=`supported=true`+`notes`；前端用 `supported !== false` 判断；补旧响应结构快照测试 | 第 1 轮 A（0.95）；全体一致 + 红队缺省语义 + 合规固定文案 |
| 6 | 真实标签认证安排 | 线上保持 `0/1445 prelabel` 诚实披露，不伪造；先修管线：`build_labels` 默认 `simulate_double=False`，`run_and_verify`/重跑固定 False，`POST /pipeline/run` 限 `operator/regulator` 并审计，`persist_pipeline` 重跑不删 `certified`/`arbitrating`；状态机严格：进入人工队列（A 类/分歧/S4）置 `arbitrating`，approve 仅 `arbitrating→certified`、reject 仅 `arbitrating→annotated`，非法 409，审核人取自 token；训练闭环仅在测试 fixture/CI/独立 sandbox 验证并标“模拟数据”；外院 100 例 κ=0.9085 作为外部证据，不与本地 0/1445 混淆；现场不承诺“补认证截图” | 第 1 轮 A（0.93）、第 2 轮 S5 A（0.95）；临床专家 + 合规专家 + 红队 + 架构师一致指出代码漏洞 |

**仍待外部确认/后续跟进（不阻塞本轮 DoD）**：真实医学/医保顾问实名签署术语审核记录；线上 `DEMO_MODE` 是否关闭与既有 HPCV 接口鉴权加固工单；真实人工双标/认证导入（医院授权、双账号 token 身份）；多院数据时的租户隔离；政策对象正式打通。

---

## 10. 变更记录

| 日期 | 版本 | 变更 |
|---|---|---|
| 2026-12-18 | v1.0 | 首版：依据 `docs/本体升级方案.md` 形成完整技术规格，细化模型/接口/业务规则/前端/非功能/验收/测试矩阵 |
| 2026-12-18 | v1.1 | 专家团 + 决策模型评审后定稿：§9 改为已拍板六项决议；关系边 39→35（删无桥键边、增 `followup_endoscopy`、删术语软边、`product_exchange_app` 改 soft）；T0/T1 预览裁剪 T2 列、`n_rows` 口径修正为 0；`build_labels` 默认 `simulate_double=False` 与 `/pipeline/run` 提权、严格状态机纳入 WP6；`verify_chain` 保留布尔签名并新增 report、排序键修正；`TASKS` 上移 `schema.py` 避免循环导入；邻接 `supported/reason/notes` 语义与前端 `!== false` 判断；manifest 读收紧四角色、`created_by` 取登录身份；居民图三角色 + 授权校验/审计/限流/字段最小化；术语仅 `observation.name="LOINC:*"`、自由文本留空、新增审核记录与白名单；政策桥接降为可选延伸；补充 `DEMO_MODE=true` 风险披露与验收/测试矩阵修订 |
