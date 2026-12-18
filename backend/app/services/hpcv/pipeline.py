"""HPCV-GV1.0 三层加工管线（DWD 明细层 + ADS 导出层）。

移植课题演示管线（demo_dataset/run_pipeline.py）的核心逻辑，输入改为五源 mapper
归一口径，主索引由 R1-R4 规则引擎替代键排序：

  ODS（data/hpcv/raw，只读不可变）
    → DWD：主索引合并（R1-R4）→ 有效人份五条件 → S1-S5 感染状态预标 →
           E1-E5 内镜分级重判 → 双标一裁标注
    → ADS：一人一档导出视图 ads_hpcv_gv10（28 字段）

关键口径（与课题演示数据逐项一致，跨项目可对账）：
- 判定优先级：S5 无效 → S4 灰区 → S3 已根除 → S2 阳性 → S1 阴性；
  治疗史与结果矛盾（治疗后复发）→ A 类人工（R-SC）
- 灰区半开区间：DOB [3.8,4.2) / DPM [90,110)；复检 14 天未回保持 S4
- 内镜 R-E5 从严（可疑/占位/溃疡/异型增生 → E5，人工核实方可降级）；
  报告未描述萎缩不得默认归 E1（转 A 类人工）
- 有效人份五条件：目标库内 / 四项授权齐备 / 结果有效 / 结果已回传 / 非重复检测
- 标注分层：A 类（病理阳性/E5/冲突/分歧）双人全检、B 类交叉复核、C 类预标+抽检
- 防伪造（WP6 P0）：``build_labels`` 默认 ``simulate_double=False``，真实路径只产
  ``prelabel``/``arbitrating``，**绝不自动产生模拟 ``certified``**；显式
  ``simulate_double=True`` 仅供测试/独立演练并带 ``simulated`` 水印列，禁止落线上库。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.services.hpcv.labels import LABEL_STATUSES, is_manual_queue_label

# ── 判定阈值（已经 M1 标准冻结会 2026-12-11 医院书面确认；P3 登记为可演化规则） ──
GREY_DOB = (3.8, 4.2)    # C13 灰区半开区间 [3.8, 4.2)
GREY_DPM = (90, 110)     # C14 灰区半开区间 [90, 110)
DOB_EQ_RATIO = 25.0      # C14 → DOB 当量折算系数（严重程度分级用）

# 标注分层（A 高风险双标全检 / B 中风险交叉复核 / C 低风险预标+抽检）
LABEL_CLASS_A, LABEL_CLASS_B, LABEL_CLASS_C = "A", "B", "C"


def age_group(a: int) -> str:
    """五岁年龄段泛化（脱敏导出口径）。"""
    lo = (int(a) // 5) * 5
    return f"{lo}-{min(lo + 4, 75)}"


# ════════════════════════════════════════════════════════════════════
# DWD-1：居民主索引（R1-R4，宁缺毋滥）
# ════════════════════════════════════════════════════════════════════

def master_index(persons: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """居民主数据 → 队列居民主索引（一人一行）+ 合并日志 + 待核池。

    规则（按证据强弱，全部留痕可回滚）：
    - R1 证件号哈希完全一致 → 1.00 自动合并
    - R2 姓名+出生日期+手机号一致 → 0.90 自动合并
    - R3 姓名+出生日期+社区一致（无手机号或不一致）→ 0.70 人工确认（入待核池，不合并）
    - R4 仅姓名或更弱证据 → 0.50 待核（不合并）

    返回：(dim_resident, merge_log, pending_keys)
    - dim: resident_id(HPCV 代理键), age, gender, community_code, age_group, merge_status
    - merge_log: rule, confidence, from_key, to_resident, action
    """
    persons = persons.sort_values("person_no").reset_index(drop=True)
    n = len(persons)
    parent = list(range(n))  # 并查集：同组记录共享代表

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)  # 代表取序号更小者（person_no 排序在前）

    merge_rows: list[dict] = []
    pending: set[str] = set()

    def _group_rows(mask_groups: dict[object, list[int]], rule: str, confidence: float,
                    auto: bool) -> None:
        for _, idxs in mask_groups.items():
            if len(idxs) < 2:
                continue
            keep = min(idxs)
            if auto:
                for j in idxs:
                    if j != keep:
                        union(keep, j)
            merge_rows.append({
                "rule": rule, "confidence": confidence,
                "from_key": "、".join(persons.loc[j, "person_no"] for j in idxs if j != keep)
                if auto else persons.loc[keep, "person_no"],
                "to_resident": persons.loc[keep, "person_no"],
                "action": "自动合并" if auto else "待核",
            })
            if not auto:
                for j in idxs:
                    pending.add(persons.loc[j, "person_no"])

    # R1：证件号哈希完全一致（空哈希不参与）
    by_hash: dict[str, list[int]] = {}
    for i, h in enumerate(persons["id_card_hash"].fillna("").astype(str)):
        if h and h != "nan":
            by_hash.setdefault(h, []).append(i)
    _group_rows(by_hash, "R1", 1.00, auto=True)

    # R2：姓名 + 出生日期 + 手机号一致（自动合并）
    by_r2: dict[tuple, list[int]] = {}
    for i, row in persons.iterrows():
        name, birth, phone = str(row["name"]), str(row["birth_date"]), str(row["phone"])
        if name and birth and phone and name != "nan" and birth != "nan" and phone != "nan":
            by_r2.setdefault((name, birth, phone), []).append(i)
    # 仅统计 R1 未覆盖的组（已由证件号合并的不再重复留痕）
    r2_groups = {k: v for k, v in by_r2.items()
                 if len(v) > 1 and len({find(i) for i in v}) > 1}
    _group_rows(r2_groups, "R2", 0.90, auto=True)

    # R3：姓名 + 出生日期 + 社区一致（手机号缺失或不一致）→ 人工确认，不自动合并
    by_r3: dict[tuple, list[int]] = {}
    for i, row in persons.iterrows():
        name, birth = str(row["name"]), str(row["birth_date"])
        if name and birth and name != "nan" and birth != "nan":
            by_r3.setdefault((name, birth, str(row["community_code"])), []).append(i)
    # 仅统计 R1/R2 未覆盖的组（已合并的不再重复留痕）
    r3_groups = {k: v for k, v in by_r3.items()
                 if len(v) > 1 and len({find(i) for i in v}) > 1}
    _group_rows(r3_groups, "R3", 0.70, auto=False)

    # R4：仅姓名与手机号一致（出生日期缺失或冲突）→ 待核，不合并。
    # 纯同名不算候选：十万级队列同名极多，全标待核会击穿 G1 的 2% 门槛（宁缺毋滥）。
    by_r4: dict[tuple, list[int]] = {}
    for i, row in persons.iterrows():
        name, phone = str(row["name"]), str(row["phone"])
        if name and phone and name != "nan" and phone != "nan":
            by_r4.setdefault((name, phone), []).append(i)
    r4_groups = {k: v for k, v in by_r4.items()
                 if len(v) > 1 and len({find(i) for i in v}) > 1}
    _group_rows(r4_groups, "R4", 0.50, auto=False)

    # 代表记录 → HPCV 代理键（按 person_no 排序顺序分配）
    rep_to_rid: dict[int, str] = {}
    rid_seq = 0
    for i in range(n):
        r = find(i)
        if r not in rep_to_rid:
            rid_seq += 1
            rep_to_rid[r] = f"HPCV{rid_seq:06d}"
    persons["resident_id"] = [rep_to_rid[find(i)] for i in range(n)]
    key_to_rid = dict(zip(persons["person_no"], persons["resident_id"]))
    # 合并日志的 to_resident 回填为 HPCV 代理键（from_key 保留源人员键原貌）
    for row in merge_rows:
        row["to_resident"] = key_to_rid.get(row["to_resident"], row["to_resident"])

    dim = (persons.drop_duplicates("resident_id")
           .set_index("resident_id")[["age", "sex_code", "community_code"]]
           .copy())
    dim["gender"] = dim["sex_code"].map({1: "男", 2: "女"})
    dim["age_group"] = dim["age"].apply(age_group)
    dim["merge_status"] = "独立"
    for rid, grp in persons.groupby("resident_id"):
        if any(k in pending for k in grp["person_no"]):
            dim.loc[rid, "merge_status"] = "待核"
    dim = dim.reset_index()[["resident_id", "age", "gender", "community_code",
                             "age_group", "merge_status"]]

    merge_log = pd.DataFrame(merge_rows)
    return dim, merge_log, sorted(pending), key_to_rid


# ════════════════════════════════════════════════════════════════════
# DWD-2：检测记录标准化与有效人份五条件
# ════════════════════════════════════════════════════════════════════

def resolve_visits(visits: pd.DataFrame, key_to_rid: dict[str, str]) -> pd.DataFrame:
    """源人员键 → 队列居民主索引（未映射即报错：宁缺毋滥，不静默丢弃）。"""
    v = visits.copy()
    v["resident_id"] = v["person_key"].map(key_to_rid)
    unmapped = v[v["resident_id"].isna()]
    if len(unmapped):
        raise ValueError(f"存在未映射到主索引的检测记录 {len(unmapped)} 条："
                         f"{unmapped['person_key'].head(5).tolist()}")
    return v.sort_values("visit_id").reset_index(drop=True)


def valid_person_flags(v: pd.DataFrame) -> pd.DataFrame:
    """有效人份五条件（在 v 上追加标记列）。

    目标库内（演示全量在库内，真实部署由目标库表判定）/ 四项授权齐备 /
    结果有效（P/N/G）/ 结果已回传（同左，X 不计）/ 非重复检测（同批次同居民保留首条）。
    """
    v = v.copy()
    v["auth_complete"] = v[["auth_informed", "auth_personal", "auth_datause", "auth_followup"]].all(axis=1)
    v["valid_cond_in_target"] = True
    v["valid_cond_result"] = v["test_judge"].isin(["P", "N", "G"])
    v["valid_cond_returned"] = v["test_judge"].isin(["P", "N", "G"])
    v["valid_cond_dup"] = ~v.duplicated(subset=["resident_id", "batch_id"])
    v["valid_person"] = (v["auth_complete"] & v["valid_cond_in_target"] & v["valid_cond_result"]
                         & v["valid_cond_returned"] & v["valid_cond_dup"])
    return v


# ════════════════════════════════════════════════════════════════════
# DWD-3：感染状态规则预标（S1-S5，按优先级）与内镜分级重判（E1-E5）
# ════════════════════════════════════════════════════════════════════

def prelabel_states(v: pd.DataFrame, treat: pd.DataFrame) -> dict[str, tuple[str, str]]:
    """感染状态预标：{resident_id: (状态, 依据规则号)}。

    优先级：S5 无效 → S4 灰区复检未回 → S3 已根除 → S2 现症 → S1 未感染；
    治疗后复发（B2027 批次阳性且有根除史）→ A类人工（R-SC，不适用自动规则）。
    """
    eradicated = (treat.groupby("resident_id")["eradicated"].any()
                  if len(treat) else pd.Series(dtype=bool))
    latest = v.drop_duplicates("resident_id", keep="last").set_index("resident_id")

    def _state(rid: str) -> tuple[str, str]:
        if rid not in latest.index:
            return "S5", "B5"
        row = latest.loc[rid]
        judge, retest = row["test_judge"], row["retest_result"]
        if isinstance(retest, float):  # NaN
            retest = None
        if judge == "X":
            return "S5", "B5"
        if judge == "G":
            if retest == "P":
                return "S2", "B1"
            if retest == "N":
                return ("S3", "B3") if eradicated.get(rid, False) else ("S1", "B2")
            return "S4", "B5"                      # 复检未回
        if judge == "P":
            if eradicated.get(rid, False):
                # 治疗前阳性 + 复查转阴 → S3；治疗批次后再次阳性 → 复发/冲突，人工标注
                if str(row["batch_id"]).startswith("B2027"):
                    return "A类人工", "B4"
                return "S3", "B3"
            return "S2", "B1"
        # judge == N
        if eradicated.get(rid, False):
            return "S3", "B3"
        return "S1", "B2"

    return {rid: _state(rid) for rid in latest.index}


_E5_KEYWORDS = ("可疑", "占位", "溃疡", "异型增生", "立即精查")


def grade_endoscopy(endo: pd.DataFrame) -> pd.DataFrame:
    """内镜分级重判（R-E1~E5，按优先级；空=转 A 类人工）。

    R-E5 从严：可疑/占位/溃疡/异型增生/立即精查 → E5，人工核实方可降级；
    R-E4 肠化或 O1-O3 → E4；R-E3 C2-C3 → E3；R-E2 C1 → E2；
    R-E1 明确「未见萎缩」→ E1；未描述萎缩不得默认 E1（转 A 类人工）。
    """
    e = endo.copy()
    # pandas 3 string dtype 下 astype(str) 保留 NaN：文本列先 fillna("")
    diag = e["diagnosis_text"].fillna("").astype(str)
    path = e["pathology_text"].fillna("").astype(str)
    atrophy = e["atrophy_type"].fillna("").astype(str)

    def _grade(i) -> str:
        d, p, a = diag.loc[i], path.loc[i], atrophy.loc[i]
        if any(k in d or k in p for k in _E5_KEYWORDS):
            return "E5"
        if ("肠化" in p) or a in ("O1", "O2", "O3"):
            return "E4"
        if a in ("C2", "C3"):
            return "E3"
        if a == "C1":
            return "E2"
        if "未见萎缩" in d:
            return "E1"
        return ""  # 转 A 类人工

    e["endo_class"] = [_grade(i) for i in e.index]
    return e


# ════════════════════════════════════════════════════════════════════
# DWD-4：双标一裁标注（规则预标 + 模拟双人标注 + 仲裁）
# ════════════════════════════════════════════════════════════════════

def _double_annotate(true_value: str, rng, p_agree: float = 0.95,
                     annotators: tuple[str, str] = ("AN-01", "AN-02")) -> tuple:
    """模拟双人独立标注：以 p_agree 概率一致，分歧交仲裁（仲裁取真值）。"""
    a1 = true_value
    if rng.random() < p_agree:
        a2 = true_value
    else:
        pool = (["S1", "S2", "S3", "S4", "S5"] if true_value.startswith("S")
                else ["E1", "E2", "E3", "E4", "E5"])
        alts = [x for x in pool if x != true_value]
        a2 = alts[int(rng.integers(0, len(alts)))]
    disagree = a1 != a2
    return a1, a2, disagree, ("AR-01" if disagree else "")


def _infection_label_class(state: str, disagree: bool, latest_judge: str) -> str:
    if state == "A类人工" or disagree:
        return LABEL_CLASS_A
    if state in ("S3", "S4") or latest_judge == "G":
        return LABEL_CLASS_B
    return LABEL_CLASS_C


def _endo_label_class(grade: str, cancer_flag: bool, pathology: str, disagree: bool) -> str:
    if grade == "E5" or cancer_flag or disagree or ("肠化" in pathology) or ("异型增生" in pathology):
        return LABEL_CLASS_A
    if grade in ("E3", "E4"):
        return LABEL_CLASS_B
    return LABEL_CLASS_C


def build_labels(v: pd.DataFrame, treat: pd.DataFrame, endo: pd.DataFrame,
                 states: dict[str, tuple[str, str]],
                 simulate_double: bool = False) -> pd.DataFrame:
    """双标一裁标注：感染状态全量预标 + 抽样双人复核；内镜全员双人标注。

    标注分层（label_class）：A 类双检、B 类交叉复核、C 类预标+抽检——
    A 类/分歧/S4 灰区进入 triage 人工复核队列（复核=仲裁），初态置 ``arbitrating``。

    防伪造口径（WP6 P0）：
    - 默认 ``simulate_double=False``（真实路径）：不做模拟双标、不自动产生
      ``certified``；未入人工队列的标签置 ``prelabel``（训练不可用，待真实认证）；
    - 仅显式 ``simulate_double=True``（测试/独立演练）时，未入人工队列标签才置
      ``certified``，并携带 ``simulated=True`` 水印列，禁止写入线上演示库；
    - 状态值必须属于四态枚举；本函数只负责初始状态生成，不逐条走迁移校验。
    """
    rng = np.random.default_rng(7)
    label_rows: list[dict] = []

    def _status(dis: bool, manual_queue: bool) -> str:
        """初始可用性状态：入人工队列 → arbitrating；否则真实路径 prelabel，
        仅显式模拟双标演练路径允许 certified。"""
        if manual_queue:
            status = "arbitrating"
        elif simulate_double:
            status = "certified"
        else:
            status = "prelabel"
        if status not in LABEL_STATUSES:
            raise ValueError(f"非法标签初始状态：{status!r}")
        return status

    state_residents = sorted(states)
    double_sample = (set(rng.choice(state_residents, size=min(100, len(state_residents)),
                                    replace=False)) if simulate_double else set())
    latest = v.drop_duplicates("resident_id", keep="last").set_index("resident_id")
    for rid in state_residents:
        st, basis = states[rid]
        latest_judge = str(latest.loc[rid, "test_judge"]) if rid in latest.index else ""
        if rid in double_sample:
            a1, a2, dis, arb = _double_annotate(st, rng, 0.97)
        else:
            a1, a2, dis, arb = "RULE", "", False, ""
        label_class = _infection_label_class(st, dis, latest_judge)
        manual_queue = is_manual_queue_label(
            label_class=label_class, disagree=dis,
            label_type="感染状态", label_value=st)
        label_rows.append({
            "label_id": f"L{len(label_rows) + 1:06d}", "resident_id": rid,
            "label_type": "感染状态", "label_value": st, "pre_label": st,
            "annotator_1": a1, "annotator_2": a2, "disagree": dis,
            "arbiter": arb, "arbitrate_result": st if dis else "",
            "label_version": "LB1.0",
            "label_class": label_class,
            "status": _status(dis, manual_queue),
            "simulated": bool(simulate_double),
        })

    for _, row in endo.iterrows():
        if not simulate_double:
            label_class = _endo_label_class(
                row["endo_class"], bool(row["cancer_flag"]),
                str(row["pathology_text"]), False)
            label_rows.append({
                "label_id": f"L{len(label_rows) + 1:06d}", "resident_id": row["resident_id"],
                "label_type": "内镜分级", "label_value": row["endo_class"],
                "pre_label": row["endo_class"], "annotator_1": "RULE", "annotator_2": "",
                "disagree": False, "arbiter": "", "arbitrate_result": "",
                "label_version": "LB1.0",
                "label_class": label_class,
                "status": _status(False, is_manual_queue_label(
                    label_class=label_class, disagree=False,
                    label_type="内镜分级", label_value=str(row["endo_class"]))),
                "simulated": False,
            })
            continue
        is_a = (row["endo_class"] == "E5") or bool(row["cancer_flag"])
        a1, a2, dis, arb = _double_annotate(row["endo_class"], rng, 0.95 if is_a else 0.97)
        label_class = _endo_label_class(row["endo_class"], bool(row["cancer_flag"]),
                                        str(row["pathology_text"]), dis)
        manual_queue = is_manual_queue_label(
            label_class=label_class, disagree=dis,
            label_type="内镜分级", label_value=str(row["endo_class"]))
        label_rows.append({
            "label_id": f"L{len(label_rows) + 1:06d}", "resident_id": row["resident_id"],
            "label_type": "内镜分级", "label_value": row["endo_class"],
            "pre_label": row["endo_class"], "annotator_1": a1, "annotator_2": a2,
            "disagree": dis, "arbiter": arb,
            "arbitrate_result": row["endo_class"] if dis else "",
            "label_version": "LB1.0",
            "label_class": label_class,
            "status": _status(dis, manual_queue),
            "simulated": True,
        })
    return pd.DataFrame(label_rows)


# ════════════════════════════════════════════════════════════════════
# ADS：一人一档导出视图
# ════════════════════════════════════════════════════════════════════

def _val(last) -> float | None:
    """最近一次记录的 DOB 当量（M2 记录 dob 为空，用 DPM/25 折算，折算系数 25）。"""
    if last is None:
        return None
    if pd.notna(last.get("dob_value")):
        return float(last["dob_value"])
    if pd.notna(last.get("dpm_value")):
        return float(last["dpm_value"]) / DOB_EQ_RATIO
    return None


def _sev_of(last) -> str:
    """严重程度四级（半开区间，C13/C14 统一折算到 DOB 当量）：
    0 阴性 <3.8；1 轻度 [4.2,5.5)；2 中度 [5.5,7.0)；3 重度 ≥7.0。"""
    if last is None:
        return ""
    if last["test_judge"] == "N":
        return "0"
    if last["test_judge"] != "P":
        return ""
    val = _val(last)
    if val is None:
        return ""
    if val >= 7.0:
        return "3"
    if val >= 5.5:
        return "2"
    if val >= 4.2:
        return "1"
    return ""


def _push_of(last, sev: str) -> str:
    """推流级别：4 阴性定期随访；3 轻度门诊评估；2 中度建议推流；1 重度/报警症状必须推流。"""
    if last is None:
        return ""
    if last["test_judge"] == "N":
        return "4"
    if last["test_judge"] != "P":
        return ""
    if sev == "3" or bool(last.get("alarm_flag")):
        return "1"
    if sev == "2":
        return "2"
    if sev == "1":
        return "3"
    return ""


def build_ads(dim: pd.DataFrame, v: pd.DataFrame, endo: pd.DataFrame, follow: pd.DataFrame,
              labels: pd.DataFrame, states: dict[str, tuple[str, str]],
              eradicated: pd.Series, district_code: str = "330302",
              first_test_month_default: str = "2026-11") -> pd.DataFrame:
    """一人一档导出视图（29 字段，与课题 ads_hpcv_gv10 逐列一致）。

    district_code / first_test_month 按批次传参（真实 profile 传实际值），
    初筛月份优先从检测日期（test_date）推导——演示口径仅作缺省回退。

    ADS 单口径（Spec §5.4 / T6.5）：``infection_state`` / ``endoscopy_class``
    优先取同居民已 ``certified`` 标签终值（仲裁 approve 的结论），无认证标签时
    回退规则预标 ``states`` / 内镜分级值——保证重跑 ``build_ads`` 不丢失仲裁终值。
    """
    meta = dim.set_index("resident_id")
    certified_infection: dict[str, str] = {}
    certified_endoscopy: dict[str, str] = {}
    if labels is not None and len(labels) and "status" in labels.columns:
        cert = labels[labels["status"] == "certified"]
        for _, lr in cert.iterrows():
            if lr.get("label_type") == "感染状态":
                certified_infection[str(lr["resident_id"])] = lr["label_value"]
            elif lr.get("label_type") == "内镜分级":
                certified_endoscopy[str(lr["resident_id"])] = lr["label_value"]
    ads_rows = []
    for rid in sorted(meta.index):
        m = meta.loc[rid]
        vr = v[v["resident_id"] == rid]
        last = vr.iloc[-1] if len(vr) else None
        st = states.get(rid, ("", ""))
        en = endo[endo["resident_id"] == rid]
        fw = follow[follow["resident_id"] == rid]
        # 初筛月份：优先从检测日期推导（真实路径），否则用批次缺省（演示路径）
        ftm = first_test_month_default
        if len(vr) and "test_date" in vr.columns:
            months = vr["test_date"].astype(str).str[:7]
            months = months[months.str.len() == 7]
            if len(months):
                ftm = months.min()
        # T0 症状评分：取最近一次非空问卷评分（真 T0 特征，替代严重度代理）
        symptom = 0
        if len(vr) and "symptom_score" in vr.columns:
            ss = pd.to_numeric(vr["symptom_score"], errors="coerce").dropna()
            symptom = int(ss.iloc[-1]) if len(ss) else 0
        ads_rows.append({
            "resident_id": rid,
            "age_group": m["age_group"],
            "gender": m["gender"],
            "district_code": district_code,
            "community_code": m["community_code"],
            "cohort_batch": last["batch_id"] if last is not None else "",
            "test_count": len(vr),
            "symptom_score": symptom,
            "first_test_month": ftm,
            "latest_method": last["test_method"] if last is not None else "",
            "latest_dob_value": last["dob_value"] if last is not None and pd.notna(last["dob_value"]) else "",
            "latest_dpm_value": last["dpm_value"] if last is not None and pd.notna(last["dpm_value"]) else "",
            "latest_judge": last["test_judge"] if last is not None else "",
            "severity_grade": _sev_of(last),
            "push_level": _push_of(last, _sev_of(last)),
            "retest_count": int(vr["retest_flag"].sum()) if len(vr) else 0,
            # 单口径：已认证标签终值优先于规则预标（仲裁 approve 结论不被重跑抹掉）
            "infection_state": certified_infection.get(rid, st[0]),
            "state_basis": st[1],
            "treatment_history": "是" if eradicated.get(rid, False) else "否",
            "endoscopy_flag": "是" if len(en) else "否",
            "endoscopy_class": certified_endoscopy.get(
                rid, en.iloc[-1]["endo_class"] if len(en) else ""),
            "pathology_flag": "是" if len(en) and en.iloc[-1]["pathology_text"] else "否",
            "cancer_flag": "是" if len(en) and en.iloc[-1]["cancer_flag"] else "否",
            "push_flag": "是" if len(fw) else "否",
            "respond_flag": ("是" if fw.iloc[0]["respond_flag"] else "否") if len(fw) else "",
            "visit_status": fw.iloc[0]["visit_status"] if len(fw) else "",
            "auth_complete": "是" if bool(vr["auth_complete"].all()) else "否",
            "valid_person": "是" if bool(vr["valid_person"].any()) else "否",
            "dataset_version": "GV1.0",
        })
    return pd.DataFrame(ads_rows)


# ════════════════════════════════════════════════════════════════════
# 管线编排
# ════════════════════════════════════════════════════════════════════

def run_pipeline(norm: dict[str, pd.DataFrame], simulate_double: bool = False) -> dict:
    """归一口径数据 → 全量加工结果（DWD + ADS + 标注 + 合并日志）。

    输入：mappers.map_all(raw) 的输出（persons/visits/device/endoscopy/followup/treatment）。
    返回 dict：dim / visits / endoscopy / followup / treatment / labels / ads /
              merge_log / pending / states / eradicated / persons_count / ods_count。

    ``simulate_double`` 默认 False（真实路径，永不产生模拟 certified）；显式 True
    仅供金标回放/独立演练，生成标签带 ``simulated`` 水印且禁止写入演示库。
    """
    dim, merge_log, pending, key_to_rid = master_index(norm["persons"])
    v = valid_person_flags(resolve_visits(norm["visits"], key_to_rid))
    endo = norm["endoscopy"].copy()
    endo["resident_id"] = endo["person_key"].map(key_to_rid)
    if endo["resident_id"].isna().any():
        raise ValueError("存在未映射到主索引的内镜记录")
    endo = grade_endoscopy(endo)
    follow = norm["followup"].copy()
    follow["resident_id"] = follow["person_key"].map(key_to_rid)
    treat = norm["treatment"].copy()
    treat["resident_id"] = treat["person_key"].map(key_to_rid)

    states = prelabel_states(v, treat)
    eradicated = (treat.groupby("resident_id")["eradicated"].any()
                  if len(treat) else pd.Series(dtype=bool))
    labels = build_labels(v, treat, endo, states, simulate_double=simulate_double)
    ads = build_ads(dim, v, endo, follow, labels, states, eradicated)

    return {
        "dim": dim, "visits": v, "endoscopy": endo, "followup": follow,
        "treatment": treat, "labels": labels, "ads": ads,
        "merge_log": merge_log, "pending": pending, "states": states,
        "eradicated": eradicated,
        "persons_count": len(norm["persons"]),
        "ods_count": int(len(norm["visits"])),
        "device": norm["device"],
    }
