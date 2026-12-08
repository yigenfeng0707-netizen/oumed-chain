# -*- coding: utf-8 -*-
"""
HPCV-GV1.0 五源差异化数据生成器（医疗数链平台接入版）
=====================================================
与燎原课题演示数据【同种子 42、同生成逻辑】：居民 / 检测 / 内镜 / 随访 / 治疗的
逻辑值与课题 demo（demo_dataset/generate_demo.py）逐项一致，可作为跨项目对账基线；
源侧按真实方言渲染——五源列名 / 编码 / 人员键格式互异（公卫中文列 + 证件哈希、
E护士英文列 + EN- 前缀、社区拼音列、设备裸读数、院内内镜文本），供平台
services/hpcv/mappers.py 做归一映射（写法归一 阳性/+/(+)→P 等）。

注入缺陷与课题一致：24 条重复登记（R2 合并）、授权缺项、灰区未复检、
试剂失效、治疗后复发（R-SC 冲突）。

身份属性（姓名/出生日期/手机号/证件号哈希）由独立种子派生，只存在于 ODS 文件层；
平台库不落任何直接标识符（仅 HPCV 代理键 + 人口学泛化字段）。

运行：cd backend && python scripts/generate_hpcv_sources.py
输出：../data/hpcv/raw/*.csv
"""
import hashlib
import os

import numpy as np
import pandas as pd

rng = np.random.default_rng(42)            # 主生成序列（与课题 demo 逐字一致）
rng_pii = np.random.default_rng(20260810)  # 身份属性派生（独立种子，不干扰主序列）

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "data", "hpcv", "raw")
os.makedirs(OUT, exist_ok=True)

N_RESIDENTS = 1200
COMMUNITIES = [f"LCS-LCQ-{i:03d}" for i in range(1, 11)]

# ── 1. 人口学与潜在真实感染状态（与课题 demo 逐字一致） ──
age = np.clip(rng.normal(52, 13, N_RESIDENTS), 18, 75).astype(int)
gender = rng.choice([1, 2], N_RESIDENTS, p=[0.48, 0.52])  # 1 男 2 女
community = rng.choice(COMMUNITIES, N_RESIDENTS)
latent = rng.choice([0, 1, 2], N_RESIDENTS, p=[0.45, 0.40, 0.15])
symptom_score = np.clip(
    np.where(latent == 1, rng.normal(55, 18, N_RESIDENTS), rng.normal(35, 15, N_RESIDENTS)),
    0, 100,
).astype(int)
alarm_flag = rng.random(N_RESIDENTS) < np.where(latent == 1, 0.04, 0.015)

# ── 2. 检测记录（一检一行；70% 一检 / 25% 两检 / 5% 三检） ──
n_visits = rng.choice([1, 2, 3], N_RESIDENTS, p=[0.70, 0.25, 0.05])


def make_result(lat, method):
    """按潜在状态生成检测结果；约 6% 落入灰区，约 1% 试剂失效。"""
    u = rng.random()
    if u < 0.010:  # 试剂失效 → X
        return None, None, "X"
    if rng.random() < 0.060:  # 灰区（复检区间优先：DOB [3.8,4.2)，DPM [90,110)）
        if method == "M1":
            return round(float(rng.uniform(3.8, 4.19)), 2), None, "G"
        return None, round(float(rng.uniform(90, 109)), 1), "G"
    if lat == 1:  # 现症感染 → 阳性
        if method == "M1":
            return round(float(np.clip(rng.normal(9.5, 3.0), 4.4, 30.0)), 2), None, "P"
        return None, round(float(np.clip(rng.normal(320, 130), 115, 999)), 1), "P"
    # 未感染或已根除 → 阴性
    if method == "M1":
        return round(float(np.clip(rng.normal(1.5, 0.8), 0.2, 3.7)), 2), None, "N"
    return None, round(float(np.clip(rng.normal(42, 16), 5, 88)), 1), "N"


