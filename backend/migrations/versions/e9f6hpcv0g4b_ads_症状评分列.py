"""ADS 增 T0 问卷症状评分列（V1.1 症状因子的真输入，替代检测严重度代理）

Revision ID: e9f6hpcv0g4b
Revises: d8e5hpcv9f3a
Create Date: 2026-12-12 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e9f6hpcv0g4b'
down_revision: Union[str, Sequence[str], None] = 'd8e5hpcv9f3a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('ads_hpcv_gv10',
                  sa.Column('symptom_score', sa.Integer(), nullable=False,
                            server_default='0',
                            comment='T0 问卷症状评分（V1.1 因子输入，0-100）'))


def downgrade() -> None:
    op.drop_column('ads_hpcv_gv10', 'symptom_score')
