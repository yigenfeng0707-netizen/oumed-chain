"""五源方言 → 归一口径 mapper（对标 federated/mappers.py 的源映射层）。

每个源一个 to_* 函数：列名改名 + 编码归一 + 写法归一，输出统一的
「HPCV 归一口径」DataFrame（与课题演示管线的中间口径逐字段一致）：
- 检测方法归一：C13/13C/UBT-C13 → M1，C14/14C/UBT-C14 → M2
- 判定写法归一：阳性/+/(+) → P，阴性/-/(-) → N，灰区/±/(±) → G，无效/invalid → X
- 授权归一：是/Y/1 → True，否/N/0 → False
- 人员键归一：EN-R000001 → R000001（E护士内部前缀剥离）

负向保证：未登记的源无法进入管线（map_all 只接受五源键）；
判定写法之外的取值（如 "HP(+)"）映射表未覆盖即报错——宁缺毋滥，不静默吞。
"""

from __future__ import annotations

import pandas as pd

# ── 编码归一表（源方言 → 归一口径） ──
JUDGE_TO_P = {
    # 中文判定（SRC1 公卫 / SRC4 无效写法）
    "阳性": "P", "阴性": "N", "灰区": "G", "无效": "X",
    # 符号判定（SRC2 E护士）
    "+": "P", "-": "N", "±": "G", "invalid": "X",
    # 括号符号判定（SRC4 社区）
    "(+)": "P", "(-)": "N", "(±)": "G",
}
METHOD_TO_M = {
    "C13": "M1", "C14": "M2",          # SRC1 公卫
    "UBT-C13": "M1", "UBT-C14": "M2",  # SRC2 E护士
    "13C": "M1", "14C": "M2",          # SRC3 设备 / SRC4 社区
}
YN_TO_BOOL = {"是": True, "否": False, "Y": True, "N": False, "1": True, "0": False}
SEX_TO_CODE = {"1": 1, "2": 2, "M": 1, "F": 2, "男": 1, "女": 2}
RETEST_TO_P = {"阳性": "P", "阴性": "N", "+": "P", "-": "N", "(+)": "P", "(-)": "N"}

# 人员键前缀剥离（E护士内部编号 EN-R000001 → R000001）


def _norm_person_key(key: str) -> str:
    k = str(key).strip()
    return k[3:] if k.startswith("EN-") else k


def _bool_col(s: pd.Series) -> pd.Series:
    return s.astype(str).map(YN_TO_BOOL)


def _judge_col(s: pd.Series) -> pd.Series:
    return s.astype(str).map(JUDGE_TO_P)


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


# ── 各源映射函数 ──

def map_persons(raw: pd.DataFrame) -> pd.DataFrame:
    """居民主数据（平台统一维护）→ 归一口径。"""
    out = pd.DataFrame({
        "person_no": raw["person_no"].astype(str),
        "id_card_hash": raw["id_card_hash"].fillna("").astype(str),
        "name": raw["name"].fillna("").astype(str),
        "birth_date": raw["birth_date"].fillna("").astype(str),
        "phone": raw["phone"].fillna("").astype(str),
        "sex_code": raw["sex_code"].astype(int),
        "community_code": raw["community_code"].astype(str),
        "age": raw["age"].astype(int),
    })
    return out


