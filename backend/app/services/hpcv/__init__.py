"""HPCV-GV1.0 专病数据集垂直链路（温州幽门螺杆菌队列 · 一主五源、三层六门、双标一裁）。

模块职责：
- sources.py   五源 schema 元数据 + ODS CSV 加载（贴源层不可变留存）
- mappers.py   五源方言 → 归一口径（写法归一 阳性/+/(+)→P、方法 C13/13C/UBT-C13→M1）
- pipeline.py  DWD 加工：主索引 R1-R4 → 有效人份五条件 → S1-S5/E1-E5 预标 →
               双标一裁 → ADS 一人一档
- store.py     加工结果落库（ORM）/ 从库读回
- dataset_qa.py G0-G5 六道门禁 + 月度六项指标 + 门禁证书（存证链）

数据来源：data/hpcv/raw/*.csv（scripts/generate_hpcv_sources.py 按课题演示同种子
生成，逻辑值跨项目可对账；模拟数据，不含真实居民信息）。
"""

from app.services.hpcv import dataset_qa, mappers, pipeline, sources, store

__all__ = ["dataset_qa", "mappers", "pipeline", "sources", "store"]
