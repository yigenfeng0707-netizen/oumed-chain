"""ontology_v3: 训练清单表 + 联邦任务本体契约持久化两列

Revision ID: 6f4a9c2e7b1d
Revises: b3d7f9a1c5e8
Create Date: 2026-12-18 16:00:00.000000

WP1/WP5 本体能力升级（Spec §3.6）：
- 新表 training_dataset_manifests：训练数据集构建清单（只存聚合统计与
  feature_schema JSON，不存行级数据/标签明文）；
- federation_jobs / distributed_federation_jobs 各新增 nullable 列
  ontology_version VARCHAR(16)、feature_contract_hash VARCHAR(80)，
  与 WP5 联邦写入代码同口径（旧行保持 NULL，向后兼容）。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6f4a9c2e7b1d'
down_revision: Union[str, Sequence[str], None] = 'b3d7f9a1c5e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'training_dataset_manifests',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('task', sa.String(length=64), nullable=False),
        sa.Column('ontology_version', sa.String(length=16), nullable=False),
        sa.Column('feature_contract_hash', sa.String(length=80), nullable=False),
        sa.Column('dataset_version', sa.String(length=32), nullable=True),
        sa.Column('n_rows', sa.Integer(), nullable=False),
        sa.Column('n_features', sa.Integer(), nullable=False),
        sa.Column('n_certified_labels', sa.Integer(), nullable=False),
        sa.Column('feature_schema', sa.Text(), nullable=False),
        sa.Column('created_by', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_training_dataset_manifests_task'),
                    'training_dataset_manifests', ['task'], unique=False)

    # 旧库/新库都可能已存在（或尚未建表）——按存在性安全加列
    insp = sa.inspect(op.get_bind())
    tables = set(insp.get_table_names())
    for table in ("federation_jobs", "distributed_federation_jobs"):
        if table not in tables:
            continue
        existing = {c["name"] for c in insp.get_columns(table)}
        if "ontology_version" not in existing:
            op.add_column(table, sa.Column('ontology_version', sa.String(length=16),
                                           nullable=True))
        if "feature_contract_hash" not in existing:
            op.add_column(table, sa.Column('feature_contract_hash', sa.String(length=80),
                                           nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    insp = sa.inspect(op.get_bind())
    tables = set(insp.get_table_names())
    for table in ("federation_jobs", "distributed_federation_jobs"):
        if table not in tables:
            continue
        existing = {c["name"] for c in insp.get_columns(table)}
        if "feature_contract_hash" in existing:
            op.drop_column(table, 'feature_contract_hash')
        if "ontology_version" in existing:
            op.drop_column(table, 'ontology_version')

    if 'training_dataset_manifests' in tables:
        existing_idx = {i["name"] for i in insp.get_indexes('training_dataset_manifests')}
        if op.f('ix_training_dataset_manifests_task') in existing_idx:
            op.drop_index(op.f('ix_training_dataset_manifests_task'),
                          table_name='training_dataset_manifests')
        op.drop_table('training_dataset_manifests')
