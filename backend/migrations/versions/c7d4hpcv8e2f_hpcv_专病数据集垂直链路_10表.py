"""hpcv 专病数据集垂直链路: 10 表（队列/检测/内镜/治疗/随访/标注/授权/合并日志/门禁证书/ADS 导出）

Revision ID: c7d4hpcv8e2f
Revises: f4b8d2a6c9e1
Create Date: 2026-12-08 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c7d4hpcv8e2f'
down_revision: Union[str, Sequence[str], None] = 'f4b8d2a6c9e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # HPCV-GV1.0 专病数据集（一主五源、三层六门、双标一裁）。
    # 平台库只存 HPCV 代理键 + 泛化人口学字段；直接标识符仅存 ODS 文件层。
    op.create_table('hpcv_residents',
    sa.Column('id', sa.String(length=20), nullable=False),
    sa.Column('age', sa.Integer(), nullable=False),
    sa.Column('gender', sa.String(length=10), nullable=False),
    sa.Column('community_code', sa.String(length=40), nullable=False),
    sa.Column('age_group', sa.String(length=10), nullable=False),
    sa.Column('merge_status', sa.String(length=20), nullable=False),
    sa.Column('dataset_version', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )

    op.create_table('hpcv_screening_visits',
    sa.Column('id', sa.String(length=20), nullable=False),
    sa.Column('resident_id', sa.String(length=20), nullable=False),
    sa.Column('batch_id', sa.String(length=40), nullable=False),
    sa.Column('org_code', sa.String(length=40), nullable=False),
    sa.Column('org_type', sa.String(length=20), nullable=False),
    sa.Column('register_channel', sa.String(length=20), nullable=False),
    sa.Column('symptom_score', sa.String(length=500), nullable=False),
    sa.Column('alarm_flag', sa.String(length=60), nullable=False),
    sa.Column('test_method', sa.String(length=10), nullable=False),
    sa.Column('dob_value', sa.String(length=500), nullable=True),
    sa.Column('dpm_value', sa.String(length=500), nullable=True),
    sa.Column('test_judge', sa.String(length=500), nullable=False),
    sa.Column('box_code', sa.String(length=40), nullable=False),
    sa.Column('retest_flag', sa.Boolean(), nullable=False),
    sa.Column('retest_result', sa.String(length=500), nullable=True),
    sa.Column('auth_informed', sa.Boolean(), nullable=False),
    sa.Column('auth_personal', sa.Boolean(), nullable=False),
    sa.Column('auth_datause', sa.Boolean(), nullable=False),
    sa.Column('auth_followup', sa.Boolean(), nullable=False),
    sa.Column('auth_complete', sa.Boolean(), nullable=False),
    sa.Column('valid_person', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_hpcv_screening_visits_resident_id', 'hpcv_screening_visits', ['resident_id'])

    op.create_table('hpcv_endoscopies',
    sa.Column('id', sa.String(length=20), nullable=False),
    sa.Column('resident_id', sa.String(length=20), nullable=False),
    sa.Column('referral_no', sa.String(length=40), nullable=False),
    sa.Column('hospital_code', sa.String(length=40), nullable=False),
    sa.Column('visit_time', sa.String(length=10), nullable=False),
    sa.Column('atrophy_type', sa.String(length=10), nullable=False),
    sa.Column('diagnosis_text', sa.Text(), nullable=False),
    sa.Column('endo_class', sa.String(length=10), nullable=False),
    sa.Column('biopsy_flag', sa.Boolean(), nullable=False),
    sa.Column('pathology_text', sa.Text(), nullable=False),
    sa.Column('cancer_flag', sa.String(length=60), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_hpcv_endoscopies_resident_id', 'hpcv_endoscopies', ['resident_id'])

    op.create_table('hpcv_treatments',
    sa.Column('id', sa.String(length=20), nullable=False),
    sa.Column('resident_id', sa.String(length=20), nullable=False),
    sa.Column('regimen', sa.String(length=60), nullable=False),
    sa.Column('start_date', sa.String(length=10), nullable=False),
    sa.Column('end_date', sa.String(length=10), nullable=False),
    sa.Column('retest_date', sa.String(length=10), nullable=False),
    sa.Column('retest_result', sa.String(length=500), nullable=False),
    sa.Column('eradicated', sa.String(length=60), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_hpcv_treatments_resident_id', 'hpcv_treatments', ['resident_id'])

    op.create_table('hpcv_follow_ups',
    sa.Column('id', sa.String(length=20), nullable=False),
    sa.Column('resident_id', sa.String(length=20), nullable=False),
    sa.Column('referral_no', sa.String(length=40), nullable=False),
    sa.Column('push_channel', sa.String(length=20), nullable=False),
    sa.Column('respond_flag', sa.Boolean(), nullable=False),
    sa.Column('visit_status', sa.String(length=10), nullable=False),
    sa.Column('follow_round', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_hpcv_follow_ups_resident_id', 'hpcv_follow_ups', ['resident_id'])

    op.create_table('hpcv_labels',
    sa.Column('id', sa.String(length=20), nullable=False),
    sa.Column('resident_id', sa.String(length=20), nullable=False),
    sa.Column('label_type', sa.String(length=20), nullable=False),
    sa.Column('label_value', sa.String(length=500), nullable=False),
    sa.Column('pre_label', sa.String(length=500), nullable=False),
    sa.Column('annotator_1', sa.String(length=20), nullable=False),
    sa.Column('annotator_2', sa.String(length=20), nullable=False),
    sa.Column('disagree', sa.Boolean(), nullable=False),
    sa.Column('arbiter', sa.String(length=20), nullable=False),
    sa.Column('arbitrate_result', sa.String(length=500), nullable=False),
    sa.Column('label_version', sa.String(length=10), nullable=False),
    sa.Column('label_class', sa.String(length=10), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_hpcv_labels_resident_id', 'hpcv_labels', ['resident_id'])

    op.create_table('hpcv_consents',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('resident_id', sa.String(length=20), nullable=False),
    sa.Column('consent_type', sa.String(length=20), nullable=False),
    sa.Column('granted', sa.Boolean(), nullable=False),
    sa.Column('granted_at', sa.DateTime(), nullable=True),
    sa.Column('withdrawn_at', sa.DateTime(), nullable=True),
    sa.Column('dataset_version', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_hpcv_consents_id', 'hpcv_consents', ['id'])
    op.create_index('ix_hpcv_consents_resident_id', 'hpcv_consents', ['resident_id'])

    op.create_table('hpcv_merge_log',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('rule', sa.String(length=10), nullable=False),
    sa.Column('confidence', sa.Float(), nullable=False),
    sa.Column('from_key', sa.String(length=40), nullable=False),
    sa.Column('to_resident', sa.String(length=20), nullable=False),
    sa.Column('action', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_hpcv_merge_log_id', 'hpcv_merge_log', ['id'])

    op.create_table('hpcv_gate_runs',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('batch_id', sa.String(length=40), nullable=False),
    sa.Column('results', sa.Text(), nullable=False),
    sa.Column('passed_count', sa.Integer(), nullable=False),
    sa.Column('total_count', sa.Integer(), nullable=False),
    sa.Column('metrics', sa.Text(), nullable=False),
    sa.Column('certificate_hash', sa.String(length=64), nullable=False),
    sa.Column('prev_hash', sa.String(length=64), nullable=True),
    sa.Column('event_hash', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )

    op.create_table('ads_hpcv_gv10',
    sa.Column('id', sa.String(length=20), nullable=False),
    sa.Column('age_group', sa.String(length=10), nullable=False),
    sa.Column('gender', sa.String(length=10), nullable=False),
    sa.Column('district_code', sa.String(length=10), nullable=False),
    sa.Column('community_code', sa.String(length=40), nullable=False),
    sa.Column('cohort_batch', sa.String(length=40), nullable=False),
    sa.Column('test_count', sa.Integer(), nullable=False),
    sa.Column('first_test_month', sa.String(length=10), nullable=False),
    sa.Column('latest_method', sa.String(length=10), nullable=False),
    sa.Column('latest_dob_value', sa.String(length=20), nullable=False),
    sa.Column('latest_dpm_value', sa.String(length=20), nullable=False),
    sa.Column('latest_judge', sa.String(length=4), nullable=False),
    sa.Column('severity_grade', sa.String(length=4), nullable=False),
    sa.Column('push_level', sa.String(length=4), nullable=False),
    sa.Column('retest_count', sa.Integer(), nullable=False),
    sa.Column('infection_state', sa.String(length=10), nullable=False),
    sa.Column('state_basis', sa.String(length=10), nullable=False),
    sa.Column('treatment_history', sa.String(length=4), nullable=False),
    sa.Column('endoscopy_flag', sa.String(length=4), nullable=False),
    sa.Column('endoscopy_class', sa.String(length=10), nullable=False),
    sa.Column('pathology_flag', sa.String(length=4), nullable=False),
    sa.Column('cancer_flag', sa.String(length=4), nullable=False),
    sa.Column('push_flag', sa.String(length=4), nullable=False),
    sa.Column('respond_flag', sa.String(length=4), nullable=False),
    sa.Column('visit_status', sa.String(length=10), nullable=False),
    sa.Column('auth_complete', sa.String(length=4), nullable=False),
    sa.Column('valid_person', sa.String(length=4), nullable=False),
    sa.Column('dataset_version', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('ads_hpcv_gv10')
    op.drop_table('hpcv_gate_runs')
    op.drop_index('ix_hpcv_merge_log_id', table_name='hpcv_merge_log')
    op.drop_table('hpcv_merge_log')
    op.drop_index('ix_hpcv_consents_resident_id', table_name='hpcv_consents')
    op.drop_index('ix_hpcv_consents_id', table_name='hpcv_consents')
    op.drop_table('hpcv_consents')
    op.drop_index('ix_hpcv_labels_resident_id', table_name='hpcv_labels')
    op.drop_table('hpcv_labels')
    op.drop_index('ix_hpcv_follow_ups_resident_id', table_name='hpcv_follow_ups')
    op.drop_table('hpcv_follow_ups')
    op.drop_index('ix_hpcv_treatments_resident_id', table_name='hpcv_treatments')
    op.drop_table('hpcv_treatments')
    op.drop_index('ix_hpcv_endoscopies_resident_id', table_name='hpcv_endoscopies')
    op.drop_table('hpcv_endoscopies')
    op.drop_index('ix_hpcv_screening_visits_resident_id', table_name='hpcv_screening_visits')
    op.drop_table('hpcv_screening_visits')
    op.drop_table('hpcv_residents')
