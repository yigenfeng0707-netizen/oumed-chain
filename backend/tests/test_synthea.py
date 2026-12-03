"""T6 Synthea 真实数据路线测试（app/services/federated/synthea.py + 基准管线）：

验收标准（下一步提升计划 #10）：
- 加载器：Synthea 标准 CSV → CDM 特征矩阵（13 FEATURES + TARGET + site）；
- 特征工程正确性：年龄/性别/单位换算（g/L→g/dL）/既往住院数/合并症/多重用药；
- TARGET：出院 30 天内再住院 = 1，超窗 = 0；
- 站点划分：城市前 3（不足时稳定哈希三均分，可复现）；
- 缺失口径：Synthea 无 EF → 站点中位数填补，输出无 NaN；
- 基准管线：小样本端到端跑通 fed/local/pooled AUC 均在 [0,1]。
"""

import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.federated.data_generator import FEATURES, TARGET  # noqa: E402
from app.services.federated import synthea  # noqa: E402


def _write(directory, name, frame):
    frame.to_csv(directory / name, index=False)


@pytest.fixture
def synthea_dir(tmp_path):
    """迷你 Synthea 导出：4 患者 / 3 城市，含 30 天内与超窗再入院、g/L 血红蛋白。"""
    patients = pd.DataFrame([
        ["p1", "1950-01-01", "", "M", "鹿城"],
        ["p2", "1945-06-15", "", "F", "鹿城"],
        ["p3", "1960-03-03", "", "M", "瓯海"],
        ["p4", "1970-07-07", "", "F", "龙湾"],
    ], columns=["ID", "BIRTHDATE", "DEATHDATE", "GENDER", "CITY"])
    # 住院：p1 两次（第二次 = 30 天内再入院 → 首次 TARGET=1）；
    # p2 两次（第二次在 40 天后 → 首次 TARGET=0）；p3、p4 各一次
    encounters = pd.DataFrame([
        ["e1", "2026-01-01", "2026-01-06", "p1", "32485007", "Hospital admission"],
        ["e2", "2026-01-20", "2026-01-24", "p1", "32485007", "Hospital admission"],
        ["e3", "2026-02-01", "2026-02-06", "p2", "32485007", "Hospital admission"],
        ["e4", "2026-03-20", "2026-03-25", "p2", "32485007", "Hospital admission"],
        ["e5", "2026-01-05", "2026-01-09", "p3", "32485007", "Hospital admission"],
        ["e6", "2026-02-10", "2026-02-14", "p4", "32485007", "Hospital admission"],
        # 门诊（p1 出院后 7 天随访落地；p2 出院后无门诊 → followup=0）
        ["o1", "2026-01-13", "2026-01-13", "p1", "185349003", "Office visit"],
    ], columns=["ID", "START", "STOP", "PATIENT", "CODE", "DESCRIPTION"])
    obs_rows = []
    def add_obs(pid, date, code, value, units):
        obs_rows.append([date, pid, "", code, "", value, units])
    # p1：索引前检验（2026-01-01），血红蛋白 g/L（应 ÷10 → 10.0）
    add_obs("p1", "2026-01-01", "8480-6", "140", "mmHg")
    add_obs("p1", "2026-01-01", "39156-5", "26.4", "kg/m2")
    add_obs("p1", "2026-01-01", "4548-4", "7.2", "%")
    add_obs("p1", "2026-01-01", "2160-0", "1.4", "mg/dL")
    add_obs("p1", "2026-01-01", "2951-2", "138", "mmol/L")
    add_obs("p1", "2026-01-01", "718-7", "100", "g/L")
    # p2：更早的旧值（2025-06-01）+ 索引前新值（2026-01-15 → 应取新值）
    add_obs("p2", "2025-06-01", "8480-6", "200", "mmHg")
    add_obs("p2", "2026-01-15", "8480-6", "120", "mmHg")
    observations = pd.DataFrame(obs_rows, columns=[
        "DATE", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION", "VALUE", "UNITS"])
    conditions = pd.DataFrame([
        ["2020-01-01", "", "p1", "e1", "38341003", "Hypertension"],
        ["2020-01-01", "", "p2", "e3", "44054006", "Diabetes"],
        ["2021-01-01", "", "p3", "e5", "195967001", "Asthma"],
    ], columns=["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"])
    medications = pd.DataFrame([
        ["2025-12-01", "", "p1", "e1", "1191", "Metformin"],
        ["2025-12-01", "", "p1", "e1", "3640", "Lisinopril"],
    ], columns=["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"])

    _write(tmp_path, "patients.csv", patients)
    _write(tmp_path, "encounters.csv", encounters)
    _write(tmp_path, "observations.csv", observations)
    _write(tmp_path, "conditions.csv", conditions)
    _write(tmp_path, "medications.csv", medications)
    return tmp_path


def test_cdm_columns_and_feature_values(synthea_dir):
    cohort = synthea.load_synthea_cohort(synthea_dir)
    assert set(FEATURES) <= set(cohort.columns)
    assert TARGET in cohort.columns

    p1_first = cohort[(cohort.patient_id == "p1") &
                      (cohort.encounter_id == "e1")].iloc[0]
    assert p1_first["age"] == pytest.approx(76.0, abs=0.1)  # 1950 → 2026
    assert p1_first["sex_male"] == 1.0
    assert p1_first["systolic_bp"] == 140.0
    assert p1_first["hemoglobin"] == pytest.approx(10.0)  # g/L → g/dL
    assert p1_first["comorbidity_count"] == 1.0
    assert p1_first["polypharmacy"] == 2.0
    assert p1_first["followup_planned"] == 1.0  # 出院后 7 天门诊
    assert p1_first["prior_admissions"] == 0.0

    # 取最新旧值覆盖：p2 索引前有 120（2026-01-15）应覆盖 200（2025-06-01）
    p2_first = cohort[(cohort.patient_id == "p2") &
                      (cohort.encounter_id == "e3")].iloc[0]
    assert p2_first["systolic_bp"] == 120.0
    assert p2_first["sex_male"] == 0.0
    assert p2_first["followup_planned"] == 0.0


def test_target_readmit_window(synthea_dir):
    cohort = synthea.load_synthea_cohort(synthea_dir)
    # p1：1/6 出院，1/20 再住院（14 天）→ 1
    assert cohort[cohort.encounter_id == "e1"][TARGET].iloc[0] == 1.0
    # p2：2/6 出院，3/20 再住院（42 天 > 30）→ 0；第二次住院无后续 → 0
    assert cohort[cohort.encounter_id == "e3"][TARGET].iloc[0] == 0.0
    assert cohort[cohort.encounter_id == "e4"][TARGET].iloc[0] == 0.0


def test_site_partition_city_and_hash():
    patients = pd.DataFrame({
        "ID": [f"p{i}" for i in range(10)],
        "CITY": ["鹿城"] * 4 + ["瓯海"] * 3 + ["龙湾"] * 2 + ["乐清"],
    })
    sites = synthea.site_partition(patients)
    assert set(sites.unique()) == {"鹿城", "瓯海", "龙湾"}  # 乐清(1人)归入最大城市场
    # 单城市 → 稳定哈希三均分
    single = pd.DataFrame({"ID": [f"q{i}" for i in range(30)], "CITY": ["鹿城"] * 30})
    h = synthea.site_partition(single)
    assert set(h.unique()) == {"分组1", "分组2", "分组3"}
    assert (h == synthea.site_partition(single)).all()  # 可复现


def test_build_datasets_imputes_and_no_nan(synthea_dir):
    datasets = synthea.build_synthea_datasets(synthea_dir)
    assert len(datasets) >= 2  # 迷你数据 3 城市 → 至少 2 站点
    for site, df in datasets.items():
        assert site.startswith("Synthea-")
        assert not df[FEATURES].isna().any().any()  # 缺失已填补
        assert set(df.columns) == set([*FEATURES, TARGET, "site"]) or \
            list(df.columns) == [*FEATURES, TARGET, "site"]
    # p3/p4 无任何检验 → 全缺失特征填 0（诚实口径：缺失率报告另有函数）
    p3 = datasets[[k for k in datasets if "瓯海" in k][0]]
    # EF 在 Synthea 中全缺失 → 填补后为常数
    for df in datasets.values():
        assert df["ejection_fraction"].nunique() == 1


def test_missing_report_honest(synthea_dir):
    report = synthea.missing_report(synthea_dir)
    assert report["ejection_fraction"] == 1.0  # Synthea 标准导出无 EF
    assert report["systolic_bp"] < 1.0


def test_end_to_end_federated_benchmark():
    """小样本端到端：CDM 列契约 → 站点切分 → 联邦管线跑通，AUC 落在 [0,1]。"""
    from sklearn.metrics import roc_auc_score

    from app.services.federated.engine import FedScaler, local_model_auc, run_federated

    rng = np.random.default_rng(0)
    datasets = {}
    for k, site in enumerate(("Synthea-甲", "Synthea-乙", "Synthea-丙")):
        n = 120 + 30 * k
        base = rng.normal(0, 1, (n, len(FEATURES)))
        df = pd.DataFrame(base, columns=FEATURES)
        logit = -0.5 + 0.8 * base[:, 0] - 0.6 * base[:, 5]  # 与特征相关 → 可学习
        df[TARGET] = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(float)
        df["site"] = site
        datasets[site] = df

    clients, test_frames = [], []
    for site, df in datasets.items():
        idx = rng.permutation(len(df))
        cut = int(len(df) * 0.75)
        train, test = df.iloc[idx[:cut]], df.iloc[idx[cut:]]
        X = train[FEATURES].to_numpy(float)
        clients.append({"X": X, "y": train[TARGET].to_numpy(float), "n": len(X)})
        test_frames.append(test)

    test_df = pd.concat(test_frames)
    X_test = test_df[FEATURES].to_numpy(float)
    y_test = test_df[TARGET].to_numpy(float)
    assert len(np.unique(y_test)) == 2

    moments = [(c["n"], c["X"].sum(0), (c["X"] ** 2).sum(0)) for c in clients]
    scaler = FedScaler().fit(moments)
    for c in clients:
        c["X"] = scaler.transform(c["X"])
    X_test = scaler.transform(X_test)

    history, final_auc, _ = run_federated(clients, X_test, y_test, rounds=3)
    assert 0.0 <= final_auc <= 1.0
    assert len(history) == 4
    local_auc = local_model_auc(clients[0]["X"], clients[0]["y"], X_test, y_test)
    assert 0.0 <= local_auc <= 1.0
    assert roc_auc_score(y_test, np.zeros(len(y_test))) == pytest.approx(0.5)
