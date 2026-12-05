"""软著源代码文档生成器（前30页+后30页，每页50行，页眉含软件全称+V1.0）。

沿用既有三件软著的格式（docs/软著申请/3-*.txt）：
  首行 = 软件全称 V1.0；每页 = "第N页" + 页眉行 + 50 行源码；
  总页数 > 60 时取前 30 + 后 30（版权中心规则：不足 60 页须全量提交）。

运行：backend/.venv/Scripts/python scripts/gen_ruanzhu_source.py [件号 ...]
  不带参数生成全部；只重出某几件时给件号（如 `4 7`）。件五 / 件六的文档是 2026-12-04
  交付节点的 V1.0 快照，其源码此后又接入规则表（rule_evolution），不带参数重跑会改动
  这两份待递交材料——确要按现行代码重出时再跑。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
OUT_DIR = ROOT / "docs" / "软著申请"

LINES_PER_PAGE = 50
MAX_PAGES = 60

# 件四：数链医疗数据本体引擎 V1.0（C1；2026-12-05 并入判别路由 router.py 后重出）
C1_FILES = [
    "app/routers/ontology.py",
    "app/services/ontology/__init__.py",
    "app/services/ontology/schema.py",
    "app/services/ontology/relations.py",
    "app/services/ontology/mapping.py",
    "app/services/ontology/graph.py",
    "app/services/ontology/propagation.py",
    "app/services/ontology/router.py",
    "app/services/ontology/ask.py",
]

# 件五：数链数据产品交易质保门系统 V1.0（C2）
C2_FILES = [
    "app/routers/exchange.py",
    "app/services/exchange_qa.py",
]

C2_MODELS_SLICE = ("class ExchangeApplication", "class GovernanceConflict")

# 件六：数链医疗数据治理冲突裁定系统 V1.0（C4）
C4_FILES = [
    "app/routers/conflicts.py",
    "app/services/conflict.py",
]

# 模型切片止于 TriageItem：其后是置信度分流台账 / 可演化规则表（Agent 分层决策 M3），
# 属件七；边界类改名时须同步，否则会静默混入其他件的模型
_TRIAGE_ITEM = "class TriageItem"
C4_MODELS_SLICE = ("class GovernanceConflict", _TRIAGE_ITEM)

# 件七：数链医疗智能体决策治理系统 V1.0（C7）——置信度分流 + 治理规则演化
C7_FILES = [
    "app/routers/triage.py",
    "app/services/triage.py",
    "app/routers/rules.py",
    "app/services/rule_evolution.py",
]

# 模型切片取 TriageItem 至文件尾；之后若在 models.py 末尾续加他件的表，须补上界
C7_MODELS_SLICE = (_TRIAGE_ITEM, None)


# 件号 → (软件全称, 文件清单, 输出文件名, 模型切片)
DOCUMENTS = {
    "4": ("数链医疗数据本体引擎 V1.0", C1_FILES,
          "4-数链医疗数据本体引擎V1.0-源代码.txt", None),
    "5": ("数链数据产品交易质保门系统 V1.0", C2_FILES + ["app/models.py"],
          "5-数链数据产品交易质保门系统V1.0-源代码.txt", C2_MODELS_SLICE),
    "6": ("数链医疗数据治理冲突裁定系统 V1.0", C4_FILES + ["app/models.py"],
          "6-数链医疗数据治理冲突裁定系统V1.0-源代码.txt", C4_MODELS_SLICE),
    "7": ("数链医疗智能体决策治理系统 V1.0", C7_FILES + ["app/models.py"],
          "7-数链医疗智能体决策治理系统V1.0-源代码.txt", C7_MODELS_SLICE),
}


def read_source(rel: str) -> str:
    return (BACKEND / rel).read_text(encoding="utf-8").rstrip()


def models_slice(bounds: tuple[str, str | None]) -> str:
    text = (BACKEND / "app" / "models.py").read_text(encoding="utf-8")
    start = text.index(bounds[0])
    end = text.index(bounds[1]) if bounds[1] else len(text)
    return text[start:end].rstrip()


def build_doc(software_title: str, files: list[str], out_name: str,
              models_bounds: tuple[str, str | None] | None = None) -> None:
    chunks = [read_source(f) for f in files if f != "app/models.py"]
    if "app/models.py" in files:
        chunks.append(models_slice(models_bounds or C2_MODELS_SLICE))
    code_lines: list[str] = []
    for c in chunks:
        code_lines.extend(c.splitlines())
        code_lines.append("")  # 文件间空行分隔

    total_pages = (len(code_lines) + LINES_PER_PAGE - 1) // LINES_PER_PAGE
    if total_pages > MAX_PAGES:
        pages = list(range(1, 31)) + list(range(total_pages - 29, total_pages + 1))
    else:
        pages = list(range(1, total_pages + 1))

    out = [software_title, ""]
    for p in pages:
        out.append(f"第{p}页")
        out.append(software_title)
        start = (p - 1) * LINES_PER_PAGE
        out.extend(code_lines[start : start + LINES_PER_PAGE])
        out.append("")

    path = OUT_DIR / out_name
    path.write_text("\n".join(out), encoding="utf-8")
    print(f"{out_name}: {len(code_lines)} 行源码 → {len(pages)} 页 → {path}")


if __name__ == "__main__":
    wanted = sys.argv[1:] or list(DOCUMENTS)
    unknown = [w for w in wanted if w not in DOCUMENTS]
    if unknown:
        sys.exit(f"未知件号：{' '.join(unknown)}（可选：{' '.join(DOCUMENTS)}）")
    for no in wanted:
        title, files, out_name, bounds = DOCUMENTS[no]
        build_doc(title, files, out_name, models_bounds=bounds)
