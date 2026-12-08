# -*- coding: utf-8 -*-
"""医院样例数据（hp_csv_2000）逐表体检：结构 / 行数 / 质量 / 与数据字典和本平台模型的对照。

只读分析，不改任何样例文件。运行：python -I analyze_hospital_sample.py <extract_dir>
"""
import os
import sys

import pandas as pd

BASE = sys.argv[1] if len(sys.argv) > 1 else r"D:\APPs\大数据燎原1207课题研究\课题大数据高价培训\hp_sample_2000_extract\hp_csv_2000"
TABLES = ["S0_COHORT", "S1_SCREEN", "S2_TEST", "S3_REFERRAL", "S4_VISIT", "S5_FOLLOWUP", "S6_SOURCE_LIS"]


def sec(t):
    print(f"\n{'=' * 64}\n{t}\n{'=' * 64}")


frames = {}
for t in TABLES:
    p = os.path.join(BASE, f"{t}.csv")
    df = pd.read_csv(p, encoding="utf-8-sig")
    frames[t] = df
    sec(f"{t}  rows={len(df)}  cols={len(df.columns)}")
    print("columns:", list(df.columns))

# ── S0 人群定位 ──
s0 = frames["S0_COHORT"]
sec("S0 人群定位")
print("person_id 唯一性:", s0.person_id.nunique(), "/", len(s0))
print("id_hash 唯一性:", s0.id_hash.nunique(), "/", len(s0))
print("性别分布:", s0.gender.value_counts().to_dict())
print("年龄: min", s0.age.min(), "max", s0.age.max(), "mean", round(s0.age.mean(), 1))
print("年龄超范围(>75):", int((s0.age > 75).sum()), " (<18):", int((s0.age < 18).sum()))
print("授权状态:", s0.consent_status.value_counts().to_dict())
print("纳入标志:", s0.include_flag.value_counts().to_dict())
print("排除原因:", s0.exclude_reason.value_counts(dropna=False).to_dict())
print("来源渠道:", s0.source_channel.value_counts().to_dict())
print("风险标签(非空):", int(s0.risk_tags.notna().sum()))
print("risk_tags 取值 TOP:", s0.risk_tags.value_counts().head(6).to_dict())
print("批次:", s0.cohort_id.value_counts().to_dict())
print("区县:", s0.district_code.value_counts().to_dict())

# ── S1 初筛 ──
s1 = frames["S1_SCREEN"]
sec("S1 初筛问卷")
print("screen_id 唯一:", s1.screen_id.nunique(), "/", len(s1))
print("person 覆盖:", s1.person_id.nunique(), "人；人均筛查次数", round(len(s1) / s1.person_id.nunique(), 2))
print("血清方法:", s1.sero_method.value_counts().to_dict())
print("血清结果:", s1.sero_result.value_counts().to_dict())
print("风险等级:", s1.risk_level.value_counts().to_dict())
print("风险评分: min", s1.risk_score.min(), "max", s1.risk_score.max())
print("疑似标记:", s1.suspected_flag.value_counts().to_dict())
print("报警症状:", s1.sym_alarm.value_counts().to_dict())
print("授权标志 consent_flags:", s1.consent_flags.value_counts().to_dict())
print("根除史:", s1.hx_eradication.value_counts().to_dict())
print("问卷版本:", s1.q_version.value_counts().to_dict())
print("筛查日期范围:", s1.screen_date.min(), "→", s1.screen_date.max())

