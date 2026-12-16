"""数据分级台账防漂移门禁（迭代二·C5）。

等保要求「分级全覆盖」：app/data_classification.py 的 _REGISTRY 必须与
app/models.py 的 ORM 全集逐表逐列对齐。2026-12-16 勘查时 46 表/480 列恰好
同步，但没有任何测试锁住——models 加列（如 C1 给 10 条链加 seq）会让台账
静默落后。本测试即防漂移锁：新列必须登记（或显式豁免）后才许合入。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.data_classification import _REGISTRY
from app.models import Base


def test_registry_covers_all_models():
    """台账表/列必须与 ORM 全集一致：无幽灵登记、无漏登记。"""
    model_tables = set(Base.metadata.tables.keys())
    registry_tables = set(_REGISTRY)

    ghost = registry_tables - model_tables
    missing = model_tables - registry_tables
    assert not ghost, f"台账登记了不存在的表（幽灵登记）: {sorted(ghost)}"
    assert not missing, f"models 有表未登记台账: {sorted(missing)}"

    drifted: list[str] = []
    for t in sorted(model_tables & registry_tables):
        cols = set(Base.metadata.tables[t].c.keys())
        regf = set(_REGISTRY[t])
        drifted += [f"{t}.{f}（models 独有，漏登记）" for f in cols - regf]
        drifted += [f"{t}.{f}（台账独有，幽灵列）" for f in regf - cols]
    assert not drifted, f"台账与 models 字段漂移 {len(drifted)} 处:\n" + "\n".join(drifted[:20])


def test_registry_levels_valid():
    """每条登记必须是 1-4 级（等保分级口径），防手滑写错级别。"""
    bad = []
    for t, fields in _REGISTRY.items():
        for f, meta in fields.items():
            lvl = meta.get("level")
            if lvl not in (1, 2, 3, 4):
                bad.append(f"{t}.{f}: level={lvl}")
    assert not bad, f"非法分级（须 1-4 级）: {bad[:10]}"