visits = []
vid = 0
for i in range(N_RESIDENTS):
    for k in range(n_visits[i]):
        vid += 1
        method = "M1" if rng.random() < 0.70 else "M2"
        dob, dpm, judge = make_result(int(latent[i]), method)
        # 四项授权：96% 齐备，4% 缺一项
        auth = [True, True, True, True]
        if rng.random() < 0.04:
            auth[rng.integers(0, 4)] = False
        visits.append({
            "visit_id": f"V{vid:06d}",
            "src_resident_key": f"R{i:06d}",   # 源系统人员键（未合并）
            "resident_row": i,                  # 生成期索引，便于回溯
            "batch_id": f"B2026M{rng.integers(11, 13):02d}-{rng.integers(1, 5):03d}",
            "org_code": community[i],
            "org_type": "社区",
            "register_channel": rng.choice(["现场", "接诊弹窗", "公卫回流"], p=[0.6, 0.3, 0.1]),
            "symptom_score": int(symptom_score[i]),
            "alarm_flag": bool(alarm_flag[i]),
            "auth_informed": auth[0], "auth_personal": auth[1],
            "auth_datause": auth[2], "auth_followup": auth[3],
            "test_method": method,
            "dob_value": dob, "dpm_value": dpm,
            "test_judge": judge,
            "box_code": f"BOX{vid:08d}",
        })
visits_df = pd.DataFrame(visits)

# ── 3. 注入缺陷一：重复登记（同一人换一个源系统键再登记一次，约 2%） ──
dup_idx = rng.choice(N_RESIDENTS, size=24, replace=False)
dup_rows = []
for i in dup_idx:
    base = visits_df[visits_df["resident_row"] == i].iloc[0].copy()
    base["visit_id"] = f"V{900000 + len(dup_rows):06d}"
    base["src_resident_key"] = f"R{i:06d}D"      # 同一人、不同源键 → R2 合并候选
    base["register_channel"] = "公卫回流"
    dup_rows.append(base)
visits_df = pd.concat([visits_df, pd.DataFrame(dup_rows)], ignore_index=True)

# ── 4. 注入缺陷二：部分灰区未复检（30%）；复检回传结果重判 ──
grey_mask = visits_df["test_judge"] == "G"
visits_df["retest_flag"] = grey_mask
retest_result = []
for idx, row in visits_df.iterrows():
    if not grey_mask[idx]:
        retest_result.append(None)
        continue
    if rng.random() < 0.06:                       # 6% 未回 → 保持灰区（闭环率约 94%）
        retest_result.append(None)
    else:                                          # 复检回传：按潜在状态重判
        lat = int(latent[row["resident_row"]])
        if lat == 1:
            retest_result.append("P")
        else:
            retest_result.append("N")
visits_df["retest_result"] = retest_result

# ── 5. 内镜精查（约 55% 的阳性者转诊到诊） ──
endo_rows = []
eid = 0
positive_mask = visits_df["test_judge"] == "P"
for i in sorted(set(visits_df.loc[positive_mask, "resident_row"])):
    if rng.random() < 0.55:
        eid += 1
        grade = rng.choice(["E1", "E2", "E3", "E4", "E5"], p=[0.25, 0.30, 0.22, 0.15, 0.08])
        endo_rows.append({
            "endoscopy_id": f"E{eid:06d}", "resident_row": i,
            "referral_no": f"REF{i:06d}", "hospital_code": "WZ-ZXYY",
            "visit_time": f"2026-{rng.integers(11, 13):02d}-{rng.integers(1, 28):02d}",
            "atrophy_type": {"E1": "", "E2": "C1", "E2b": "C2", "E3": "C3", "E4": "O2", "E5": ""}.get(grade, ""),
            "endo_class_raw": grade,          # 院内原始分级（渲染为文本后由平台规则重判）
            "biopsy_flag": grade in ("E4", "E5"),
            "pathology_result": {"E4": "萎缩性胃炎伴肠化", "E5": "可疑异型增生"}.get(grade, ""),
            "cancer_flag": grade == "E5",
        })