# ── S2 检测 ──
s2 = frames["S2_TEST"]
sec("S2 检测结果")
print("test_id 唯一:", s2.test_id.nunique(), "/", len(s2))
print("方法分布:", s2.method.value_counts().to_dict())
print("结果分布:", s2.result.value_counts().to_dict())
print("严重程度:", s2.grade.value_counts().to_dict())
print("cutoff 分布:", s2.cutoff.value_counts().to_dict())
print("dob 非空:", int(s2.dob_value.notna().sum()), " dpm 非空:", int(s2.dpm_value.notna().sum()))
print("qc_flag:", s2.qc_flag.value_counts().to_dict())
print("复检标志:", s2.retest_flag.value_counts().to_dict())
print("试剂效期范围:", s2.reagent_expiry.min(), "→", s2.reagent_expiry.max())
print("检测日期范围:", s2.test_date.min(), "→", s2.test_date.max())
# jieguozhi 原值回看（经 S6）
s6 = frames["S6_SOURCE_LIS"]
sec("S6 源库检验原始记录（保真表）")
print("rows:", len(s6), " 报告单:", s6.baogao_id.nunique(), " 病人:", s6.bingren_id.nunique())
print("检验项目:", s6.ceshi_mmc.value_counts().head(8).to_dict())
print("结果原值 TOP:", s6.jieguozhi.value_counts().head(10).to_dict())
print("单位:", s6.jieguodw.value_counts().head(6).to_dict())
print("异常提示:", s6.yichangjgts.value_counts().to_dict())
print("检验方法:", s6.jianyanff.value_counts().head(5).to_dict())

# ── S3 推流 ──
s3 = frames["S3_REFERRAL"]
sec("S3 推流转诊")
print("rows:", len(s3), " person 覆盖:", s3.person_id.nunique())
print("推流级别:", s3.push_level.value_counts().to_dict())
print("命中规则:", s3.push_reason.value_counts().to_dict())
print("到诊状态:", s3.arrival_status.value_counts().to_dict())
print("通知渠道:", s3.notify_channel.value_counts().to_dict())

# ── S4 诊疗 ──
s4 = frames["S4_VISIT"]
sec("S4 诊疗记录")
print("rows:", len(s4), " person 覆盖:", s4.person_id.nunique())
print("就诊类型:", s4.visit_type.value_counts().to_dict())
print("内镜标志:", s4.endoscopy_flag.value_counts().to_dict())
print("治疗方案:", s4.treatment_plan.value_counts().to_dict())
print("根除转归:", s4.eradication_status.value_counts().to_dict())
print("诊断 TOP:", s4.diagnosis_code.value_counts().head(8).to_dict())
print("数据来源:", s4.data_source.value_counts().to_dict())
print("用药明细非空:", int(s4.drug_json.notna().sum()))

# ── S5 随访 ──
s5 = frames["S5_FOLLOWUP"]
sec("S5 随访管理")
print("rows:", len(s5), " 家庭:", s5.family_id.nunique())
print("关系:", s5.relation.value_counts().to_dict())
print("成员筛查状态:", s5.screen_status.value_counts().to_dict())
print("成员结果:", s5.member_result.value_counts(dropna=False).to_dict())
print("治疗转归:", s5.outcome.value_counts().to_dict())
print("复查结果:", s5.retest_result.value_counts(dropna=False).to_dict())
print("风险因素:", s5.risk_factor.value_counts().head(6).to_dict())

# ── 跨表一致性 ──
sec("跨表一致性")
p_s0 = set(s0.person_id)
for t, df in (("S1", s1), ("S3", s3), ("S4", s4)):
    orphan = len(set(df.person_id) - p_s0)
    print(f"{t} 的 person_id 不在 S0: {orphan}")
screen_ids = set(s1.screen_id)
orphan_s2 = len(set(s2.screen_id) - screen_ids)
print("S2.screen_id 不在 S1:", orphan_s2)
test_ids = set(s2.test_id)
print("S3.test_id 不在 S2:", len(set(s3.test_id) - test_ids))
print("S4.referral_id 不在 S3:", len(set(s4.referral_id.dropna()) - set(s3.referral_id)))
# 阳性但无推流
pos_tests = set(s2.loc[s2.result == 1, "test_id"])
referred_tests = set(s3.test_id)
print(f"S2 阳性 {len(pos_tests)} 条，其中已推流 {len(pos_tests & referred_tests)} 条（未推流 {len(pos_tests - referred_tests)}）")
# 授权四项与 S2 可用性
consent_ok = s1.consent_flags.astype(str).str.fullmatch("1111")
print("S1 四项授权齐全:", int(consent_ok.sum()), "/", len(s1))
print("S1 同一 person 多次筛查:", int((s1.person_id.value_counts() > 1).sum()), "人")
print("S2 同一 screen 多次检测:", int((s2.screen_id.value_counts() > 1).sum()), "条筛查")
