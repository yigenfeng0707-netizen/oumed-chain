"""p2_1 回写分层: 病历治理产物正式资产表（含存证链）

Revision ID: e7c1a2b9d4f6
Revises: d5b8e9c4f7a1
Create Date: 2026-12-04 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e7c1a2b9d4f6'
down_revision: Union[str, Sequence[str], None] = 'd5b8e9c4f7a1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 病历治理产物正式资产（P2-1 L2 闭环：治理产物直入湖仓资产，可被产品/联邦引用）
    op.create_table('governed_records',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('user_id', sa.String(length=50), nullable=True),
    sa.Column('source_note_hash', sa.String(length=64), nullable=False),
    sa.Column('structured', sa.Text(), nullable=True),
    sa.Column('entity_count', sa.Integer(), nullable=True),
    sa.Column('engine', sa.String(length=20), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=True),
    sa.Column('prev_hash', sa.String(length=64), nullable=True),
    sa.Column('event_hash', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('governed_records')