endo_df = pd.DataFrame(endo_rows)

# ── 6. 随访（阳性推送：60% 到诊 / 15% 失访 / 25% 待随访） ──
follow_rows = []
fid = 0
for i in sorted(set(visits_df.loc[positive_mask, "resident_row"])):
    fid += 1
    r = rng.random()
    status = "V1" if r < 0.60 else ("V2" if r < 0.75 else "V3")
    follow_rows.append({
        "follow_id": f"F{fid:06d}", "resident_row": i,
        "referral_no": f"REF{i:06d}", "push_channel": rng.choice(["电话", "短信", "AI语音"]),
        "respond_flag": status != "V3" or rng.random() < 0.5,
        "visit_status": status, "follow_round": 1,
    })
follow_df = pd.DataFrame(follow_rows)

# ── 7. 根除治疗（到诊者 70% 接受治疗，其中 80% 复查转阴 → S3） ──
treat_rows = []
tid = 0
for _, f in follow_df.iterrows():
    if f["visit_status"] == "V1" and rng.random() < 0.70:
        tid += 1
        retest_neg = rng.random() < 0.80
        treat_rows.append({
            "treat_id": f"T{tid:06d}", "resident_row": int(f["resident_row"]),
            "regimen": "铋剂四联", "start_date": "2026-12-01", "end_date": "2026-12-14",
            "retest_date": "2027-01-15" if retest_neg else "",
            "retest_result": "N" if retest_neg else "P",
            "eradicated": retest_neg,
        })
treat_df = pd.DataFrame(treat_rows)

# ── 7b. 注入缺陷三：治疗后复发（5 例 → 演示 R-SC 冲突人工标注） ──
relapse_rows = []
if len(treat_df):
    treated_ok = treat_df[treat_df["eradicated"] == True]["resident_row"].unique()  # noqa: E712
    for j, i in enumerate(rng.choice(treated_ok, size=min(5, len(treated_ok)), replace=False)):
        relapse_rows.append({
            "visit_id": f"V{950001 + j:06d}", "src_resident_key": f"R{i:06d}",
            "resident_row": int(i), "batch_id": "B2027M01-001",
            "org_code": community[i], "org_type": "社区", "register_channel": "现场",
            "symptom_score": int(symptom_score[i]), "alarm_flag": bool(alarm_flag[i]),
            "auth_informed": True, "auth_personal": True, "auth_datause": True, "auth_followup": True,
            "test_method": "M1", "dob_value": round(float(rng.uniform(5.0, 12.0)), 2),
            "dpm_value": None, "test_judge": "P", "box_code": f"BOX{950001 + j:08d}",
        })
    visits_df = pd.concat([visits_df, pd.DataFrame(relapse_rows)], ignore_index=True)

# ══════════════════════════════════════════════════════════════════
# 身份属性派生（独立种子；只写 ODS 文件层，平台库不落直接标识符）
# ══════════════════════════════════════════════════════════════════
SURNAMES = "王李张刘陈杨赵黄周吴徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程苏魏吕丁任卢姚沈钟姜崔谭陆范汪廖石金韦贾夏付方邹熊白孟秦邱侯江尹薛闫段雷龙黎史陶贺毛郝顾龚邵万钱严赖覃洪武莫孔汤"
GIVEN = "芳娟敏静丽强伟磊洪勇军杰涛超霞平辉刚华明志伟永建家国小红晓春梅燕云娟艳玉兰凤洁桂英"
SEX_CN = {1: "男", 2: "女"}


def _name(idx: int) -> str:
    s = SURNAMES[int(rng_pii.integers(0, len(SURNAMES)))]
    n = 1 + int(rng_pii.integers(0, 2))
    g = "".join(GIVEN[int(rng_pii.integers(0, len(GIVEN)))] for _ in range(n))
    return s + g


