"""p1_1 Solution Exchange: 应用质保门申请表 + 跨院采用统计表

Revision ID: d5b8e9c4f7a1
Revises: c3a9f7b2d4e8
Create Date: 2026-12-04 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd5b8e9c4f7a1'
down_revision: Union[str, Sequence[str], None] = 'c3a9f7b2d4e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 应用上架申请（P1-1 质保门：manifest → 四规则 QA → 质保证书入存证链）
    op.create_table('exchange_applications',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('app_name', sa.String(length=120), nullable=False),
    sa.Column('provider', sa.String(length=60), nullable=False),
    sa.Column('version', sa.String(length=20), nullable=True),
    sa.Column('self_built', sa.Boolean(), nullable=True),
    sa.Column('manifest', sa.Text(), nullable=True),
    sa.Column('qa_results', sa.Text(), nullable=True),
    sa.Column('certificate_hash', sa.String(length=64), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('reviewer_note', sa.String(length=500), nullable=True),
    sa.Column('product_id', sa.String(length=36), nullable=True),
    sa.Column('prev_hash', sa.String(length=64), nullable=True),
    sa.Column('event_hash', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('reviewed_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )

    # 跨院采用/调用/评分（P1-3 按临床有用性竞争）
    op.create_table('exchange_adoptions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('app_id', sa.String(length=36), nullable=False),
    sa.Column('hospital', sa.String(length=60), nullable=False),
    sa.Column('event', sa.String(length=20), nullable=False),
    sa.Column('score', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_exchange_adoptions_id'), 'exchange_adoptions', ['id'], unique=False)
    op.create_index(op.f('ix_exchange_adoptions_app_id'), 'exchange_adoptions', ['app_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_exchange_adoptions_app_id'), table_name='exchange_adoptions')
    op.drop_index(op.f('ix_exchange_adoptions_id'), table_name='exchange_adoptions')
    op.drop_table('exchange_adoptions')
    op.drop_table('exchange_applications')
