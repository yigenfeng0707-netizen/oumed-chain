"""HPCV 管线单元测试：主索引 R1-R4 / 有效人份五条件 / S1-S5 预标 / E1-E5 重判 / Kappa。

规则口径见 app/services/hpcv/pipeline.py 模块注释与课题字段字典 03_标注判定规则。
"""

import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.hpcv import pipeline  # noqa: E402
from app.services.hpcv.dataset_qa import _kappa  # noqa: E402


def _persons(rows):
    return pd.DataFrame(
        rows,
        columns=["person_no", "id_card_hash", "name", "birth_date", "phone",
                 "sex_code", "community_code", "age"],
    )


def _visits(rows):
    return pd.DataFrame(
        rows,
        columns=["visit_id", "person_key", "batch_id", "test_judge", "retest_result"],
    )


# ---------------------------------------------------------------------------
# 主索引 R1-R4
# ---------------------------------------------------------------------------

def test_r1_merge_by_id_hash():
    """R1 证件号哈希完全一致 → 自动合并（置信度 1.00）。"""
    persons = _persons([
        ["R000001", "hash-a", "张三", "1970-01-01", "13800000001", 1, "LCS-LCQ-001", 56],
        ["R000002", "hash-a", "张三", "1970-01-01", "13800000001", 1, "LCS-LCQ-001", 56],
        ["R000003", "hash-b", "李四", "1980-02-02", "13800000002", 2, "LCS-LCQ-002", 46],
    ])
    dim, merge, pending, key2rid = pipeline.master_index(persons)
    assert len(dim) == 2
    assert len(merge) == 1 and merge.iloc[0]["rule"] == "R1"
    assert merge.iloc[0]["confidence"] == 1.00
    assert merge.iloc[0]["action"] == "自动合并"
    assert key2rid["R000001"] == key2rid["R000002"]
    assert pending == []


def test_r2_merge_by_name_birth_phone():
    """R2 姓名+出生日期+手机号一致（证件号错录）→ 自动合并（0.90）。"""
    persons = _persons([
        ["R000001", "hash-a", "张三", "1970-01-01", "13800000001", 1, "LCS-LCQ-001", 56],
        ["R000001D", "hash-wrong", "张三", "1970-01-01", "13800000001", 1, "LCS-LCQ-001", 56],
    ])
    dim, merge, pending, key2rid = pipeline.master_index(persons)
    assert len(dim) == 1
    assert len(merge) == 1 and merge.iloc[0]["rule"] == "R2"
    assert merge.iloc[0]["confidence"] == 0.90
    assert merge.iloc[0]["from_key"] == "R000001D"
    assert merge.iloc[0]["to_resident"] == key2rid["R000001"]
    assert merge.iloc[0]["to_resident"].startswith("HPCV")
    assert pending == []


def test_r3_pending_no_auto_merge():
    """R3 姓名+出生+社区一致但手机号不一致 → 待核（宁缺毋滥，不自动合并）。"""
    persons = _persons([
        ["R000001", "hash-a", "张三", "1970-01-01", "13800000001", 1, "LCS-LCQ-001", 56],
        ["R000002", "hash-b", "张三", "1970-01-01", "13800000099", 1, "LCS-LCQ-001", 56],
    ])
    dim, merge, pending, key2rid = pipeline.master_index(persons)
    assert len(dim) == 2  # 不合并
    assert key2rid["R000001"] != key2rid["R000002"]
    assert set(dim["merge_status"]) == {"待核"}
    assert pending == ["R000001", "R000002"]
    assert merge.iloc[0]["rule"] == "R3" and merge.iloc[0]["action"] == "待核"


def test_r4_pending_name_phone():
    """R4 仅姓名+手机号一致（出生日期冲突）→ 待核。"""
    persons = _persons([
        ["R000001", "hash-a", "张三", "1970-01-01", "13800000001", 1, "LCS-LCQ-001", 56],
        ["R000002", "hash-b", "张三", "1975-05-05", "13800000001", 1, "LCS-LCQ-002", 51],
    ])
    dim, merge, pending, _ = pipeline.master_index(persons)
    assert len(dim) == 2
    assert set(dim["merge_status"]) == {"待核"}
    assert merge.iloc[0]["rule"] == "R4"


