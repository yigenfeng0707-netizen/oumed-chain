"""HPCV 标签可用性状态机（Spec §5.4 最终决议 S5：严格状态机）。

四态枚举与迁移表：
- ``prelabel``    规则预标（真实路径默认初态，训练不可用）
- ``annotated``   已人工标注（被 reject 退回后待重标，训练不可用）
- ``arbitrating`` 人工复核/仲裁中（进入 triage 复核队列，训练不可用）
- ``certified``   认证终态（双标一致或仲裁 approve，训练唯一可用态）

迁移只允许：
    prelabel  → arbitrating
    annotated → arbitrating
    arbitrating → certified（approve）/ annotated（reject）
    certified → （无，终态）

本模块不依赖数据库/ORM，供 pipeline（初始状态生成）与路由（仲裁状态迁移）共用，
避免循环导入。
"""

from __future__ import annotations

LABEL_STATUSES = frozenset({"prelabel", "annotated", "arbitrating", "certified"})

# 状态迁移表（严格口径：arbitrating 只能到 certified / annotated，其余单向进入仲裁）
LABEL_TRANSITIONS: dict[str, set[str]] = {
    "prelabel": {"arbitrating"},
    "annotated": {"arbitrating"},
    "arbitrating": {"certified", "annotated"},
    "certified": set(),
}


class InvalidLabelTransition(ValueError):
    """非法标签状态或非法状态迁移（路由层转 409，服务层测试直接断言）。"""


def validate_transition(current: str, nxt: str) -> None:
    """校验标签状态迁移是否合法；非法抛 ``InvalidLabelTransition``。

    同时校验源/目标状态必须属于四态枚举，防止脏状态绕过迁移表。
    """
    if current not in LABEL_STATUSES:
        raise InvalidLabelTransition(f"非法标签状态：{current!r}")
    if nxt not in LABEL_STATUSES:
        raise InvalidLabelTransition(f"非法目标状态：{nxt!r}")
    if nxt not in LABEL_TRANSITIONS[current]:
        raise InvalidLabelTransition(f"非法标签状态迁移：{current} → {nxt}")


def is_manual_queue_label(*, label_class: str, disagree: bool, label_type: str,
                          label_value: str) -> bool:
    """判断标签是否应进入人工复核队列（承担双标一裁的分流口径）。

    进入人工队列的三种情形（Spec §5.4 / T6.0e）：
    - A 类（高风险/病理阳性/E5/冲突等）；
    - 双标分歧（disagree=True）；
    - 感染状态 S4 灰区（待复检决策）。
    """
    return (
        label_class == "A"
        or bool(disagree)
        or (label_type == "感染状态" and label_value == "S4")
    )