def _id_hash(idx: int, birth: str, corrupt: bool = False) -> str:
    """合成身份证号 → 域内加盐哈希（演示用 sha256 截断；真实部署为 KMS/HSM 托管 HMAC）。"""
    seq = f"{idx:04d}"
    if corrupt:
        seq = f"{(idx + 1) % 10000:04d}"  # 错录一位 → R1 不命中，走 R2
    raw = f"330302{birth}{seq}#{idx}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


names = [_name(i) for i in range(N_RESIDENTS)]
births = [f"{2026 - int(age[i]):04d}-{int(rng_pii.integers(1, 13)):02d}-{int(rng_pii.integers(1, 28)):02d}"
          for i in range(N_RESIDENTS)]
phones = [f"138{i:08d}" for i in range(N_RESIDENTS)]  # 唯一：杜绝跨居民误合并

person_rows = []
for i in range(N_RESIDENTS):
    person_rows.append({
        "person_no": f"R{i:06d}", "id_card_hash": _id_hash(i, births[i].replace("-", "")),
        "name": names[i], "birth_date": births[i], "phone": phones[i],
        "sex_code": int(gender[i]), "community_code": community[i], "age": int(age[i]),
    })
for i in dup_idx:  # 重复登记：同姓名/出生/手机（→R2 自动合并），证件号错录（→R1 不命中）
    person_rows.append({
        "person_no": f"R{i:06d}D", "id_card_hash": _id_hash(int(i), births[int(i)].replace("-", ""), corrupt=True),
        "name": names[int(i)], "birth_date": births[int(i)], "phone": phones[int(i)],
        "sex_code": int(gender[int(i)]), "community_code": community[int(i)], "age": int(age[int(i)]),
    })
persons = pd.DataFrame(person_rows)
_key2pii = persons.set_index("person_no")

# ══════════════════════════════════════════════════════════════════
# 五源方言渲染（列名/编码/人员键格式互异；逻辑值与课题 demo 一致）
# ══════════════════════════════════════════════════════════════════
JUDGE_CN = {"P": "阳性", "N": "阴性", "G": "灰区", "X": "无效"}
JUDGE_SYM = {"P": "+", "N": "-", "G": "±", "X": "invalid"}
JUDGE_PAR = {"P": "(+)", "N": "(-)", "G": "(±)", "X": "无效"}
METHOD_GW = {"M1": "C13", "M2": "C14"}
METHOD_EN = {"M1": "UBT-C13", "M2": "UBT-C14"}
METHOD_DEV = {"M1": "13C", "M2": "14C"}
YN = {True: "是", False: "否"}
YN01 = {True: "1", False: "0"}
SEX_MF = {1: "M", 2: "F"}


def _retest_cn(x):
    return "" if pd.isna(x) else JUDGE_CN.get(x, str(x))


def _retest_sym(x):
    return "" if pd.isna(x) else JUDGE_SYM.get(x, str(x))


def _retest_par(x):
    return "" if pd.isna(x) else JUDGE_PAR.get(x, str(x))


# SRC1 省公卫回流：中文列 + 证件哈希 + 是/否授权 + 中文判定
gw = visits_df[visits_df["register_channel"] == "公卫回流"]
src1 = pd.DataFrame({
    "流水号": gw["visit_id"], "人员编号": gw["src_resident_key"], "批次号": gw["batch_id"],
    "机构代码": gw["org_code"], "登记渠道": gw["register_channel"], "症状评分": gw["symptom_score"],
    "报警标志": gw["alarm_flag"].map(YN),
    "授权知情": gw["auth_informed"].map(YN), "授权个人信息": gw["auth_personal"].map(YN),
    "授权数据使用": gw["auth_datause"].map(YN), "授权随访": gw["auth_followup"].map(YN),
    "检测方法": gw["test_method"].map(METHOD_GW),
    "DOB值": gw["dob_value"], "DPM值": gw["dpm_value"],
    "判定结果": gw["test_judge"].map(JUDGE_CN),
    "复检标志": gw["retest_flag"].map(YN), "复检结果": gw["retest_result"].map(_retest_cn),
    "盒码": gw["box_code"],
})

