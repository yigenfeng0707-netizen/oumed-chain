"""p3_本体落库: 术语四表（concepts / synonyms / relationships / maps）

Revision ID: f2a6b8c4d0e8
Revises: d7e1f4a8c2b6
Create Date: 2026-12-15 21:10:00.000000

存储演进方案 P3：术语表 + 同义词表 + 关系边 + 跨编码映射落库（此前
LOINC 绑定只有 6 项 Python dict 常量，schema.py OBSERVATION_LOINC）。
种子数据由 app/services/ontology/terminology.py 幂等写入。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f2a6b8c4d0e8'
down_revision: Union[str, Sequence[str], None] = 'd7e1f4a8c2b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables() -> set:
    insp = sa.inspect(op.get_bind())
    return set(insp.get_table_names())


def upgrade() -> None:
    """Upgrade schema."""
    tables = _existing_tables()
    if 'concepts' not in tables:
        op.create_table('concepts',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('system', sa.String(length=30), nullable=False),
            sa.Column('code', sa.String(length=50), nullable=False),
            sa.Column('display', sa.String(length=200), nullable=False),
            sa.Column('definition', sa.String(length=500), nullable=True),
            sa.Column('effective_time', sa.DateTime(), nullable=False),
            sa.Column('obsolete_time', sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_concepts_id'), 'concepts', ['id'], unique=False)
        op.create_index(op.f('ix_concepts_system'), 'concepts', ['system'], unique=False)
        op.create_index(op.f('ix_concepts_code'), 'concepts', ['code'], unique=False)
        op.create_index(op.f('ix_concepts_display'), 'concepts', ['display'], unique=False)
    if 'concept_synonyms' not in tables:
        op.create_table('concept_synonyms',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('concept_id', sa.Integer(), nullable=False),
            sa.Column('synonym', sa.String(length=200), nullable=False),
            sa.Column('lang', sa.String(length=10), nullable=True),
            sa.Column('type', sa.String(length=20), nullable=True),
            sa.ForeignKeyConstraint(['concept_id'], ['concepts.id'], ),
            sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_concept_synonyms_id'), 'concept_synonyms', ['id'], unique=False)
        op.create_index(op.f('ix_concept_synonyms_concept_id'), 'concept_synonyms', ['concept_id'], unique=False)
        op.create_index(op.f('ix_concept_synonyms_synonym'), 'concept_synonyms', ['synonym'], unique=False)
    if 'concept_relationships' not in tables:
        op.create_table('concept_relationships',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('source_id', sa.Integer(), nullable=False),
            sa.Column('target_id', sa.Integer(), nullable=False),
            sa.Column('relationship_id', sa.String(length=40), nullable=False),
            sa.Column('effective_time', sa.DateTime(), nullable=False),
            sa.Column('obsolete_time', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['source_id'], ['concepts.id'], ),
            sa.ForeignKeyConstraint(['target_id'], ['concepts.id'], ),
            sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_concept_relationships_id'), 'concept_relationships', ['id'], unique=False)
        op.create_index(op.f('ix_concept_relationships_source_id'), 'concept_relationships', ['source_id'], unique=False)
        op.create_index(op.f('ix_concept_relationships_target_id'), 'concept_relationships', ['target_id'], unique=False)
        op.create_index(op.f('ix_concept_relationships_relationship_id'), 'concept_relationships', ['relationship_id'], unique=False)
    if 'concept_maps' not in tables:
        op.create_table('concept_maps',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('source_concept_id', sa.Integer(), nullable=False),
            sa.Column('target_concept_id', sa.Integer(), nullable=False),
            sa.Column('map_type', sa.String(length=20), nullable=True),
            sa.Column('effective_time', sa.DateTime(), nullable=False),
            sa.Column('obsolete_time', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['source_concept_id'], ['concepts.id'], ),
            sa.ForeignKeyConstraint(['target_concept_id'], ['concepts.id'], ),
            sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_concept_maps_id'), 'concept_maps', ['id'], unique=False)
        op.create_index(op.f('ix_concept_maps_source_concept_id'), 'concept_maps', ['source_concept_id'], unique=False)
        op.create_index(op.f('ix_concept_maps_target_concept_id'), 'concept_maps', ['target_concept_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    tables = _existing_tables()
    for name in ('concept_maps', 'concept_relationships', 'concept_synonyms', 'concepts'):
        if name in tables:
            op.drop_table(name)