def test_same_name_only_is_not_candidate():
    """纯同名不算候选（十万级队列同名极多，全标待核会击穿 G1 的 2% 门槛）。"""
    persons = _persons([
        ["R000001", "hash-a", "张三", "1970-01-01", "13800000001", 1, "LCS-LCQ-001", 56],
        ["R000002", "hash-b", "张三", "1980-02-02", "13800000002", 1, "LCS-LCQ-002", 46],
    ])
    dim, merge, pending, _ = pipeline.master_index(persons)
    assert len(dim) == 2
    assert len(merge) == 0 and pending == []
    assert set(dim["merge_status"]) == {"独立"}


def test_unmapped_visit_raises():
    """未映射到主索引的检测记录必须报错（宁缺毋滥，不静默丢弃）。"""
    persons = _persons([
        ["R000001", "hash-a", "张三", "1970-01-01", "13800000001", 1, "LCS-LCQ-001", 56],
    ])
    dim, _, _, key2rid = pipeline.master_index(persons)
    visits = _visits([["V000001", "R999999", "B01", "N", None]])
    with pytest.raises(ValueError, match="未映射"):
        pipeline.resolve_visits(visits, key2rid)


# ---------------------------------------------------------------------------
# 有效人份五条件
# ---------------------------------------------------------------------------

def _full_visit(vid, rid, judge="N", auth=(True, True, True, True), retest=None):
    return {
        "visit_id": vid, "person_key": rid, "batch_id": "B01",
        "org_code": "LCS-LCQ-001", "org_type": "社区", "register_channel": "现场",
        "symptom_score": 30, "alarm_flag": False, "test_method": "M1",
        "dob_value": 1.5 if judge == "N" else None,
        "dpm_value": 42.0 if judge == "N" else None,
        "test_judge": judge, "box_code": f"BOX{vid}", "retest_flag": False,
        "retest_result": retest,
        "auth_informed": auth[0], "auth_personal": auth[1],
        "auth_datause": auth[2], "auth_followup": auth[3],
    }


def test_valid_person_conditions():
    """授权缺项 / 无效结果 / 同批次重复 均不计有效人份。"""
    visits = pd.DataFrame([
        _full_visit("V000001", "R1", "N"),
        _full_visit("V000002", "R2", "N", auth=(True, True, True, False)),  # 缺随访授权
        _full_visit("V000003", "R3", "X"),                                   # 试剂失效
        _full_visit("V000004", "R4", "N"),
        _full_visit("V000005", "R4", "N"),                                   # 同批次重复
    ])
    v = pipeline.valid_person_flags(pipeline.resolve_visits(
        visits, {f"R{i}": f"HPCV{i:06d}" for i in range(1, 5)}))
    by_v = v.set_index("visit_id")["valid_person"]
    assert bool(by_v["V000001"]) is True
    assert bool(by_v["V000002"]) is False   # 授权缺项
    assert bool(by_v["V000003"]) is False   # 结果无效
    assert bool(by_v["V000004"]) is True
    assert bool(by_v["V000005"]) is False   # 同批次重复（保留首条）
    # 有效人份记录必然授权齐备（G3 入集口径）
    assert bool(v.loc[v["valid_person"], "auth_complete"].all())


# ---------------------------------------------------------------------------
# 感染状态预标 S1-S5（附录 A 优先级）
# ---------------------------------------------------------------------------

def _treat(rows):
    return pd.DataFrame(rows, columns=["treat_id", "resident_id", "eradicated"])


