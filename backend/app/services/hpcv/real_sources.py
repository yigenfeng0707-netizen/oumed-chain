"""医院真实样例接入层（method=3/4 血清/粪便路径 · S0–S6 七表）。

对接《温州市中心医院幽门螺杆菌筛查数据标准 V1.1》六阶段导出：
S0_COHORT / S1_SCREEN / S2_TEST / S3_REFERRAL / S4_VISIT / S5_FOLLOWUP / S6_SOURCE_LIS。

与演示管线的三点方法学差异（都按数据字典与课题规则显式处理）：
1. 源库无 C13/C14，初筛为血清抗体（method=4）与粪便抗原（method=3）——
   阳性按课题 R-S6 转 A 类人工（血清/粪便阳性不能单独确诊现症感染）；
2. 真实灰区 = 检出限两端（"<5"、">100"）与 10–20 混合带，S2.result=3（不确定）
   统一映射为 G（复检决策对象，对应 S4 灰区待复检）；
3. S2 是 S1 的转录（非独立检测），S5 被拍平（转归字段不可信）——治疗/转归
   以 S4.treatment_plan 与 S5.retest_result 可用部分谨慎取用并披露。

数据边界：真实样例按「数据不出域」红线只在本机处理，CSV 不入 git、不入
部署包；路径由调用方传入（脚本参数 / HPCV_REAL_DATA_DIR）。
"""

from __future__ import annotations

import os

import pandas as pd

REQUIRED_TABLES = ("S0_COHORT", "S1_SCREEN", "S2_TEST", "S3_REFERRAL",
                   "S4_VISIT", "S5_FOLLOWUP", "S6_SOURCE_LIS")

# 编码域（数据字典 T27）
SOURCE_CHANNEL = {1: "健康档案", 2: "医保", 3: "就诊", 4: "社区台账", 5: "居民自报"}
METHOD_NAME = {1: "C13", 2: "C14", 3: "粪便抗原", 4: "血清抗体"}
RESULT_TO_JUDGE = {1: "P", 2: "N", 3: "G"}  # 1 阳性 / 2 阴性 / 3 不确定（灰区语义）
ARRIVAL_TO_STATUS = {0: "V2", 1: "V2", 2: "V2", 3: "V1", 4: "V3", 5: "V3"}
TREATMENT_NAME = {1: "铋剂四联一线", 2: "青霉素过敏方案", 3: "耐药二线", 4: "未治疗"}


def load_real_sources(data_dir: str) -> dict[str, pd.DataFrame]:
    """加载 S0–S6 七表（缺表抛 FileNotFoundError → G0 源完整性拦截）。"""
    out: dict[str, pd.DataFrame] = {}
    for t in REQUIRED_TABLES:
        path = os.path.join(data_dir, f"{t}.csv")
        if not os.path.exists(path):
            raise FileNotFoundError(f"真实样例缺表：{t}（{path}）")
        out[t] = pd.read_csv(path, encoding="utf-8-sig")
    return out


