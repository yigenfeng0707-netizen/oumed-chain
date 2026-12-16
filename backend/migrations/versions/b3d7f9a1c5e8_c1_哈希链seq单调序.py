"""c1_哈希链seq单调序: 10 条事件链加 seq 列 + 回填 + 唯一索引

Revision ID: b3d7f9a1c5e8
Revises: f2a6b8c4d0e8
Create Date: 2026-12-16 22:30:00.000000

迭代二·C1（平台迭代演进方案）：全平台 10 条 sha256 事件链此前各自用
`created_at desc limit(1)` 取链尖——无锁无唯一约束，生产 uvicorn --workers 2
下并发事件读到同一前驱即链分叉（各 event_hash 自洽但连续性断裂）。

本迁移给 10 张链表加 seq 单调序列列（回填按 created_at,id 保序），建唯一
索引；取号与入链由 app/services/hash_chain.py 在 SAVEPOINT 内完成，撞唯一
约束自动重试。链序自此完全由 seq 决定，created_at 仅作展示。

涉及表：federation_jobs / data_transactions / distributed_federation_jobs /
hpcv_gate_runs / governance_rules / triage_items（复核链）/
governed_records / exchange_applications / governance_conflicts /
propagation_events
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b3d7f9a1c5e8'
down_revision: Union[str, Sequence[str], None] = 'f2a6b8c4d0e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CHAIN_TABLES = [
    "federation_jobs",
    "data_transactions",
    "distributed_federation_jobs",
    "hpcv_gate_runs",
    "governance_rules",
    "triage_items",
    "governed_records",
    "exchange_applications",
    "governance_conflicts",
    "propagation_events",
]


def _existing_tables() -> set:
    insp = sa.inspect(op.get_bind())
    return set(insp.get_table_names())


def _existing_columns(table: str) -> set:
    insp = sa.inspect(op.get_bind())
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    """加 seq 列 → 按 (created_at, id) 回填保序 → 建唯一索引。"""
    tables = _existing_tables()

    # 1. 加列（旧库/新库都可能还没有该列）
    for t in CHAIN_TABLES:
        if t not in tables:
            continue
        if "seq" not in _existing_columns(t):
            op.add_column(t, sa.Column("seq", sa.Integer(), nullable=True))

    # 2. 回填：按 created_at,id 全表顺序编号（链行相对次序与旧 created_at 语义一致；
    #    非链行 seq 不参与链序，链尖查询已过滤 event_hash IS NULL）
    conn = op.get_bind()
    for t in CHAIN_TABLES:
        if t not in tables:
            continue
        rows = conn.execute(
            sa.text(f"SELECT id FROM {t} "
                    f"ORDER BY COALESCE(created_at, '1970-01-01 00:00:00'), id")
        ).fetchall()
        for i, (rid,) in enumerate(rows, start=1):
            conn.execute(sa.text(f"UPDATE {t} SET seq = :s WHERE id = :i"),
                         {"s": i, "i": rid})

    # 3. 唯一索引：并发取号的安全网（撞索引 → hash_chain 自动重试重取链尖）
    for t in CHAIN_TABLES:
        if t not in tables:
            continue
        idx = f"uq_{t}_seq"
        existing_idx = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(t)}
        if idx not in existing_idx:
            op.create_index(idx, t, ["seq"], unique=True)


def downgrade() -> None:
    tables = _existing_tables()
    for t in CHAIN_TABLES:
        if t not in tables:
            continue
        idx = f"uq_{t}_seq"
        existing_idx = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(t)}
        if idx in existing_idx:
            op.drop_index(idx, table=t)
        if "seq" in _existing_columns(t):
            op.drop_column(t, "seq")
