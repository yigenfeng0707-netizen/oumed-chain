"""HPCV 金标对账测试：平台管线输出 vs 燎原课题演示数据（逐列一致）。

金标来源：课题 demo_dataset/data/processed（固定种子 42，逻辑值可复现）。
本测试是「跨项目可对账」的 CI 硬保证：任何改动词法/规则导致数字漂移即红。
门禁 16/16 与全部 headline 指标（95.95% / 93.02% / 97.55% / 0.963 / 96.17%）在此锁定。

防伪造边界（Spec §5.4 / WP6）：金标事实表本身是课题演示数据的模拟双标产物，
仅在测试层显式传 ``simulate_double=True`` 回放对账；线上 ``run_and_verify`` /
``/pipeline/run`` 固定 ``simulate_double=False``，真实路径无模拟 certified。
"""

import os
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.hpcv import dataset_qa, mappers, pipeline, sources  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "hpcv_golden"


@pytest.fixture(scope="module")
def proc():
    raw = sources.load_sources()
    # 金标=课题演示数据（模拟双标产物）：仅测试/演练层显式开启，不落平台库
    return pipeline.run_pipeline(mappers.map_all(raw), simulate_double=True)


def _golden(name):
    return pd.read_csv(FIXTURES / f"{name}.csv", encoding="utf-8-sig", keep_default_na=False)


def _assert_parity(name, mine: pd.DataFrame, cols, gender_map=False):
    ref = _golden(name)
    m = mine[cols].reset_index(drop=True).copy()
    if gender_map:
        m["gender"] = m["gender"].map({"男": "1", "女": "2"})
    for c in ("retest_result",):
        if c in m.columns:
            m[c] = m[c].fillna("")
    r = ref[cols].reset_index(drop=True)
    assert len(m) == len(r), f"{name}: 行数 {len(m)} vs 金标 {len(r)}"
    for c in cols:
        a = m[c].astype(str).str.strip().fillna("")
        b = r[c].astype(str).str.strip()
        neq = int((a != b).sum())
        assert neq == 0, f"{name}.{c}: {neq} 行与金标不同，例 {pd.DataFrame({'mine': a, 'ref': b})[a != b].head(3).to_dict('records')}"


def test_golden_dim_resident(proc):
    _assert_parity("dim_resident", proc["dim"],
                   ["resident_id", "age", "gender", "community_code", "age_group", "merge_status"],
                   gender_map=True)


def test_golden_visits(proc):
    _assert_parity("fact_screening_visit", proc["visits"],
                   ["visit_id", "resident_id", "test_judge", "retest_result",
                    "auth_complete", "valid_person"])


def test_golden_endoscopy(proc):
    _assert_parity("fact_endoscopy", proc["endoscopy"],
                   ["endoscopy_id", "resident_id", "endo_class", "cancer_flag"])


def test_golden_labels(proc):
    _assert_parity("fact_label", proc["labels"],
                   ["label_id", "resident_id", "label_type", "label_value", "pre_label",
                    "annotator_1", "annotator_2", "disagree", "arbiter",
                    "arbitrate_result", "label_version"])


def test_golden_ads(proc):
    _assert_parity("ads_hpcv_gv10", proc["ads"],
                   ["resident_id", "age_group", "gender", "community_code", "infection_state",
                    "endoscopy_class", "valid_person", "severity_grade", "push_level",
                    "treatment_history"], gender_map=True)


def test_golden_merge_log(proc):
    _assert_parity("merge_log", proc["merge_log"],
                   ["rule", "confidence", "from_key", "to_resident", "action"])


# ---------------------------------------------------------------------------
# Headline 指标锁定（与课题成果报告逐项一致）
# ---------------------------------------------------------------------------

def test_headline_numbers(proc):
    ads, v, labels = proc["ads"], proc["visits"], proc["labels"]
    assert len(proc["dim"]) == 1200
    assert proc["persons_count"] == 1224
    assert len(v) == 1653
    assert int(v["valid_person"].sum()) == 1492
    assert round(v["valid_person"].mean(), 4) == 0.9026
    assert len(proc["endoscopy"]) == 245
    assert len(labels) == 1445
    assert int((labels["annotator_2"] != "").sum()) == 345
    assert int(labels["disagree"].sum()) == 8
    assert len(proc["merge_log"]) == 24
    assert set(proc["merge_log"]["rule"]) == {"R2"}
    assert proc["pending"] == []
    assert ads["infection_state"].value_counts().to_dict() == {
        "S1": 719, "S2": 305, "S3": 157, "S5": 10, "A类人工": 5, "S4": 4}
    assert proc["endoscopy"]["endo_class"].value_counts().to_dict() == {
        "E2": 76, "E1": 50, "E3": 47, "E4": 45, "E5": 27}


