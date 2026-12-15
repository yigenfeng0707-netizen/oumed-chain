"""s3_迁移收口: users 医生执业信息三列收编（department/title/license_no）

Revision ID: c5d8e2f7a9b1
Revises: e9f6hpcv0g4b
Create Date: 2026-12-15 18:30:00.000000

背景（存储演进方案 S3）：这三列此前只存在于 app/database.py 的
MIGRATION_DDLS 手写 ALTER 清单，Alembic 链从未覆盖——同一列两条演进路径，
2026-12-13 曾因两轨不一致导致线上种子回滚。tests/test_schema_consistency.py
门禁实测抓到该漂移后收编。幂等守卫：列已存在则跳过（兼容已靠
MIGRATION_DDLS 补过列的存量库）。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c5d8e2f7a9b1'
down_revision: Union[str, Sequence[str], None] = 'e9f6hpcv0g4b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLS = [
    ('department', sa.String(length=50)),
    ('title', sa.String(length=50)),
    ('license_no', sa.String(length=50)),
]


def _existing_cols(table: str) -> set:
    insp = sa.inspect(op.get_bind())
    return {c['name'] for c in insp.get_columns(table)}


def upgrade() -> None:
    """Upgrade schema."""
    existing = _existing_cols('users')
    for name, col_type in _COLS:
        if name not in existing:
            op.add_column('users', sa.Column(name, col_type, nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    existing = _existing_cols('users')
    for name, _col_type in _COLS:
        if name in existing:
            op.drop_column('users', name)
