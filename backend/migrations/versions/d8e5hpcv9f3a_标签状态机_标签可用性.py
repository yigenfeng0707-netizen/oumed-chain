"""标签状态机：hpcv_labels.status（prelabel/annotated/arbitrating/certified）

Revision ID: d8e5hpcv9f3a
Revises: c7d4hpcv8e2f
Create Date: 2026-12-12 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd8e5hpcv9f3a'
down_revision: Union[str, Sequence[str], None] = 'c7d4hpcv8e2f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """标签可用性状态机（训练消费方按此过滤：certified 才可入训练集）。"""
    op.add_column('hpcv_labels',
                  sa.Column('status', sa.String(length=20), nullable=False,
                            server_default='prelabel',
                            comment='prelabel 预标/annotated 已标/arbitrating 仲裁中/certified 已认证'))


def downgrade() -> None:
    op.drop_column('hpcv_labels', 'status')