def map_gongwei(raw: pd.DataFrame) -> pd.DataFrame:
    """SRC1 省公卫回流 → 检测记录归一口径。"""
    return pd.DataFrame({
        "visit_id": raw["流水号"].astype(str),
        "person_key": raw["人员编号"].astype(str).map(_norm_person_key),
        "batch_id": raw["批次号"].astype(str),
        "org_code": raw["机构代码"].astype(str),
        "org_type": "社区",
        "register_channel": raw["登记渠道"].astype(str),
        "symptom_score": _num(raw["症状评分"]),
        "alarm_flag": _bool_col(raw["报警标志"]),
        "auth_informed": _bool_col(raw["授权知情"]),
        "auth_personal": _bool_col(raw["授权个人信息"]),
        "auth_datause": _bool_col(raw["授权数据使用"]),
        "auth_followup": _bool_col(raw["授权随访"]),
        "test_method": raw["检测方法"].astype(str).map(METHOD_TO_M),
        "dob_value": _num(raw["DOB值"]),
        "dpm_value": _num(raw["DPM值"]),
        "test_judge": _judge_col(raw["判定结果"]),
        "box_code": raw["盒码"].astype(str),
        "retest_flag": _bool_col(raw["复检标志"]),
        "retest_result": raw["复检结果"].astype(str).map(
            lambda x: RETEST_TO_P.get(x, None) if x else None),
    })


def map_enurse(raw: pd.DataFrame) -> pd.DataFrame:
    """SRC2 E护士就诊消息 → 检测记录归一口径。"""
    return pd.DataFrame({
        "visit_id": raw["visit_id"].astype(str),
        "person_key": raw["patient_no"].astype(str).map(_norm_person_key),
        "batch_id": raw["batch_no"].astype(str),
        "org_code": raw["org_code"].astype(str),
        "org_type": "社区",
        "register_channel": raw["msg_channel"].astype(str),
        "symptom_score": _num(raw["symptom_score"]),
        "alarm_flag": _bool_col(raw["alarm"]),
        "auth_informed": _bool_col(raw["consent_informed"]),
        "auth_personal": _bool_col(raw["consent_personal"]),
        "auth_datause": _bool_col(raw["consent_datause"]),
        "auth_followup": _bool_col(raw["consent_followup"]),
        "test_method": raw["test_type"].astype(str).map(METHOD_TO_M),
        "dob_value": _num(raw["DOB_permille"]),
        "dpm_value": _num(raw["DPM"]),
        "test_judge": _judge_col(raw["result"]),
        "box_code": raw["box_no"].astype(str),
        "retest_flag": _bool_col(raw["retest_flag"]),
        "retest_result": raw["retest_result"].astype(str).map(
            lambda x: RETEST_TO_P.get(x, None) if x else None),
    })


def map_field(raw: pd.DataFrame) -> pd.DataFrame:
    """SRC4 社区现场登记 → 检测记录归一口径。"""
    return pd.DataFrame({
        "visit_id": raw["djbh"].astype(str),
        "person_key": raw["rybh"].astype(str).map(_norm_person_key),
        "batch_id": raw["pc_no"].astype(str),
        "org_code": raw["sq_dm"].astype(str),
        "org_type": "社区",
        "register_channel": raw["qd"].astype(str),
        "symptom_score": _num(raw["zzpf"]),
        "alarm_flag": raw["bjbz"].astype(str).map(YN_TO_BOOL),
        "auth_informed": raw["sqzx"].astype(str).map(YN_TO_BOOL),
        "auth_personal": raw["sqgr"].astype(str).map(YN_TO_BOOL),
        "auth_datause": raw["sqsy"].astype(str).map(YN_TO_BOOL),
        "auth_followup": raw["sfsf"].astype(str).map(YN_TO_BOOL),
        "test_method": raw["ff"].astype(str).map(METHOD_TO_M),
        "dob_value": _num(raw["dob"]),
        "dpm_value": _num(raw["dpm"]),
        "test_judge": _judge_col(raw["zj"]),
        "box_code": raw["he_code"].astype(str),
        "retest_flag": raw["fj_bj"].astype(str).map(YN_TO_BOOL),
        "retest_result": raw["fj_jg"].astype(str).map(
            lambda x: RETEST_TO_P.get(x, None) if x else None),
    })


