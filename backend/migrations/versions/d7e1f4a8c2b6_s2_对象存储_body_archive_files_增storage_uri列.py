"""s2_对象存储: body_archive_files 增 storage_uri 列（附件原件出库）

Revision ID: d7e1f4a8c2b6
Revises: c5d8e2f7a9b1
Create Date: 2026-12-15 19:40:00.000000

存储演进方案 S2：附件原件密文落对象存储
（app/services/object_store.py），库内只留 storage_uri + 元数据；
content 转可空，保留历史 BLOB 兼容读（迁移脚本迁空后仅作兼容）。
幂等守卫：列已存在则跳过。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd7e1f4a8c2b6'
down_revision: Union[str, Sequence[str], None] = 'c5d8e2f7a9b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_cols(table: str) -> set:
    insp = sa.inspect(op.get_bind())
    return {c['name'] for c in insp.get_columns(table)}


def upgrade() -> None:
    """Upgrade schema."""
    existing = _existing_cols('body_archive_files')
    if 'storage_uri' not in existing:
        op.add_column('body_archive_files',
                      sa.Column('storage_uri', sa.String(length=500), nullable=True))
    # content 转可空（新写入只留 storage_uri；历史行迁移脚本迁空后仅作兼容）。
    # SQLite 不支持直接 ALTER nullable，走 batch 重建表（PG 亦兼容）。
    with op.batch_alter_table('body_archive_files') as batch_op:
        batch_op.alter_column('content', existing_type=sa.LargeBinary(), nullable=True)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('body_archive_files') as batch_op:
        batch_op.alter_column('content', existing_type=sa.LargeBinary(), nullable=False)
    if 'storage_uri' in _existing_cols('body_archive_files'):
        op.drop_column('body_archive_files', 'storage_uri')
