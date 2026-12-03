"""Synthea 真实数据路线基准评估（P4 验收：同一联邦口径跑真实数据替身）。

运行：cd backend && python scripts/evaluate_synthea.py --data-dir <Synthea output/csv 目录>
流程：Synthea CSV → CDM 特征工程（synthea.py）→ 三站点 75/25 切分 →
      FedAvg 联邦 vs 各院本地 vs 集中上界 → 结果写 backend/synthea_eval_result.json。
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("CHAIN_ANCHOR_INTERVAL_HOURS", "0")

_RESULT_PATH = Path(__file__).resolve().parents[1] / "synthea_eval_result.json"


def run_benchmark(data_dir: str, rounds: int = 12) -> dict:
    import numpy as np
    import pandas as pd

    from app.services.federated.data_generator import FEATURES, TARGET
    from app.services.federated.engine import FedScaler, local_model_auc, run_federated
    from app.services.federated import synthea

    datasets = synthea.build_synthea_datasets(data_dir)
    missing = synthea.missing_report(data_dir)

    rng = np.random.default_rng(42)
    clients, test_frames, split_info = [], [], {}
    for site, df in datasets.items():
        idx = rng.permutation(len(df))
        cut = int(len(df) * 0.75)
        train, test = df.iloc[idx[:cut]], df.iloc[idx[cut:]]
        X = train[FEATURES].to_numpy(float)
        clients.append({"X": X, "y": train[TARGET].to_numpy(float), "n": len(X),
                        "site": site})
        test_frames.append(test)
        split_info[site] = {"total": int(len(df)), "train": int(len(train)),
                            "test": int(len(test)),
                            "prevalence": round(float(df[TARGET].mean()), 4)}

    test_df = pd.concat(test_frames)
    X_test = test_df[FEATURES].to_numpy(float)
    y_test = test_df[TARGET].to_numpy(float)

    moments = [(c["n"], c["X"].sum(0), (c["X"] ** 2).sum(0)) for c in clients]
    scaler = FedScaler().fit(moments)
    for c in clients:
        c["X"] = scaler.transform(c["X"])
    X_test_s = scaler.transform(X_test)

    report = {
        "data_source": str(data_dir),
        "task": "心衰 30 天再入院风险预测（Synthea 真实数据替身）",
        "n_features": len(FEATURES),
        "sites": split_info,
        "test_n": int(len(y_test)),
        "missing_rate": missing,
        "local_auc": {},
        "dp": {},
    }
    for c in clients:
        report["local_auc"][c["site"]] = round(
            local_model_auc(c["X"], c["y"], X_test_s, y_test), 4)

    history, final_auc, fed_model = run_federated(
        clients, X_test_s, y_test, rounds=rounds, local_epochs=3, seed=7)
    report["fed_auc"] = round(final_auc, 4)
    report["fed_curve"] = [round(a, 4) for a in history]

    for sigma, label in ((0.01, "轻噪声"), (0.03, "中噪声"), (0.08, "强噪声")):
        _, auc_dp, _ = run_federated(clients, X_test_s, y_test, rounds=8,
                                     local_epochs=6, sigma=sigma, seed=7)
        report["dp"][str(sigma)] = {"auc": round(auc_dp, 4), "label": label}

    X_pooled = np.vstack([c["X"] for c in clients])
    y_pooled = np.concatenate([c["y"] for c in clients])
    report["pooled_oracle_auc"] = round(
        local_model_auc(X_pooled, y_pooled, X_test_s, y_test, epochs=800), 4)
    return report


async def main():
    parser = argparse.ArgumentParser(description="Synthea 真实数据路线基准评估")
    parser.add_argument("--data-dir", required=True,
                        help="Synthea 导出目录（含 patients/encounters/observations/conditions/medications.csv）")
    parser.add_argument("--rounds", type=int, default=12)
    args = parser.parse_args()

    report = run_benchmark(args.data_dir, rounds=args.rounds)
    _RESULT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                            encoding="utf-8")

    print("=" * 72)
    print(f"Synthea 真实数据路线基准（{report['test_n']} 例测试）")
    print("=" * 72)
    for site, info in report["sites"].items():
        print(f"  {site:24s} n={info['total']:5d}  阳性率={info['prevalence']:.1%}")
    print("-" * 72)
    for site, auc in report["local_auc"].items():
        print(f"  本地 AUC [{site}] {auc:.4f}")
    print(f"  联邦 AUC {report['fed_auc']}（12 轮 FedAvg）")
    print(f"  集中上界 {report['pooled_oracle_auc']}")
    for sigma, dp in report["dp"].items():
        print(f"  DP σ={sigma} ({dp['label']}): AUC {dp['auc']:.4f}")
    high_missing = [k for k, v in report["missing_rate"].items() if v >= 0.99]
    if high_missing:
        print(f"  缺失 ≥99% 的特征（站点中位数/0 填补，如实报告）: {', '.join(high_missing)}")
    print(f"\n结果已写入：{_RESULT_PATH}")


if __name__ == "__main__":
    asyncio.run(main())