def map_real(raw: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """S0–S6 → 平台归一口径（与 run_pipeline 输入同构，方法学差异显式保留）。"""
    s0, s1, s2 = raw["S0_COHORT"], raw["S1_SCREEN"], raw["S2_TEST"]
    s3, s4, s5 = raw["S3_REFERRAL"], raw["S4_VISIT"], raw["S5_FOLLOWUP"]

    # 居民：person_id 即匿名主索引（UUID 代理键，不含直接标识符）
    persons = pd.DataFrame({
        "person_no": s0["person_id"].astype(str),
        "resident_key": s0["person_id"].astype(str),
        "age": s0["age"].astype(int),
        "sex_code": s0["gender"].astype(int),
        "community_code": s0["district_code"].astype(str),
        "district_code": s0["district_code"].astype(str),
        "include_flag": s0["include_flag"].astype(int),
        "consent_status": s0["consent_status"].astype(int),
    })

    # 检测记录：S1（问卷/授权）+ S2（结果）按 screen_id 合一人一检；批次取 S0.cohort_id
    v = s2.merge(s1[["screen_id", "person_id", "community_id", "risk_score",
                     "sym_alarm", "consent_flags", "hx_eradication"]],
                 on="screen_id", how="inner", suffixes=("", "_s1"))
    v = v.merge(s0[["person_id", "cohort_id"]], on="person_id", how="left")
    flags = v["consent_flags"].astype(str).str.zfill(4)
    visits = pd.DataFrame({
        "visit_id": v["test_id"].astype(str),
        "person_key": v["person_id"].astype(str),
        "batch_id": v["cohort_id"].astype(str),
        "org_code": v["community_id"].astype(str),
        "org_type": "社区",
        "register_channel": "就诊",
        "symptom_score": pd.to_numeric(v["risk_score"], errors="coerce").fillna(0),
        "alarm_flag": v["sym_alarm"].astype(str).isin(["1", "True", "true"]),
        "test_method": v["method"].map(METHOD_NAME).fillna(""),
        "dob_value": pd.to_numeric(v["dob_value"], errors="coerce"),
        "dpm_value": pd.to_numeric(v["dpm_value"], errors="coerce"),
        "test_judge": v["result"].astype(int).map(RESULT_TO_JUDGE).fillna(""),
        "box_code": v["device_id"].astype(str),
        "test_date": v["test_date"].fillna("").astype(str),
        "retest_flag": v["retest_flag"].astype(str).isin(["1", "True", "true"]),
        "retest_result": None,
        "auth_informed": flags.str[0] == "1",
        "auth_personal": flags.str[1] == "1",
        "auth_datause": flags.str[2] == "1",
        "auth_followup": flags.str[3] == "1",
        "hx_eradication": v["hx_eradication"].astype(str).isin(["1", "True", "true"]),
    })

    # 内镜：S4.endoscopy_flag=1（本样例只有标志，无所见/病理 → 内镜分级留空转 A 类人工）
    endo_raw = s4[s4["endoscopy_flag"].astype(str).isin(["1", "True", "true"])]
    endoscopy = pd.DataFrame({
        "endoscopy_id": endo_raw["visit_id"].astype(str),
        "person_key": endo_raw["person_id"].astype(str),
        "referral_no": endo_raw["referral_id"].fillna("").astype(str),
        "hospital_code": "WZ-ZXYY",
        "visit_time": endo_raw["visit_date"].fillna("").astype(str),
        "atrophy_type": "",
        "diagnosis_text": endo_raw["diagnosis_code"].fillna("").astype(str),
        "biopsy_flag": False,
        "pathology_text": "",
        "cancer_flag": endo_raw["diagnosis_code"].astype(str).eq("C16.9"),
    })

    # 治疗：S4.treatment_plan ∈ {1,2,3} 为已治疗；复查取 S5.retest_result（按 person 关联）。
    # 根除判定 = 复查阴性（临床定义）；S4.eradication_status 全 0、S5.outcome 语义不明，均不采用。
    s5p = s5[["member_person_id", "retest_result"]].rename(
        columns={"member_person_id": "person_id"})
    treated = s4[s4["treatment_plan"].astype(int) != 4].copy()
    treated = treated.merge(s5p, on="person_id", how="left")
    retest = pd.to_numeric(treated["retest_result"], errors="coerce")
    treatment = pd.DataFrame({
        "treat_id": treated["visit_id"].astype(str),
        "person_key": treated["person_id"].astype(str),
        "regimen": treated["treatment_plan"].astype(int).map(TREATMENT_NAME).fillna(""),
        "start_date": treated["start_date"].fillna("").astype(str),
        "end_date": "",
        "retest_date": "",
        "retest_result": retest.map({0.0: "N", 1.0: "P", 2.0: "G"}).fillna(""),
        "eradicated": retest.eq(0.0),
    })

    # 推流随访：到诊状态机 → V1 到诊 / V2 待随访 / V3 失访
    followup = pd.DataFrame({
        "follow_id": s3["referral_id"].astype(str),
        "person_key": s3["person_id"].astype(str),
        "referral_no": s3["referral_id"].astype(str),
        "push_channel": s3["notify_channel"].map({1: "短信", 2: "电话", 3: "小程序", 4: "人工"}).fillna(""),
        "respond_flag": s3["arrival_status"].astype(int).isin([2, 3]),
        "visit_status": s3["arrival_status"].astype(int).map(ARRIVAL_TO_STATUS).fillna("V2"),
        "follow_round": 1,
    })

    # 溯源保真表（原样保留，供源库对账；不入平台库）
    return {
        "persons": persons, "visits": visits, "endoscopy": endoscopy,
        "treatment": treatment, "followup": followup,
        "source_lis": raw["S6_SOURCE_LIS"],
        "referral": s3,
    }


def prelabel_states_real(v: pd.DataFrame, treat: pd.DataFrame) -> dict[str, tuple[str, str]]:
    """method=3/4 路径的感染状态预标（R-S6 优先）。

    - 阳性（血清/粪便，无 UBT 确认）→ A类人工（R-S6：单一方法不能单独确诊现症感染）
    - 不确定 → S4（灰区待复检，复检决策对象）
    - 阴性 + 既往根除史 → S3（B 类交叉复核：转归证据为 S5 拍平字段，降级使用）
    - 阴性 → S1（披露：血清阴性非确诊，窗口期存在）
    """
    eradicated = (treat.groupby("resident_id")["eradicated"].any()
                  if len(treat) else pd.Series(dtype=bool))
    latest = v.drop_duplicates("resident_id", keep="last").set_index("resident_id")

    def _state(rid: str) -> tuple[str, str]:
        if rid not in latest.index:
            return "S5", "B5"
        row = latest.loc[rid]
        judge = row["test_judge"]
        if judge == "X":
            return "S5", "B5"
        if judge == "G":
            return "S4", "B5"  # 不确定（含 <5、>100、10-20 混合带）→ 复检决策
        if judge == "P":
            return "A类人工", "B6"  # R-S6：血清/粪便阳性，无 UBT 确认 → 人工
        # 阴性
        hx = bool(row.get("hx_eradication", False))
        if hx or eradicated.get(rid, False):
            return "S3", "B3"
        return "S1", "B2"

    return {rid: _state(rid) for rid in latest.index}


# ════════════════════════════════════════════════════════════════════
# 真实样例管线（与 run_pipeline 同构；主索引沿用医院 person_id，跳过 R1-R4）
# ════════════════════════════════════════════════════════════════════

def run_real_pipeline(raw: dict[str, pd.DataFrame]) -> dict:
    """S0–S6 真实样例 → 全量加工结果（DWD + ADS + 标注）。

    与演示管线的差异：
    - 主索引：医院源库已做（person_id 全局唯一、一人一行），跳过 R1-R4，
      resident_id = person_id（UUID 代理键）；
    - 感染状态预标走 method=3/4 路径（R-S6：血清/粪便阳性 → A类人工）；
    - 标注不做模拟双标（真实双标由标注工作流回填后再过 G5）。
    """
    from app.services.hpcv import pipeline

    persons = raw["persons"]
    dim = pd.DataFrame({
        "resident_id": persons["person_no"],
        "age": persons["age"].astype(int),
        "gender": persons["sex_code"].map({1: "男", 2: "女", 9: "未知"}),
        "community_code": persons["community_code"],
    })
    dim["age_group"] = dim["age"].apply(pipeline.age_group)
    dim["merge_status"] = "独立"

    key_to_rid = dict(zip(persons["person_no"], persons["person_no"]))  # 恒等：医院主索引
    v = pipeline.valid_person_flags(pipeline.resolve_visits(raw["visits"], key_to_rid))
    endo = raw["endoscopy"].copy()
    endo["resident_id"] = endo["person_key"].map(key_to_rid)
    endo = pipeline.grade_endoscopy(endo)
    follow = raw["followup"].copy()
    follow["resident_id"] = follow["person_key"].map(key_to_rid)
    treat = raw["treatment"].copy()
    treat["resident_id"] = treat["person_key"].map(key_to_rid)

    states = prelabel_states_real(v, treat)
    eradicated = (treat.groupby("resident_id")["eradicated"].any()
                  if len(treat) else pd.Series(dtype=bool))
    labels = pipeline.build_labels(v, treat, endo, states, simulate_double=False)
    district = str(raw["persons"]["district_code"].iloc[0]) if len(raw["persons"]) else "330302"
    ads = pipeline.build_ads(dim, v, endo, follow, labels, states, eradicated,
                             district_code=district)

    return {
        "dim": dim, "visits": v, "endoscopy": endo, "followup": follow,
        "treatment": treat, "labels": labels, "ads": ads,
        "merge_log": pd.DataFrame(columns=["rule", "confidence", "from_key",
                                           "to_resident", "action"]),
        "pending": [], "states": states, "eradicated": eradicated,
        "persons_count": len(persons), "ods_count": int(len(raw["visits"])),
        "device": None, "source_lis": raw.get("source_lis"),
    }
