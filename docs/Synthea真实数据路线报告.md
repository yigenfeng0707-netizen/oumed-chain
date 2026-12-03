# Synthea 真实数据路线复验报告（P4 · 2026-12-04）

> 结论：**联邦 AUC 0.7817，超过全部三家本地模型（0.6076–0.7792），逼近集中训练上界 0.7998**——
> 联邦管线的增益在「真实数据替身」上复现。与三家合成医院（0.6914）、UCI 心衰复验（0.9091）
> 构成三重验证：随机合成 / 指南驱动合成 / 公开真实数据，同一套引擎同一套口径。

## 一、数据与定位

| 项 | 内容 |
|----|------|
| 数据源 | Synthea（ONC 支持的开源合成患者生成器）标准 CSV 导出 |
| 生成参数 | `java -jar synthea.jar -p 600 -s 2026`（固定种子可复现） |
| 人群规模 | 696 患者；住院 cohort = **629 次 inpatient encounter**（encounter 级建模） |
| 定位 | 「真实数据替身」：患者流/检验/用药由真实临床指南驱动，比随机合成更贴近真实 EHR 统计结构；**非真实院方数据**（诚实口径） |

## 二、特征工程契约（`app/services/federated/synthea.py`）

- 观测 → CDM：LOINC 驱动（8480-6 收缩压 / 39156-5 BMI / 4548-4 HbA1c / 2160-0 肌酐 / 2951-2 血钠 / 718-7 血红蛋白），g/L 自动 ÷10；
- 住院判定：`ENCOUNTERCLASS == inpatient`（真实导出口径）；
- TARGET：出院后 30 天内再住院 = 1；
- 派生特征：既往住院次数 / 活动期合并症数 / 在用药品种数 / 出院 14 天内随访落地；
- 站点划分：城市前 3（Boston / Springfield / Worcester）各自成站，其余城市按患者 ID 稳定哈希均分三站（均衡可复现）；
- 缺失口径：EF 在 Synthea 标准导出中 100% 缺失 → 站点中位数/0 填补，**如实报告**。

## 三、基准结果（12 轮 FedAvg，seed=7，75/25 站点内切分）

| 站点 | n | 阳性率 | 本地 AUC |
|------|-----|--------|----------|
| Synthea-Boston | 159 | 10.1% | 0.7701 |
| Synthea-Springfield | 228 | 14.9% | 0.6076 |
| Synthea-Worcester | 242 | 24.0% | 0.7792 |
| **联邦（FedAvg）** | — | — | **0.7817** |
| 集中上界（pooled oracle） | — | — | 0.7998 |

差分隐私梯度（8 轮、6 本地轮）：σ=0.01 → 0.8165；σ=0.03 → 0.7201；σ=0.08 → 0.5592。
σ=0.01 略高于无 DP 基线，属噪声正则化效应，样本量小，谨慎解读。

## 四、复现步骤

```bash
# 1. 下载 Synthea（GitHub 直连慢可用镜像加速）
curl -L -o synthea.jar https://github.com/synthetichealth/synthea/releases/download/master-branch-latest/synthea-with-dependencies.jar
# 2. 生成（固定种子）
printf 'exporter.fhir.export = false\nexporter.ccda.export = false\nexporter.text.export = false\nexporter.csv.export = true\n' > synthea.properties
java -jar synthea.jar -p 600 -s 2026 -c synthea.properties
# 3. 评估
cd backend && python scripts/evaluate_synthea.py --data-dir <路径>/output/csv
```

结果写入 `backend/synthea_eval_result.json`，证据透明页 `/api/evidence` 的
`synthea_validation` 项自动读取（缺失时显示复现指引，不虚报）。

## 五、局限（诚实口径）

1. Synthea 为指南驱动的合成生成器——**不是真实院方数据**；其价值在验证管线的
   端到端可用性与联邦增益的方向性，不用于宣称临床性能；
2. EF（射血分数）在标准导出中缺失，建模信息量受限；
3. 629 例住院为小样本，AUC 区间较宽；
4. 站点划分是地理代理（城市），非真实医联体机构。
