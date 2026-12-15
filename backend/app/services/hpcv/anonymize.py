"""HPCV 导出匿名化（k≥10 + 最小单元格抑制）。

课题/医院标准 V1.1 口径：导出视图区域粒度最细到社区，人数少于 10 的组合
不对外输出；导出前按字段逐项脱敏（本平台 DB 层已无直接标识符，此处负责
发布前的分组抑制）。M1 裁决建议 k≥10，确认前按建议值执行并披露。
"""

from __future__ import annotations

MIN_K_DEFAULT = 10
SUPPRESSED = "*"


def k_anonymize(rows: list[dict], group_field: str = "community_code",
                min_k: int = MIN_K_DEFAULT) -> dict:
    """k≥10 匿名 + 最小单元格抑制。

    按 group_field 分组计数，计数 < min_k 的组整组抑制（组键置 "*"，
    行标记 suppressed=True）；计数 ≥ min_k 的组原样输出。
    返回 {rows, suppressed_groups, group_counts, min_k}。
    """
    counts: dict[str, int] = {}
    for r in rows:
        key = str(r.get(group_field, ""))
        counts[key] = counts.get(key, 0) + 1
    small = {k for k, n in counts.items() if n < min_k}

    out = []
    for r in rows:
        row = dict(r)
        key = str(r.get(group_field, ""))
        if key in small:
            row[group_field] = SUPPRESSED
            row["suppressed"] = True
        else:
            row["suppressed"] = False
        out.append(row)
    return {
        "rows": out,
        "suppressed_groups": sorted(small),
        "group_counts": dict(sorted(counts.items())),
        "min_k": min_k,
        "caliber": f"k≥{min_k} 匿名 + 最小单元格抑制（社区代码分组；阈值已经 M1 冻结会 2026-12-11 确认）",
    }