# SRC2 E护士就诊消息：英文列 + EN- 前缀患者键 + Y/N 授权 + 符号判定
en = visits_df[visits_df["register_channel"] == "接诊弹窗"].copy()
en["pname"] = en["src_resident_key"].map(lambda k: _key2pii.loc[k, "name"])
en["pbirth"] = en["src_resident_key"].map(lambda k: _key2pii.loc[k, "birth_date"])
en["psex"] = en["src_resident_key"].map(lambda k: int(_key2pii.loc[k, "sex_code"]))
src2 = pd.DataFrame({
    "visit_id": en["visit_id"], "patient_no": "EN-" + en["src_resident_key"],
    "patient_name": en["pname"], "birth_date": en["pbirth"], "gender": en["psex"].map(SEX_MF),
    "org_code": en["org_code"], "msg_channel": en["register_channel"],
    "symptom_score": en["symptom_score"], "alarm": en["alarm_flag"].map(YN),
    "consent_informed": en["auth_informed"].map(YN), "consent_personal": en["auth_personal"].map(YN),
    "consent_datause": en["auth_datause"].map(YN), "consent_followup": en["auth_followup"].map(YN),
    "test_type": en["test_method"].map(METHOD_EN),
    "DOB_permille": en["dob_value"], "DPM": en["dpm_value"],
    "result": en["test_judge"].map(JUDGE_SYM),
    "retest_flag": en["retest_flag"].map(YN), "retest_result": en["retest_result"].map(_retest_sym),
    "box_no": en["box_code"], "batch_no": en["batch_id"],
})

# SRC3 设备读数：裸读数 + 质控标志（全部检测）
src3 = pd.DataFrame({
    "seq_no": visits_df["visit_id"], "box_code": visits_df["box_code"],
    "method": visits_df["test_method"].map(METHOD_DEV),
    "dob_raw": visits_df["dob_value"], "dpm_raw": visits_df["dpm_value"],
    "qc_flag": visits_df["test_judge"].map({"P": "OK", "N": "OK", "G": "OK", "X": "FAIL"}),
})

# SRC4 社区现场登记：拼音列 + 1/0 编码 + 括号符号判定
fv = visits_df[visits_df["register_channel"] == "现场"]
src4 = pd.DataFrame({
    "djbh": fv["visit_id"], "rybh": fv["src_resident_key"], "pc_no": fv["batch_id"],
    "sq_dm": fv["org_code"], "qd": fv["register_channel"], "zzpf": fv["symptom_score"],
    "bjbz": fv["alarm_flag"].map(YN01),
    "sqzx": fv["auth_informed"].map(YN01), "sqgr": fv["auth_personal"].map(YN01),
    "sqsy": fv["auth_datause"].map(YN01), "sfsf": fv["auth_followup"].map(YN01),
    "ff": fv["test_method"].map(METHOD_DEV),
    "dob": fv["dob_value"], "dpm": fv["dpm_value"],
    "zj": fv["test_judge"].map(JUDGE_PAR),
    "fj_bj": fv["retest_flag"].map(YN01), "fj_jg": fv["retest_result"].map(_retest_par),
    "he_code": fv["box_code"],
})