def test_gates_16_of_16(proc):
    """G0-G5 十六项校验全过 + headline 指标锁定（与课题演示 16/16 一致）。"""
    data = dict(proc)
    data["sources_present"] = 5
    results, metrics = dataset_qa.run_gates(data)
    assert len(results) == 16
    failed = [r for r in results if not r["passed"]]
    assert not failed, f"门禁未通过项：{[(r['gate'], r['item'], r['value']) for r in failed]}"
    assert metrics["授权齐备率（检测记录）"] == "95.95%"
    assert metrics["灰区复检闭环率"] == "93.02%"
    assert metrics["标注一致率（分类型最小）"] == "97.55%"
    assert metrics["标注 Kappa（分类型最小）"] == "0.963"
    assert metrics["有效人份占比"] == "96.17%"
    assert metrics["主索引唯一率"] == "100.00%"


def test_gate_catches_injected_defects(proc):
    """负向：注入缺陷必须被门禁拦下（金标回放口径——缺陷必被拦截）。"""
    # 1) 授权缺项不计有效人份（G3）：抽掉授权列后有效人份必然含未授权记录 → 构造失败
    v = proc["visits"].copy()
    tampered = v.copy()
    tampered.loc[tampered.index[:5], "auth_complete"] = False
    tampered.loc[tampered.index[:5], "valid_person"] = True  # 模拟绕过：未授权却计有效
    data = dict(proc, visits=tampered, sources_present=5)
    results, _ = dataset_qa.run_gates(data)
    g3 = [r for r in results if r["gate"] == "G3 授权合规" and "授权齐备率" in r["item"]][0]
    assert not g3["passed"], "未授权记录计入有效人份时 G3 必须失败"

    # 2) 灰区闭环率被人为抬高到阈值之上不可，但低于 90% 必须失败（G4）
    v2 = proc["visits"].copy()
    grey = v2["test_judge"] == "G"
    v2.loc[grey, "retest_result"] = None  # 全部灰区未复检
    data2 = dict(proc, visits=v2, sources_present=5)
    results2, _ = dataset_qa.run_gates(data2)
    g4 = [r for r in results2 if r["gate"] == "G4 结果有效性" and "闭环率" in r["item"]][0]
    assert not g4["passed"], "灰区全部未复检时 G4 必须失败"

    # 3) 主索引重复（G1）：dim 出现重复 resident_id 必须失败
    dim2 = pd.concat([proc["dim"], proc["dim"].head(30)], ignore_index=True)
    data3 = dict(proc, dim=dim2, sources_present=5)
    results3, _ = dataset_qa.run_gates(data3)
    g1 = [r for r in results3 if r["gate"] == "G1 唯一性" and "唯一率" in r["item"]][0]
    assert not g1["passed"], "主索引出现重复时 G1 必须失败"

    # 4) 五源缺源（G0）
    data4 = dict(proc, sources_present=4)
    results4, _ = dataset_qa.run_gates(data4)
    assert not results4[0]["passed"], "缺源批次 G0 必须失败"

    # 5) 标注分歧未仲裁（G5）
    lab2 = proc["labels"].copy()
    dis = lab2["disagree"]
    lab2.loc[dis, "arbitrate_result"] = ""
    data5 = dict(proc, labels=lab2, sources_present=5)
    results5, _ = dataset_qa.run_gates(data5)
    g5 = [r for r in results5 if r["gate"] == "G5 标注一致性" and "仲裁" in r["item"]][0]
    assert not g5["passed"], "分歧未仲裁时 G5 必须失败"


def test_gate_thresholds_are_topic_recommended_values():
    """阈值为课题建议值（待医院 M1 确认）——锁定基线防漂移。"""
    t = dataset_qa.THRESHOLDS
    assert t["unique_rate"] == 0.995
    assert t["pending_rate"] == 0.02
    assert t["core_missing"] == 0.01
    assert t["grey_closure"] == 0.90
    assert t["agree_rate"] == 0.95
    assert t["kappa_infection"] == 0.85
    assert t["kappa_endoscopy"] == 0.75
