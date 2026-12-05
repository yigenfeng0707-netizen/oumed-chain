"""m3 分层决策: 置信度分流台账 + 可演化治理规则表（均含 sha256 存证链）

Revision ID: f4b8d2a6c9e1
Revises: a9c3e1f7b2d4
Create Date: 2026-12-05 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f4b8d2a6c9e1'
down_revision: Union[str, Sequence[str], None] = 'a9c3e1f7b2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 置信度分流台账（P1：智能体结论按置信度分流 auto/pending → 人工复核；
    # 结论类字段应用层 AES-256-GCM 加密，列 DDL 不变；复核动作存证链）
    op.create_table('triage_items',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('source', sa.String(length=30), nullable=False),
    sa.Column('subject_ref', sa.String(length=50), nullable=True),
    sa.Column('hospital_id', sa.Integer(), nullable=True),
    sa.Column('conclusion_key', sa.String(length=500), nullable=False),
    sa.Column('conclusion', sa.String(length=500), nullable=True),
    sa.Column('confidence', sa.Float(), nullable=False),
    sa.Column('threshold', sa.Float(), nullable=False),
    sa.Column('basis', sa.String(length=30), nullable=True),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('occurrences', sa.Integer(), nullable=True),
    sa.Column('last_seen_at', sa.DateTime(), nullable=True),
    sa.Column('reviewer_id', sa.String(length=50), nullable=True),
    sa.Column('review_note', sa.Text(), nullable=True),
    sa.Column('reviewed_at', sa.DateTime(), nullable=True),
    sa.Column('review_prev_hash', sa.String(length=64), nullable=True),
    sa.Column('review_hash', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_triage_items_subject_ref', 'triage_items', ['subject_ref'])
    op.create_index('ix_triage_items_hospital_id', 'triage_items', ['hospital_id'])
    op.create_index('ix_triage_items_conclusion_key', 'triage_items', ['conclusion_key'])
    op.create_index('ix_triage_items_status', 'triage_items', ['status'])

    # 可演化治理规则表（P2：提案 → 金标集回放验证 → 上线/淘汰；版本行存证链）
    op.create_table('governance_rules',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('rule_key', sa.String(length=60), nullable=False),
    sa.Column('module', sa.String(length=30), nullable=False),
    sa.Column('stage', sa.String(length=30), nullable=False),
    sa.Column('action', sa.String(length=30), nullable=False),
    sa.Column('params', sa.Text(), nullable=True),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('note', sa.String(length=500), nullable=True),
    sa.Column('source', sa.String(length=30), nullable=True),
    sa.Column('replay_report', sa.Text(), nullable=True),
    sa.Column('proposed_by', sa.String(length=50), nullable=True),
    sa.Column('prev_hash', sa.String(length=64), nullable=True),
    sa.Column('event_hash', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('activated_at', sa.DateTime(), nullable=True),
    sa.Column('retired_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_governance_rules_rule_key', 'governance_rules', ['rule_key'])
    op.create_index('ix_governance_rules_status', 'governance_rules', ['status'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_governance_rules_status', table_name='governance_rules')
    op.drop_index('ix_governance_rules_rule_key', table_name='governance_rules')
    op.drop_table('governance_rules')
    op.drop_index('ix_triage_items_status', table_name='triage_items')
    op.drop_index('ix_triage_items_conclusion_key', table_name='triage_items')
    op.drop_index('ix_triage_items_hospital_id', table_name='triage_items')
    op.drop_index('ix_triage_items_subject_ref', table_name='triage_items')
    op.drop_table('triage_items')