# SRC5 院内内镜病理：中文文本报告（无统一分级编码 → 平台按 R-E1~E5 规则重判）
ENDO_TEXT = {
    "E1": ("", "慢性浅表性胃炎，未见萎缩", ""),
    "E2": ("C1", "萎缩性胃炎，萎缩局限于胃窦", "窦部萎缩性胃炎"),
    "E3": ("C3", "萎缩性胃炎，萎缩越过胃角", "萎缩性胃炎"),
    "E4": ("O2", "萎缩性胃炎，萎缩累及体部伴肠化", "萎缩性胃炎伴肠化"),
    "E5": ("", "可疑早癌，见占位样病变，建议立即精查", "可疑异型增生"),
}
endo_rend = endo_df.copy()
endo_rend["person_no"] = endo_rend["resident_row"].map(lambda i: f"R{i:06d}")
endo_rend["atrophy_txt"] = endo_rend["endo_class_raw"].map(lambda g: ENDO_TEXT[g][0])
endo_rend["diagnosis_txt"] = endo_rend["endo_class_raw"].map(lambda g: ENDO_TEXT[g][1])
endo_rend["pathology_txt"] = endo_rend["endo_class_raw"].map(lambda g: ENDO_TEXT[g][2])
src5 = pd.DataFrame({
    "内镜编号": endo_rend["endoscopy_id"], "人员编号": endo_rend["person_no"],
    "转诊单号": endo_rend["referral_no"], "医院代码": endo_rend["hospital_code"],
    "检查日期": endo_rend["visit_time"], "萎缩分型": endo_rend["atrophy_txt"],
    "内镜诊断": endo_rend["diagnosis_txt"], "活检标志": endo_rend["biopsy_flag"].map(YN),
    "病理结果": endo_rend["pathology_txt"], "癌变标志": endo_rend["cancer_flag"].map(YN),
})

# 推流随访（平台侧记录）与院内治疗（随 SRC5 通道回流），人员键统一 person_no
follow_out = pd.DataFrame({
    "随访编号": follow_df["follow_id"],
    "人员编号": follow_df["resident_row"].map(lambda i: f"R{i:06d}"),
    "转诊单号": follow_df["referral_no"], "推送渠道": follow_df["push_channel"],
    "应答标志": follow_df["respond_flag"].map(YN), "到诊状态": follow_df["visit_status"],
    "随访轮次": follow_df["follow_round"],
})
treat_out = pd.DataFrame({
    "治疗编号": treat_df["treat_id"],
    "人员编号": treat_df["resident_row"].map(lambda i: f"R{i:06d}"),
    "方案": treat_df["regimen"], "开始日期": treat_df["start_date"],
    "结束日期": treat_df["end_date"], "复查日期": treat_df["retest_date"],
    "复查结果": treat_df["retest_result"].map({"N": "阴性", "P": "阳性"}),
    "根除": treat_df["eradicated"].map(YN),
})

# ── 落盘 ──
persons.to_csv(os.path.join(OUT, "persons.csv"), index=False, encoding="utf-8-sig")
src1.to_csv(os.path.join(OUT, "src1_gongwei.csv"), index=False, encoding="utf-8-sig")
src2.to_csv(os.path.join(OUT, "src2_enurse.csv"), index=False, encoding="utf-8-sig")
src3.to_csv(os.path.join(OUT, "src3_device.csv"), index=False, encoding="utf-8-sig")
src4.to_csv(os.path.join(OUT, "src4_field.csv"), index=False, encoding="utf-8-sig")
src5.to_csv(os.path.join(OUT, "src5_endoscopy.csv"), index=False, encoding="utf-8-sig")
follow_out.to_csv(os.path.join(OUT, "followup.csv"), index=False, encoding="utf-8-sig")
treat_out.to_csv(os.path.join(OUT, "treatment.csv"), index=False, encoding="utf-8-sig")

print("=== 五源差异化数据生成完毕（逻辑值与课题 demo 同种子对账） ===")
print(f"居民主数据（含重复键）: {len(persons)}  检测记录: {len(visits_df)}  内镜: {len(endo_df)}  "
      f"随访: {len(follow_df)}  治疗: {len(treat_df)}")
print(f"五源行数: SRC1={len(src1)} SRC2={len(src2)} SRC3={len(src3)} SRC4={len(src4)} SRC5={len(src5)}")
print(f"灰区记录: {int(grey_mask.sum())}（其中未复检 {int(((visits_df['retest_flag']) & (visits_df['retest_result'].isna())).sum())}）")
print(f"输出目录: {os.path.abspath(OUT)}")
