"""p3_4 治理冲突裁定: 冲突台账表（重复/矛盾检测 + 监管仲裁，含存证链）

Revision ID: a9c3e1f7b2d4
Revises: e7c1a2b9d4f6
Create Date: 2026-12-04 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a9c3e1f7b2d4'
down_revision: Union[str, Sequence[str], None] = 'e7c1a2b9d4f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 治理冲突台账（P3-4：duplicate/contradiction 检测 + regulator 仲裁；
    # 台账登记 sha256 链；仲裁动作另经 propagation_events 留痕）
    op.create_table('governance_conflicts',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('conflict_type', sa.String(length=20), nullable=False),
    sa.Column('subject_type', sa.String(length=30), nullable=False),
    sa.Column('subject_key', sa.String(length=120), nullable=False),
    sa.Column('payload_a', sa.Text(), nullable=True),
    sa.Column('payload_b', sa.Text(), nullable=True),
    sa.Column('detail', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=True),
    sa.Column('resolution', sa.Text(), nullable=True),
    sa.Column('adjudicator_id', sa.String(length=50), nullable=True),
    sa.Column('adjudicated_at', sa.DateTime(), nullable=True),
    sa.Column('prev_hash', sa.String(length=64), nullable=True),
    sa.Column('event_hash', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_governance_conflicts_status',
                    'governance_conflicts', ['status'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_governance_conflicts_status', table_name='governance_conflicts')
    op.drop_table('governance_conflicts')
