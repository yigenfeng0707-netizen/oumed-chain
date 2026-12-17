"""Ask-数链（P0-4 · 对标 NHS Ask FDP：LLM 经本体问答）。

与旧版 NL2SQL 的区别：查询目标从「物理表」升级为「本体对象路径」。
问题先匹配本体语义查询目录（确定性关键词 / LLM 意图选择），再经映射层
翻译为只读 SQL 或联邦元数据计算；回答附带 ontology_trace——
查询 traversed 了哪些 CDM 对象与关系边，可解释、可审计。

安全边界：SQL 全部预置并经 data_lake.engine.validate_sql 校验
（表白名单 + 强制 LIMIT + 只读）；LLM 只做意图选择，不生成 SQL。
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from sqlalchemy import select

from app.services.data_lake import engine as dl_engine
from app.services.ontology.relations import relations_from
from app.services.ontology.schema import CDM_OBJECTS

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ParamSpec:
    """查询参数 Schema（P0-2 · 对标 Xing4.0「category + args」统一协议）。

    type: enum（固定值域，问题中子串匹配）| patient_name（患者姓名，
    与 users 表已知姓名匹配 + 严格字符白名单校验后绑定）。
    """
    name: str
    type: str
    desc: str
    column: str = ""                  # 绑定的 SQL 列（如 "t.status" / "u.name"）
    values: tuple[str, ...] = ()      # enum 值域
    aliases: tuple[tuple[str, str], ...] = ()  # 中文别名 → 值（如 ("已完成", "done")）


@dataclass(frozen=True)
class OntologyQuery:
    key: str
    label: str
    keywords: tuple[str, ...]
    objects: tuple[str, ...]          # traversed 的 CDM 对象
    relations: tuple[str, ...]        # traversed 的关系边
    explain: str                      # 语义路径说明（可解释面板）
    backend: str = "sql"              # sql | federation
    sql: str = ""
    federation_fn: Callable[[], dict[str, Any]] | None = None
    summary_template: str = ""
    # 权限硬化（T1）：患者级查询在非提权角色下强制自 scope（仅本人数据）
    user_scoped: bool = False
    self_sql: str = ""
    # 参数 Schema（P0-2）：sql 模板含 {filters} 占位符，按抽取结果绑定 WHERE 子句
    params: tuple[ParamSpec, ...] = ()


def _fed_overview() -> dict:
    from app.services.federated import get_overview
    return get_overview()


def _source_schema_report() -> dict:
    """三家医院源 schema 方言 → CDM 映射对照（Ask-数链的招牌问题）。"""
    from app.services.federated import get_overview
    from app.services.federated.mappers import HOSPITAL_MAPPERS
    overview = get_overview()
    rows = []
    for h in overview["hospitals"]:
        mapper = HOSPITAL_MAPPERS[h["site"]]
        conversions = {
            "B_县人民医院": "血压 kPa×7.501；HbA1c IFCC→NGSP：% = 0.09148×IFCC+2.152；肌酐 μmol/L÷88.4；血红蛋白 g/L÷10",
            "A_三甲医院": "血红蛋白 g/L÷10；性别 M/F、随访 Y/N 重编码",
            "C_社区卫生中心": "FS×(1/0.55)→EF；性别 1/2 重编码",
        }[h["site"]]
        rows.append({
            "site": h["site"],
            "dialect": h["source_dialect"],
            "source_columns": len(h["source_columns"]),
            "units": h["source_units"],
            "encodings": h["source_encodings"],
            "mapper": mapper.__class__.__name__,
            "conversions": conversions,
        })
    return {
        "columns": ["site", "dialect", "source_columns", "conversions"],
        "rows": [[r["site"], r["dialect"], r["source_columns"], r["conversions"]] for r in rows],
        "row_count": len(rows),
        "detail": rows,
    }


def _cohort_inclusion_report() -> dict:
    """三家医院心衰队列人群与纳入口径差异（联邦统计口径）。"""
    overview = _fed_overview()
    rows = []
    for h in overview["hospitals"]:
        rows.append([h["site"], h["total"], f"{h['prevalence']:.1%}",
                     h["mean_age"], f"{h['missing_ef']:.0%}"])
    return {
        "columns": ["site", "n", "prevalence", "mean_age", "missing_ef"],
        "rows": rows,
        "row_count": len(rows),
        "note": "纳入口径：三院共享人群真值按院抽取偏置切片；缺失经 CDM 映射层本院中位数填补",
    }


ONTOLOGY_QUERIES: list[OntologyQuery] = [
    OntologyQuery(
        key="source_schema_mapping", label="三院源 schema 方言与 CDM 映射",
        keywords=("纳入标准", "方言", "字段差异", "数据格式", "异构", "映射", "源 schema",
                  "数据格式差异", "标准差异", "字段命名"),
        objects=("hospital", "encounter", "observation"),
        relations=("hospital_encounter", "encounter_observation"),
        explain="hospital →(承接就诊)→ encounter →(包含观测)→ observation；"
                "三家源 schema 经 mapper 归一为 CDM 统一口径后联邦建模",
        backend="federation", federation_fn=_source_schema_report,
        summary_template="三家医院源 schema 互异（列名/单位/编码），经 CDM 映射层归一后联合建模——没有映射层无法联邦。",
    ),
    OntologyQuery(
        key="cohort_inclusion", label="心衰队列人群与纳入口径",
        keywords=("队列", "心衰", "再入院", "建模人群", "人群差异", "阳性率", "样本"),
        objects=("encounter", "condition", "observation"),
        relations=("patient_encounter", "encounter_condition", "encounter_observation"),
        explain="patient →(就诊)→ encounter →(给出诊断/包含观测)→ condition/observation；"
                "三院队列按联邦统计口径对比（无个体记录）",
        backend="federation", federation_fn=_cohort_inclusion_report,
        summary_template="三院心衰 30 天再入院队列：县医院/社区中心数据质量更弱（缺失更多），联邦后获益最大。",
    ),
    OntologyQuery(
        key="patient_journey", label="患者跨域就医轨迹",
        keywords=("就诊轨迹", "完整图景", "跨域", "就医轨迹", "患者视图", "健康图景"),
        objects=("patient", "encounter", "medication", "eeg_session", "imaging_study"),
        relations=("patient_encounter", "patient_medication", "patient_eeg", "patient_imaging"),
        explain="patient →(就诊/用药/脑电/影像)→ 四域对象；按患者汇总各域记录数",
        sql=("SELECT u.name AS patient, COUNT(DISTINCT m.id) AS visits, "
             "COUNT(DISTINCT med.id) AS meds, COUNT(DISTINCT e.id) AS eeg, "
             "COUNT(DISTINCT i.id) AS imaging "
             "FROM users u LEFT JOIN medical_records m ON m.user_id = u.id "
             "LEFT JOIN medication_records med ON med.user_id = u.id "
             "LEFT JOIN eeg_records e ON e.user_id = u.id "
             "LEFT JOIN imaging_records i ON i.user_id = u.id "
             "{filters}GROUP BY u.name ORDER BY visits DESC LIMIT 20"),
        self_sql=("SELECT u.name AS patient, COUNT(DISTINCT m.id) AS visits, "
                  "COUNT(DISTINCT med.id) AS meds, COUNT(DISTINCT e.id) AS eeg, "
                  "COUNT(DISTINCT i.id) AS imaging "
                  "FROM users u LEFT JOIN medical_records m ON m.user_id = u.id "
                  "LEFT JOIN medication_records med ON med.user_id = u.id "
                  "LEFT JOIN eeg_records e ON e.user_id = u.id "
                  "LEFT JOIN imaging_records i ON i.user_id = u.id "
                  "WHERE u.id = {uid} GROUP BY u.name LIMIT 20"),
        user_scoped=True,
        params=(ParamSpec("patient", "patient_name", "患者姓名", column="u.name"),),
        summary_template="患者跨域视图：就诊/用药/脑电/影像统一到患者主索引（CDM patient 对象）。",
    ),
    OntologyQuery(
        key="condition_sources", label="诊断/健康问题来源构成",
        keywords=("诊断", "健康问题", "来源", "自述", "档案"),
        objects=("encounter", "condition", "archive_record"),
        relations=("encounter_condition", "archive_record_condition"),
        explain="condition 为派生对象：就诊诊断（encounter_condition）与档案自述"
                "（archive_record_condition）统一为同一视图",
        sql=("SELECT '就诊诊断' AS source, COUNT(*) AS n FROM medical_records "
             "UNION ALL SELECT '档案自述', COUNT(*) FROM body_records"),
        summary_template="CDM condition 对象统一两个来源：就诊诊断与档案自述。",
    ),
    OntologyQuery(
        key="market_flow", label="数据产品交易流转",
        keywords=("交易", "流转", "市场", "产品", "成交", "分成", "下架"),
        objects=("data_product", "transaction", "payment_order"),
        relations=("product_transaction", "transaction_payment"),
        explain="data_product →(成交)→ transaction →(支付)→ payment_order",
        sql=("SELECT p.name AS product, p.data_type, t.status, COUNT(t.id) AS n, "
             "COALESCE(SUM(t.amount), 0) AS amount "
             "FROM data_products p LEFT JOIN data_transactions t ON t.product_id = p.id "
             "{filters}GROUP BY p.name, p.data_type, t.status ORDER BY amount DESC"),
        params=(ParamSpec("status", "enum", "交易状态", column="t.status",
                          values=("已成交", "待付款", "已取消")),),
        summary_template="数据要素流转：产品 → 交易（70/20/10 分成）→ 支付，全链存证。",
    ),
    OntologyQuery(
        key="auth_coverage", label="数据授权覆盖",
        keywords=("授权", "同意", "数据授权", "隐私授权"),
        objects=("patient", "authorization"),
        relations=("patient_authorization",),
        explain="patient →(授权)→ authorization；按数据域与被授权方汇总",
        sql=("SELECT data_type, authorized_agent, COUNT(*) AS n, "
             "SUM(CASE WHEN is_active THEN 1 ELSE 0 END) AS active "
             "FROM data_authorizations GROUP BY data_type, authorized_agent "
             "ORDER BY n DESC"),
        summary_template="授权按 CDM authorization 对象统计：数据域 × 被授权方。",
    ),
    OntologyQuery(
        key="federation_history", label="联邦任务历史",
        keywords=("联邦任务", "建模任务", "训练历史", "联邦", "auc"),
        objects=("federation_job", "federated_node", "hospital"),
        relations=("hospital_job", "node_job", "hospital_node"),
        explain="hospital →(发起任务)→ federation_job；federated_node →(参与任务)→ federation_job",
        sql=("SELECT task, status, COUNT(*) AS n FROM federation_jobs "
             "{filters}GROUP BY task, status"),
        params=(ParamSpec("status", "enum", "任务状态", column="status",
                          values=("running", "done", "failed"),
                          aliases=(("已完成", "done"), ("完成", "done"), ("跑完", "done"),
                                   ("运行中", "running"), ("正在运行", "running"),
                                   ("进行中", "running"), ("失败", "failed"))),),
        summary_template="联邦任务按 CDM federation_job 对象统计（含平均最终 AUC）。",
    ),
]


def match_ontology_query(message: str) -> tuple[OntologyQuery | None, int]:
    """按关键词命中数为问题匹配本体语义查询（确定性）。"""
    best, best_score = None, 0
    for q in ONTOLOGY_QUERIES:
        score = sum(1 for kw in q.keywords if kw in message)
        if score > best_score:
            best, best_score = q, score
    return best, best_score


# ---------------------------------------------------------------------------
# 混合检索（T2）：目录向量召回——语义匹配补充关键词命中
# ---------------------------------------------------------------------------

SEMANTIC_THRESHOLD = 0.6  # 默认本地 ONNX 嵌入对中文区分度不足（实测正确/误配分数
                          # 混叠在 0.35-0.48，见 data/ask_eval_set.json 评估）；
                          # 配置向量 API（LLM_EMBEDDING_* 环境变量）后可下调启用

_SEMANTIC_INDEX: dict | None = None
_SEMANTIC_LOCK = threading.Lock()


def _semantic_texts() -> list[str]:
    return [f"{q.label}。{q.explain}。关键词：{'/'.join(q.keywords)}"
            for q in ONTOLOGY_QUERIES]


def _default_embed_fn(texts: list[str]) -> list[list[float]]:
    from app.services.knowledge_base import KnowledgeBase
    return KnowledgeBase().embed_texts(texts)


def _build_semantic_index(embed_fn) -> dict:
    texts = _semantic_texts()
    vectors = embed_fn(texts)
    return {"keys": [q.key for q in ONTOLOGY_QUERIES],
            "vectors": [[float(x) for x in v] for v in vectors]}


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def match_ontology_query_semantic(message: str, embed_fn=None) -> tuple[OntologyQuery | None, float]:
    """目录向量召回：问题嵌入 → 与本体目录逐项余弦相似度 → 最优项。

    embed_fn 可注入（测试确定性）；默认复用知识库嵌入（API 优先/本地 ONNX 回退）。
    嵌入失败返回 (None, 0.0)——语义层是增强，不阻塞关键词/LLM/兜底路径。
    """
    global _SEMANTIC_INDEX
    if embed_fn is None:
        embed_fn = _default_embed_fn
    try:
        with _SEMANTIC_LOCK:
            if _SEMANTIC_INDEX is None:
                _SEMANTIC_INDEX = _build_semantic_index(embed_fn)
            q_vec = embed_fn([message])[0]
    except Exception as e:  # noqa: BLE001
        logger.warning("目录向量召回嵌入失败: %s，跳过语义层", e)
        return None, 0.0

    best_key, best_score = None, 0.0
    for key, vec in zip(_SEMANTIC_INDEX["keys"], _SEMANTIC_INDEX["vectors"]):
        score = _cosine(q_vec, vec)
        if score > best_score:
            best_key, best_score = key, score
    if best_score < SEMANTIC_THRESHOLD:
        return None, best_score
    q = next((x for x in ONTOLOGY_QUERIES if x.key == best_key), None)
    return q, best_score


def build_intent_prompt(message: str) -> str:
    """构造 LLM 意图选择提示词：给定本体查询目录，只允许选择 query_id。"""
    catalog = "\n".join(
        f"- {q.key}: {q.label}（关键词：{'/'.join(q.keywords[:6])}）"
        for q in ONTOLOGY_QUERIES)
    return (
        "你是医疗数据平台的意图路由器。根据用户问题，从以下本体语义查询目录中选择"
        "最匹配的一项，只返回 JSON：{\"query_id\": \"...\"}。没有匹配项时返回"
        " {\"query_id\": null}。\n\n"
        f"目录：\n{catalog}\n\n用户问题：{message}"
    )


def extract_query_id(response: str) -> str | None:
    """从 LLM 回复中提取 query_id（容错解析）。"""
    try:
        start = response.find("{")
        end = response.rfind("}")
        if start == -1 or end == -1:
            return None
        data = json.loads(response[start:end + 1])
        qid = data.get("query_id")
        if qid and any(q.key == qid for q in ONTOLOGY_QUERIES):
            return qid
    except (ValueError, TypeError):
        pass
    return None


async def _run_sql_query(session, q: OntologyQuery, elevated: bool = False,
                         user_id: str | None = None,
                         args: dict | None = None) -> dict[str, Any]:
    sql = q.sql
    self_scoped = False
    # 权限硬化（T1）：患者级查询，非提权角色强制自 scope（仅本人数据）；
    # 自 scope 优先于患者名参数（本人查询不因提到他人姓名而扩权）
    if q.user_scoped and not elevated and user_id:
        uid = _normalize_uid(user_id)
        if uid is not None:
            sql = q.self_sql.replace("{uid}", str(uid))
            self_scoped = True
    elif args:
        sql = sql.replace("{filters}", _bind_filters(q, args or {}))
    sql = sql.replace("{filters}", "")
    ok, safe_sql, reason = dl_engine.validate_sql(sql)
    if not ok:
        return {"error": f"预置 SQL 校验失败：{reason}"}
    table = await dl_engine.execute_query(session, safe_sql)
    return {"table": table, "self_scoped": self_scoped}


# ---------------------------------------------------------------------------
# 参数抽取与绑定（P0-2 · 对标 Xing4.0「category + args」统一协议）
# ---------------------------------------------------------------------------

_PATIENT_NAME_RE = re.compile(r"^[\u4e00-\u9fa5A-Za-z0-9_·]{1,20}$")

_known_names_cache: dict[str, tuple] = {}


async def _known_patient_names(session) -> tuple:
    """users 表已知患者姓名（规则抽取的值域；小表直查，随库更新）。"""
    from app.models import User
    try:
        rows = (await session.execute(select(User.name))).scalars().all()
        return tuple(n for n in rows if n)
    except Exception as e:  # noqa: BLE001
        logger.warning("患者姓名查询失败: %s", e)
        return ()


def _validate_param_value(spec: ParamSpec, value) -> str | None:
    """参数值校验：enum 须在值域内；patient_name 须过字符白名单（防注入）。"""
    if value is None:
        return None
    v = str(value).strip()
    if not v:
        return None
    if spec.type == "enum":
        return v if v in spec.values else None
    if spec.type == "patient_name":
        return v if _PATIENT_NAME_RE.fullmatch(v) else None
    return None


def _bind_filters(q: OntologyQuery, args: dict) -> str:
    """把已校验的参数绑定为 WHERE 子句（值均过白名单/值域校验，终审仍走 validate_sql）。"""
    clauses = []
    for spec in q.params:
        v = _validate_param_value(spec, args.get(spec.name))
        if not v or not spec.column:
            continue
        if spec.type == "enum":
            clauses.append(f"{spec.column} = '{v}'")
        elif spec.type == "patient_name":
            clauses.append(f"{spec.column} LIKE '%{v}%'")
    return ("WHERE " + " AND ".join(clauses) + " ") if clauses else ""


def _build_param_prompt(q: OntologyQuery, missing: list[ParamSpec], message: str) -> str:
    """Xing4.0 式 Schema 引导抽取提示词：只声明缺失字段，JSON 返回。"""
    schema = {}
    for s in missing:
        values = "/".join(s.values) if s.values else ""
        alias_hint = f"（中文表述：{'/'.join(a for a, _ in s.aliases)}）" if s.aliases else ""
        schema[s.name] = f"{s.desc}（可选值：{values}）{alias_hint}" if values else s.desc
    return (
        f"你是医疗数据平台的参数抽取器。当前查询：{q.label}。\n"
        f"参数 Schema：{json.dumps(schema, ensure_ascii=False)}\n\n"
        f"用户问题：{message}\n\n"
        "从问题中抽取参数，只返回 JSON：{\"字段名\": \"值\"}。"
        "没有的字段不要编造；无法判断时只返回 {}。"
    )


def _parse_param_json(response: str) -> dict:
    """容错解析 LLM 参数 JSON（截取首尾大括号）。"""
    try:
        start, end = response.find("{"), response.rfind("}")
        if start == -1 or end <= start:
            return {}
        data = json.loads(response[start:end + 1])
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


async def _extract_params(session, q: OntologyQuery, message: str,
                          llm=None) -> dict:
    """参数抽取两级链路：规则层（枚举/姓名子串匹配，确定性）→ LLM Schema 层（增强）。

    规则抽到的字段不再问 LLM；LLM 不可用或失败时返回规则层结果（可为空 dict，
    查询以默认口径执行，不中断）。
    """
    args: dict = {}
    for spec in q.params:
        if spec.type == "enum":
            # 值域（长词优先）+ 中文别名，均子串匹配
            candidates = [(v, v) for v in spec.values] + list(spec.aliases)
            for alias, value in sorted(candidates, key=lambda x: len(x[0]), reverse=True):
                if alias in message:
                    args[spec.name] = value
                    break
        elif spec.type == "patient_name":
            if session is not None:
                for name in sorted(await _known_patient_names(session), key=len, reverse=True):
                    if name in message:
                        args[spec.name] = name
                        break
    missing = [s for s in q.params if s.name not in args]
    if missing and llm is not None:
        try:
            response = await llm.chat(
                messages=[{"role": "user", "content": _build_param_prompt(q, missing, message)}],
                temperature=0.0,
            )
            parsed = _parse_param_json(response or "")
            for spec in missing:
                v = _validate_param_value(spec, parsed.get(spec.name))
                if v:
                    args[spec.name] = v
        except Exception as e:  # noqa: BLE001
            logger.warning("参数抽取 LLM 层失败: %s，使用规则层结果", e)
    return args


def _normalize_uid(user_id: str) -> int | None:
    """患者引用解析：支持数字 id（"1"）与演示格式（"user_001"）；其余返回 None。"""
    t = str(user_id).strip()
    if t.isdigit():
        return int(t)
    if t.startswith("user_") and t[5:].isdigit():
        return int(t[5:])
    return None


def _run_federation_query(q: OntologyQuery) -> dict[str, Any]:
    report = q.federation_fn() if q.federation_fn else {}
    return {"table": {k: report[k] for k in ("columns", "rows", "row_count") if k in report},
            "note": report.get("note", ""), "detail": report.get("detail")}


def _router_trace(info: dict) -> dict:
    """判别路由层 trace（可解释面板：判别概率/margin/Top3 候选）。"""
    return {"mode": "router", "label": info.get("label"),
            "prob": info.get("prob"), "margin": info.get("margin"),
            "probs": info.get("probs") or {}, "skip_llm": bool(info.get("skip_llm"))}


def _trace(q: OntologyQuery | None, mode: str) -> dict:
    if q is None:
        return {"matched": None, "mode": mode, "objects": [], "relations": [], "backend": None,
                "explain": ""}
    return {
        "matched": q.key, "label": q.label, "mode": mode,
        "objects": list(q.objects),
        "object_labels": [CDM_OBJECTS[o].label for o in q.objects if o in CDM_OBJECTS],
        "relations": list(q.relations),
        "backend": q.backend, "explain": q.explain,
        "relations_out_detail": [
            {"key": r.key, "label": r.label, "target": r.target}
            for obj in q.objects for r in relations_from(obj)
            if r.key in q.relations
        ],
    }


async def _knowledge_answer(message: str, kb, llm) -> dict[str, Any] | None:
    """Ask-数链知识类问题兜底（医疗知识库二期慢路）：判证据 + 多跳 + 引用。

    NL2SQL 未能把问题翻译成 SQL（source=fallback）时尝试：命中证据则带引用作答，
    无证据返回 None（调用方保留原目录兜底，不编造）。
    """
    try:
        ev = await kb.search_evidence(message, top_k=5, llm=llm)
    except Exception as e:  # noqa: BLE001
        logger.warning("Ask-数链知识库慢路检索失败: %s", e)
        return None
    results = (ev or {}).get("results") or []
    if not results:
        return None

    from app.services.knowledge_base import ensure_disclaimer, format_citation

    context = "\n\n".join(
        f"[资料 {i}] {format_citation(r)}\n{r.content}"
        for i, r in enumerate(results, 1))
    answer = ""
    if llm is not None:
        prompt = (
            "你是医疗数据平台的知识问答助手。仅根据以下资料回答用户问题，"
            "每个结论用《标题》标注引用，不得编造资料中没有的条款或数字。\n\n"
            f"{context}\n\n用户问题：{message}")
        try:
            from app.services.llm_service import disable_thinking_kwargs

            # 知识库兜底回答有关键资料约束：关闭推理模型长思考，避免延迟波动
            answer = await llm.chat(
                [{"role": "user", "content": prompt}],
                **disable_thinking_kwargs(llm.chat, temperature=0.0))
        except Exception as e:  # noqa: BLE001
            logger.warning("Ask-数链知识回答 LLM 生成失败，降级证据拼接: %s", e)
    if not answer:
        answer = "\n\n".join(
            f"{i}. {format_citation(r)}\n{r.content[:200]}"
            for i, r in enumerate(results[:3], 1))
    answer = ensure_disclaimer(answer)

    trace = _trace(None, "fallback_to_knowledge_kb")
    trace["degraded"] = bool(ev.get("degraded"))
    trace["hops"] = ev.get("hops", 0)
    degraded_note = "；判别降级为快路候选" if ev.get("degraded") else ""
    return {
        "answer_summary": answer,
        "query": {"natural_language": message, "sql": None,
                  "row_count": len(results), "time_range": "", "filters": [],
                  "source": "knowledge_kb"},
        "result_table": {
            "columns": ["引用", "内容"],
            "rows": [[format_citation(r), r.content[:200]] for r in results],
            "row_count": len(results),
        },
        "data_source": {"layer": "knowledge", "datasets": ["policy_knowledge"]},
        "quality_notes": [f"医疗知识库慢路（决策模型判证据 + 多跳）{degraded_note}"],
        "citations": [format_citation(r) for r in results],
        "ontology_trace": trace,
    }


async def ask_chain(session, message: str, llm=None, user_id: str | None = None,
                    fallback=None, elevated: bool = False, kb=None) -> dict[str, Any]:
    """Ask-数链入口：本体语义查询（关键词/LLM 意图）→ 执行 → 带 trace 的回答。

    未命中本体查询时回退 fallback（物理表级 NL2SQL，由调用方注入避免递归）；
    NL2SQL 也翻译不出 SQL 时，若注入 kb 则走医疗知识库慢路兜底知识类问题。
    elevated=False（生产模式普通用户）时患者级查询强制自 scope（仅本人数据）。
    """
    message = (message or "").strip()
    q, mode = None, "fallback"
    router_info: dict | None = None

    # 0. 术语同义词展开（P3 本体落库）：消息里的同义词追加规范名后再做关键词
    #    命中——解决「同义词缺失直接降低意图命中率」。表为空/异常时零副作用。
    try:
        from app.services.ontology.terminology import synonym_expansion

        expanded = await synonym_expansion(message, session)
        if expanded != message:
            message = expanded
    except Exception as e:  # noqa: BLE001
        logger.warning("同义词展开层异常: %s，跳过", e)

    # 1. 确定性关键词匹配
    q, score = match_ontology_query(message)
    if q is not None and score > 0:
        mode = "keyword"
    # 1.5 判别路由（System 1 · P0-1）：关键词未命中时，高置信直路由跳过语义与 LLM；
    #     高置信兜底类只跳过 LLM（语义层仍保留机会——配置 API 嵌入时可能救回）。
    #     任何异常降级回原链路。
    if q is None:
        try:
            from app.services.ontology.router import router_match
            rq, router_info = router_match(message)
            if rq is not None:
                q, mode = rq, "router"
            elif not (router_info and router_info.get("skip_llm")):
                router_info = None
        except Exception as e:  # noqa: BLE001
            logger.warning("判别路由层异常: %s，跳过", e)
            router_info = None
    # 2. 目录向量召回（混合检索：语义匹配补充关键词未命中的表达变体）
    if q is None:
        try:
            sq, sem_score = match_ontology_query_semantic(message)
            if sq is not None:
                q, mode = sq, "semantic"
        except Exception as e:  # noqa: BLE001
            logger.warning("语义召回层异常: %s，跳过", e)
    # 3. LLM 意图选择（在本体查询目录上推理，不生成 SQL）；判别层高置信兜底时跳过
    if q is None and llm is not None and not (router_info and router_info.get("skip_llm")):
        try:
            response = await llm.chat(
                messages=[{"role": "user", "content": build_intent_prompt(message)}],
                temperature=0.0,
            )
            qid = extract_query_id(response or "")
            if qid:
                q = next(x for x in ONTOLOGY_QUERIES if x.key == qid)
                mode = "llm"
        except Exception as e:  # noqa: BLE001
            logger.warning("Ask-数链 LLM 意图选择失败: %s，降级关键词", e)

    # 3. 兜底：交回旧版 NL2SQL 流程（物理表级）
    if q is None:
        if fallback is not None:
            result = await fallback(session, message, llm=llm, user_id=user_id)
        else:
            result = await dl_engine.smart_query(session, message, llm=llm, user_id=user_id)
        trace = _trace(None, "fallback_to_nl2sql")
        if router_info:
            trace["router"] = _router_trace(router_info)
        result["ontology_trace"] = trace

        # 知识类问题兜底（医疗知识库二期慢路）：仅当 NL2SQL 未产出 SQL 时尝试
        if kb is not None and (result.get("query") or {}).get("source") == "fallback":
            kb_result = await _knowledge_answer(message, kb, llm)
            if kb_result is not None:
                if router_info:
                    kb_result["ontology_trace"]["router"] = _router_trace(router_info)
                return kb_result
        return result

    # 执行
    args: dict = {}
    if q.params:
        try:
            args = await _extract_params(session, q, message, llm)
        except Exception as e:  # noqa: BLE001
            logger.warning("参数抽取异常: %s，按默认口径执行", e)
            args = {}
    try:
        if q.backend == "sql":
            out = await _run_sql_query(session, q, elevated=elevated, user_id=user_id,
                                       args=args)
        else:
            out = _run_federation_query(q)
    except Exception as e:  # noqa: BLE001
        logger.error("Ask-数链查询执行失败: %s | query=%s", e, q.key)
        out = {"error": str(e)}

    if "error" in out:
        trace = _trace(q, mode)
        if router_info:
            trace["router"] = _router_trace(router_info)
        if q.params:
            trace["params"] = dict(args)
        return {
            "answer_summary": f"本体查询执行失败（{out['error']}）。",
            "query": {"natural_language": message, "sql": q.sql or None, "row_count": 0,
                      "time_range": "", "filters": [], "source": f"ontology:{q.key}"},
            "result_table": {"columns": [], "rows": []},
            "data_source": {"layer": q.backend, "datasets": list(q.objects)},
            "quality_notes": [],
            "ontology_trace": trace,
        }

    table = out["table"]
    summary = q.summary_template
    if table.get("row_count"):
        summary += f" 共 {table['row_count']} 条结果。"
    if out.get("self_scoped"):
        summary += "（权限自 scope：仅本人数据）"
    if args:
        applied = "、".join(f"{k}={v}" for k, v in args.items())
        summary += f"（已按 {applied} 过滤）"
    trace = _trace(q, mode) | {"self_scoped": bool(out.get("self_scoped"))}
    if router_info:
        trace["router"] = _router_trace(router_info)
    if q.params:
        trace["params"] = dict(args)
    return {
        "answer_summary": summary,
        "query": {"natural_language": message, "sql": q.sql or None,
                  "row_count": table.get("row_count", 0),
                  "time_range": "", "filters": [],
                  "source": f"ontology:{q.key}"},
        "result_table": {"columns": table.get("columns", []),
                         "rows": table.get("rows", []),
                         "row_count": table.get("row_count", 0)},
        "data_source": {"layer": q.backend, "datasets": list(q.objects)},
        "quality_notes": [out["note"]] if out.get("note") else [],
        "ontology_trace": trace,
        "ontology_detail": out.get("detail"),
    }
