"""S3 迁移收口 + 迭代二·C2：ORM metadata 与 alembic upgrade head 的 schema 一致性门禁。

背景（存储演进方案 S3）：2026-12-13 曾因 models 与迁移两轨不一致导致线上种子
回滚，本测试在全新库上对比「alembic 产物」与「ORM create_all 产物」逐列结构。

⚠️ C2 修正（2026-12-16）：S3 单轨后 init_db 内部走 alembic，旧版的
「create_all 路径」实际也是 alembic——门禁退化为 alembic-vs-alembic 同义
反复，models.py 加列不写 migration 也绿灯。现改为直接跑
`Base.metadata.create_all`（真 ORM 产物），漂移必红；同时 VARCHAR 长度
不再归一化（String(255) vs String(36) 是真漂移）。

方言覆盖：当前 CI 无 PG 服务，先跑 SQLite；PG 侧在切 PG 时以同一
函数对 docker PG16 跑一遍（函数不依赖方言，仅连接串不同）。

运行：cd backend && python -m pytest tests/test_schema_consistency.py -q
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import inspect

BACKEND_DIR = Path(__file__).resolve().parents[1]

# 等价类（仅跨方言名差异，不含长度）：DATETIME/TIMESTAMP、INTEGER 族、浮点族。
# VARCHAR/CHAR 的长度必须原样保留——长度漂移（如 String(255) vs String(36)）是
# 真问题，不归一化。
_TYPE_EQUIV = {
    "DATETIME": "DATETIME",
    "TIMESTAMP": "DATETIME",
    "BOOLEAN": "BOOLEAN",
    "INTEGER": "INTEGER",
    "BIGINT": "INTEGER",
    "SMALLINT": "INTEGER",
    "FLOAT": "FLOAT",
    "REAL": "FLOAT",
    "NUMERIC": "NUMERIC",
    "DECIMAL": "NUMERIC",
    "TEXT": "TEXT",
    "BLOB": "BLOB",
}


def _norm_type(t: str) -> str:
    t = t.strip().upper()
    base = t.split("(")[0].strip()
    if base in ("VARCHAR", "CHAR", "NCHAR", "NVARCHAR"):
        # 保留长度：VARCHAR(36) ≠ VARCHAR(255)
        return t if "(" in t else base
    return _TYPE_EQUIV.get(base, base)


def _schema_map(url: str) -> dict:
    from sqlalchemy import create_engine

    eng = create_engine(url)
    insp = inspect(eng)
    result: dict[str, dict] = {}
    for tbl in insp.get_table_names():
        cols = {}
        for c in insp.get_columns(tbl):
            cols[c["name"]] = {
                "type": _norm_type(str(c["type"])),
                "nullable": bool(c.get("nullable", True)),
                "pk": bool(c.get("primary_key", False)),
            }
        fks = set()
        for fk in insp.get_foreign_keys(tbl):
            for src, dst in zip(fk.get("constrained_columns", []), fk.get("referred_columns", [])):
                fks.add(f"{src}->{fk.get('referred_table')}.{dst}")
        result[tbl] = {"columns": cols, "fks": fks}
    eng.dispose()
    return result


def _diff(a: dict, b: dict) -> list[str]:
    problems: list[str] = []
    # alembic_version 是 Alembic 自身记账表，不是 create_all 的产物，排除
    a.pop("alembic_version", None)
    b.pop("alembic_version", None)
    for tbl in sorted(set(a) | set(b)):
        if tbl not in a:
            problems.append(f"[{tbl}] 仅存在于 alembic 路径（models 缺表或漏建）")
            continue
        if tbl not in b:
            problems.append(f"[{tbl}] 仅存在于 create_all 路径（迁移漏建）")
            continue
        ca, cb = a[tbl]["columns"], b[tbl]["columns"]
        for col in sorted(set(ca) | set(cb)):
            if col not in ca:
                problems.append(f"[{tbl}.{col}] 仅 alembic 有（models 缺列）")
            elif col not in cb:
                problems.append(f"[{tbl}.{col}] 仅 create_all 有（迁移缺列）")
            else:
                if ca[col]["type"] != cb[col]["type"]:
                    problems.append(f"[{tbl}.{col}] 类型漂移: alembic={ca[col]['type']} create_all={cb[col]['type']}")
                if ca[col]["nullable"] != cb[col]["nullable"]:
                    problems.append(f"[{tbl}.{col}] nullable 漂移: alembic={ca[col]['nullable']} create_all={cb[col]['nullable']}")
                if ca[col]["pk"] != cb[col]["pk"]:
                    problems.append(f"[{tbl}.{col}] 主键漂移")
        if a[tbl]["fks"] != b[tbl]["fks"]:
            only_a = a[tbl]["fks"] - b[tbl]["fks"]
            only_b = b[tbl]["fks"] - a[tbl]["fks"]
            if only_a:
                problems.append(f"[{tbl}] FK 仅 alembic 有: {sorted(only_a)}")
            if only_b:
                problems.append(f"[{tbl}] FK 仅 create_all 有: {sorted(only_b)}")
    return problems


def test_alembic_head_matches_orm_metadata(tmp_path):
    """alembic 产物 vs ORM create_all 产物必须逐列一致（真门禁，防 models 漂移）。"""
    db_a = tmp_path / "alembic_path.db"
    db_b = tmp_path / "createall_path.db"
    # alembic env.py 用异步引擎，连接串须带 aiosqlite 驱动；检查用同步驱动即可
    url_a = f"sqlite+aiosqlite:///{db_a}"
    url_b = f"sqlite+aiosqlite:///{db_b}"

    env = dict(os.environ)
    env["DATABASE_URL"] = url_a
    # alembic.ini 在 backend/，prepend_sys_path=. 使 migrations/env.py 可 import app
    r = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=300,
    )
    assert r.returncode == 0, f"alembic upgrade head 失败:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}"

    # 真·ORM 路径：Base.metadata.create_all（不是 init_db——单轨后它内部走 alembic）
    env["DATABASE_URL"] = url_b
    r = subprocess.run(
        [sys.executable, "-c",
         "from app.models import Base;"
         "from sqlalchemy import create_engine;"
         "e = create_engine(__import__('os').environ['DATABASE_URL'].replace('+aiosqlite', ''));"
         "Base.metadata.create_all(e);"
         "e.dispose()"],
        cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=300,
    )
    assert r.returncode == 0, f"create_all 路径失败:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}"

    problems = _diff(_schema_map(url_a.replace("+aiosqlite", "")), _schema_map(url_b.replace("+aiosqlite", "")))
    assert not problems, f"两条 schema 路径漂移 {len(problems)} 处（S3 迁移收口 + C2 门禁）:\n" + "\n".join(problems[:40])
