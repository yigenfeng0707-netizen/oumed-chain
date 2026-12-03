"""CDM 本体层（P0-1 · 对标 NHS FDP 的 Foundry Ontology + Canonical Data Model）。

NHS FDP 的第一课：先统一数据模型，再谈应用繁荣——没有 CDM 式同一定义，
跨组织复用只是把孤岛连成更大的孤岛。本包把这一课做进平台：

- schema.py    CDM 对象与属性定义（全平台同一套定义的唯一事实源）
- relations.py 对象间关系边（图谱与传播的骨架）
- mapping.py   物理表/外部源 → CDM 映射注册表（CI 硬校验：新表未登记 → 测试红）
- graph.py     基于真实 DB 的对象图谱查询（患者跨域视图等）

设计约束：
- 零新增运行时依赖（dataclass + SQLAlchemy 查询，不引入图数据库）；
- 只读（本体层不写业务数据；变更传播在 P0-3 单独实现）；
- 新增物理表必须在 mapping.py 登记映射，tests/test_ontology.py 强制校验
  （与 data_classification.py 的分级台账双保险）。
"""

from app.services.ontology.mapping import (
    TableMapping,
    mapping_for,
    missing_table_mappings,
    object_for_table,
    registry,
)
from app.services.ontology.relations import (
    CDM_RELATIONS,
    CDMRelation,
    relations_from,
    relations_to,
)
from app.services.ontology.schema import CDM_OBJECTS, CDMAttribute, CDMObject

__all__ = [
    "CDM_OBJECTS",
    "CDMAttribute",
    "CDMObject",
    "CDM_RELATIONS",
    "CDMRelation",
    "TableMapping",
    "mapping_for",
    "missing_table_mappings",
    "object_for_table",
    "registry",
    "relations_from",
    "relations_to",
]