def test_prelabel_states_all_branches():
    """S1-S5 全分支 + 治疗后复发（R-SC）转 A 类人工。"""
    visits = pd.DataFrame([
        # S2：最新有效阳性、无治疗
        {**_full_visit("V000001", "R1", "P"), "resident_id": "HPCV000001"},
        # S1：阴性、无治疗
        {**_full_visit("V000002", "R2", "N"), "resident_id": "HPCV000002"},
        # S3：阴性 + 根除治疗史
        {**_full_visit("V000003", "R3", "N"), "resident_id": "HPCV000003"},
        # S4：灰区复检未回
        {**_full_visit("V000004", "R4", "G", retest=None), "resident_id": "HPCV000004"},
        # 灰区复检阳性 → S2；灰区复检阴性 → S1
        {**_full_visit("V000005", "R5", "G", retest="P"), "resident_id": "HPCV000005"},
        {**_full_visit("V000006", "R6", "G", retest="N"), "resident_id": "HPCV000006"},
        # S5：试剂失效
        {**_full_visit("V000007", "R7", "X"), "resident_id": "HPCV000007"},
        # A类人工：根除治疗后复发（B2027 批次阳性）
        {**_full_visit("V000008", "R8", "P"), "resident_id": "HPCV000008",
         "batch_id": "B2027M01-001"},
    ])
    treat = _treat([
        ["T000001", "HPCV000003", True],
        ["T000002", "HPCV000008", True],
    ])
    states = pipeline.prelabel_states(visits, treat)
    assert states["HPCV000001"] == ("S2", "B1")
    assert states["HPCV000002"] == ("S1", "B2")
    assert states["HPCV000003"] == ("S3", "B3")
    assert states["HPCV000004"] == ("S4", "B5")
    assert states["HPCV000005"] == ("S2", "B1")
    assert states["HPCV000006"] == ("S1", "B2")
    assert states["HPCV000007"] == ("S5", "B5")
    assert states["HPCV000008"] == ("A类人工", "B4")  # R-SC 治疗史与结果矛盾


def test_prelabel_latest_visit_wins():
    """多次检测取最近一次有效结果（按 visit_id 排序取末条）。"""
    visits = pd.DataFrame([
        {**_full_visit("V000001", "R1", "P"), "resident_id": "HPCV000001"},
        {**_full_visit("V000002", "R1", "N"), "resident_id": "HPCV000001"},
    ])
    states = pipeline.prelabel_states(visits, _treat([]))
    assert states["HPCV000001"] == ("S1", "B2")  # 最近一次为阴性


# ---------------------------------------------------------------------------
# 内镜分级重判 E1-E5（R-E1~E5）
# ---------------------------------------------------------------------------

def _endo(rows):
    return pd.DataFrame(rows, columns=["endoscopy_id", "diagnosis_text",
                                       "pathology_text", "atrophy_type"])


def test_grade_endoscopy_rules():
    """R-E5 从严 → R-E4 肠化/O1-O3 → R-E3 C2-C3 → R-E2 C1 → R-E1 未见萎缩；未描述转人工。"""
    endo = _endo([
        ["E1", "可疑早癌，见占位样病变，建议立即精查", "可疑异型增生", ""],
        ["E2", "慢性胃炎", "可疑异型增生", ""],            # 病理异型增生 → E5
        ["E3", "萎缩性胃炎，萎缩累及体部伴肠化", "萎缩性胃炎伴肠化", "O2"],
        ["E4", "慢性胃炎", "萎缩性胃炎伴肠化", ""],          # 病理肠化 → E4
        ["E5", "慢性胃炎", "", "O3"],                       # O1-O3 → E4
        ["E6", "萎缩性胃炎，萎缩越过胃角", "萎缩性胃炎", "C3"],
        ["E7", "慢性胃炎", "", "C2"],                        # C2 → E3
        ["E8", "萎缩性胃炎，萎缩局限于胃窦", "窦部萎缩性胃炎", "C1"],
        ["E9", "慢性浅表性胃炎，未见萎缩", "", ""],
        ["E10", "慢性胃炎（未描述萎缩）", "", ""],           # 不得默认 E1 → 人工
    ])
    graded = pipeline.grade_endoscopy(endo)
    assert graded["endo_class"].tolist() == [
        "E5", "E5", "E4", "E4", "E4", "E3", "E3", "E2", "E1", ""]


# ---------------------------------------------------------------------------
# Kappa 与年龄段
# ---------------------------------------------------------------------------

def test_kappa_matches_known_values():
    """完全一致 → 1.0；已知对照（与 sklearn.cohen_kappa_score 同值）。"""
    assert _kappa(["A", "A", "B"], ["A", "A", "B"]) == 1.0
    # 与 sklearn 对照的已知值：po=2/3, pe=4/9 → (2/3-4/9)/(1-4/9) = 0.4
    assert abs(_kappa(["A", "A", "B"], ["A", "B", "B"]) - 0.4) < 1e-9
    assert _kappa([], []) == 1.0


def test_age_group():
    assert pipeline.age_group(18) == "15-19"
    assert pipeline.age_group(52) == "50-54"
    # 与课题演示逐字一致：min(lo+4, 75) 使 75 岁落「75-75」段（队列年龄上界 75）
    assert pipeline.age_group(75) == "75-75"
    assert pipeline.age_group(74) == "70-74"