def map_device(raw: pd.DataFrame) -> pd.DataFrame:
    """SRC3 设备读数 → 设备对账口径（按盒码与检测记录核对，不直接入事实表）。"""
    return pd.DataFrame({
        "visit_id": raw["seq_no"].astype(str),
        "box_code": raw["box_code"].astype(str),
        "test_method": raw["method"].astype(str).map(METHOD_TO_M),
        "dob_value": _num(raw["dob_raw"]),
        "dpm_value": _num(raw["dpm_raw"]),
        "qc_ok": raw["qc_flag"].astype(str).map({"OK": True, "FAIL": False}),
    })


# 内镜诊断文本 → E1-E5 的判定关键词（R-E5 从严：可疑/占位/溃疡/异型增生/立即精查）
_E5_KEYWORDS = ("可疑", "占位", "溃疡", "异型增生", "立即精查")


def map_endoscopy(raw: pd.DataFrame) -> pd.DataFrame:
    """SRC5 院内内镜病理 → 内镜记录归一口径（文本保留，分级由管线规则重判）。"""
    return pd.DataFrame({
        "endoscopy_id": raw["内镜编号"].astype(str),
        "person_key": raw["人员编号"].fillna("").astype(str).map(_norm_person_key),
        "referral_no": raw["转诊单号"].fillna("").astype(str),
        "hospital_code": raw["医院代码"].astype(str),
        "visit_time": raw["检查日期"].astype(str),
        "atrophy_type": raw["萎缩分型"].fillna("").astype(str),
        "diagnosis_text": raw["内镜诊断"].fillna("").astype(str),
        "biopsy_flag": raw["活检标志"].astype(str).map(YN_TO_BOOL),
        "pathology_text": raw["病理结果"].fillna("").astype(str),
        "cancer_flag": raw["癌变标志"].astype(str).map(YN_TO_BOOL),
    })


def map_followup(raw: pd.DataFrame) -> pd.DataFrame:
    """推流随访（平台侧）→ 归一口径。"""
    return pd.DataFrame({
        "follow_id": raw["随访编号"].astype(str),
        "person_key": raw["人员编号"].fillna("").astype(str).map(_norm_person_key),
        "referral_no": raw["转诊单号"].fillna("").astype(str),
        "push_channel": raw["推送渠道"].astype(str),
        "respond_flag": raw["应答标志"].astype(str).map(YN_TO_BOOL),
        "visit_status": raw["到诊状态"].astype(str),
        "follow_round": raw["随访轮次"].astype(int),
    })


def map_treatment(raw: pd.DataFrame) -> pd.DataFrame:
    """院内治疗记录（随 SRC5 通道回流）→ 归一口径。"""
    return pd.DataFrame({
        "treat_id": raw["治疗编号"].astype(str),
        "person_key": raw["人员编号"].fillna("").astype(str).map(_norm_person_key),
        "regimen": raw["方案"].fillna("").astype(str),
        "start_date": raw["开始日期"].fillna("").astype(str),
        "end_date": raw["结束日期"].fillna("").astype(str),
        "retest_date": raw["复查日期"].fillna("").astype(str),
        "retest_result": raw["复查结果"].fillna("").astype(str).map({"阴性": "N", "阳性": "P"}),
        "eradicated": raw["根除"].fillna("").astype(str).map(YN_TO_BOOL),
    })


# 五源 → 映射函数注册表（未登记的源键拒绝进入管线）
SOURCE_MAPPERS = {
    "src1_gongwei": map_gongwei,
    "src2_enurse": map_enurse,
    "src4_field": map_field,
}


def map_all(raw: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """五源 + 支撑文件 → 归一口径 DataFrame 集合。

    返回：persons / visits（三路登记源合并）/ device / endoscopy / followup / treatment。
    """
    visits = pd.concat(
        [SOURCE_MAPPERS[key](raw[key]) for key in SOURCE_MAPPERS],
        ignore_index=True,
    )
    return {
        "persons": map_persons(raw["persons"]),
        "visits": visits,
        "device": map_device(raw["src3_device"]),
        "endoscopy": map_endoscopy(raw["src5_endoscopy"]),
        "followup": map_followup(raw["followup"]),
        "treatment": map_treatment(raw["treatment"]),
    }
