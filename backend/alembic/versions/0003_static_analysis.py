"""Add independent static-analysis persistence; no AI tables or rows are changed."""
from alembic import op
import sqlalchemy as sa

revision = '0003_static_analysis'
down_revision = '0002_anthropic_provider'
branch_labels = None
depends_on = None

def upgrade():
    # Generated against isolated metadata and reviewed: static tables only.
    op.create_table('static_analysis_runs',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('pr_url', sa.String(length=2048), nullable=False),
    sa.Column('repository_owner', sa.String(length=100), nullable=False),
    sa.Column('repository_name', sa.String(length=100), nullable=False),
    sa.Column('pr_number', sa.Integer(), nullable=False),
    sa.Column('head_repository', sa.String(length=201), nullable=False),
    sa.Column('head_sha', sa.String(length=40), nullable=False),
    sa.Column('base_sha', sa.String(length=40), nullable=False),
    sa.Column('baseline_sha', sa.String(length=40), nullable=True),
    sa.Column('baseline_status', sa.String(length=20), nullable=False),
    sa.Column('engine', sa.String(length=100), nullable=False),
    sa.Column('engine_version', sa.String(length=100), nullable=False),
    sa.Column('rules_version', sa.String(length=100), nullable=False),
    sa.Column('rules_sha256', sa.String(length=64), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('duration_ms', sa.Integer(), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('changed_files', sa.Integer(), nullable=False),
    sa.Column('files_not_retrieved', sa.Integer(), nullable=False),
    sa.Column('warnings', sa.JSON(), nullable=False),
    sa.Column('disclaimer', sa.Text(), nullable=False),
    sa.CheckConstraint("(baseline_status = 'available' AND baseline_sha IS NOT NULL) OR (baseline_status = 'unavailable' AND baseline_sha IS NULL)", name=op.f('ck_static_analysis_runs_baseline_identity')),
    sa.CheckConstraint("baseline_status IN ('available', 'unavailable')", name=op.f('ck_static_analysis_runs_baseline_status')),
    sa.CheckConstraint("status IN ('completed', 'partial', 'unavailable')", name=op.f('ck_static_analysis_runs_status')),
    sa.CheckConstraint('changed_files >= 0 AND files_not_retrieved >= 0 AND files_not_retrieved <= changed_files', name=op.f('ck_static_analysis_runs_coverage')),
    sa.CheckConstraint('duration_ms IS NULL OR duration_ms >= 0', name=op.f('ck_static_analysis_runs_duration')),
    sa.CheckConstraint('length(head_sha) = 40 AND length(base_sha) = 40 AND (baseline_sha IS NULL OR length(baseline_sha) = 40)', name=op.f('ck_static_analysis_runs_revision_lengths')),
    sa.CheckConstraint('length(rules_sha256) = 64', name=op.f('ck_static_analysis_runs_rules_hash')),
    sa.CheckConstraint('length(trim(pr_url)) > 0 AND length(trim(repository_owner)) > 0 AND length(trim(repository_name)) > 0 AND length(trim(head_repository)) > 0 AND length(trim(engine)) > 0 AND length(trim(engine_version)) > 0 AND length(trim(rules_version)) > 0', name=op.f('ck_static_analysis_runs_identity')),
    sa.CheckConstraint('pr_number > 0', name=op.f('ck_static_analysis_runs_pr_number')),
    sa.CheckConstraint('started_at IS NULL OR completed_at IS NULL OR completed_at >= started_at', name=op.f('ck_static_analysis_runs_timestamps')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_static_analysis_runs'))
    )
    op.create_index('ix_static_runs_created_id', 'static_analysis_runs', ['created_at', 'id'], unique=False)
    op.create_index('ix_static_runs_repository_pr', 'static_analysis_runs', ['repository_owner', 'repository_name', 'pr_number'], unique=False)
    op.create_table('static_analyzed_files',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('run_id', sa.Uuid(), nullable=False),
    sa.Column('file_path', sa.Text(), nullable=False),
    sa.Column('previous_path', sa.Text(), nullable=True),
    sa.Column('change_status', sa.Text(), nullable=False),
    sa.Column('language', sa.String(length=30), nullable=True),
    sa.Column('revision_side', sa.String(length=10), nullable=False),
    sa.Column('analysis_revision', sa.String(length=40), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('reason', sa.Text(), nullable=True),
    sa.Column('content_sha256', sa.String(length=64), nullable=True),
    sa.CheckConstraint("revision_side IN ('head', 'baseline')", name=op.f('ck_static_analyzed_files_revision_side')),
    sa.CheckConstraint("status != 'analyzed' OR (analysis_revision IS NOT NULL AND reason IS NULL)", name=op.f('ck_static_analyzed_files_analyzed_metadata')),
    sa.CheckConstraint("status IN ('analyzed', 'skipped', 'not_present', 'error')", name=op.f('ck_static_analyzed_files_status')),
    sa.CheckConstraint('analysis_revision IS NULL OR length(analysis_revision) = 40', name=op.f('ck_static_analyzed_files_revision')),
    sa.CheckConstraint('content_sha256 IS NULL OR length(content_sha256) = 64', name=op.f('ck_static_analyzed_files_content_hash')),
    sa.CheckConstraint('length(trim(file_path)) > 0', name=op.f('ck_static_analyzed_files_file_path')),
    sa.ForeignKeyConstraint(['run_id'], ['static_analysis_runs.id'], name=op.f('fk_static_analyzed_files_run_id_static_analysis_runs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_static_analyzed_files'))
    )
    op.create_index('ix_static_files_run_side', 'static_analyzed_files', ['run_id', 'revision_side'], unique=False)
    op.create_table('static_findings',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('run_id', sa.Uuid(), nullable=False),
    sa.Column('revision_side', sa.String(length=10), nullable=False),
    sa.Column('analysis_revision', sa.String(length=40), nullable=False),
    sa.Column('rule_id', sa.String(length=200), nullable=False),
    sa.Column('file_path', sa.Text(), nullable=False),
    sa.Column('start_line', sa.Integer(), nullable=False),
    sa.Column('end_line', sa.Integer(), nullable=False),
    sa.Column('start_column', sa.Integer(), nullable=False),
    sa.Column('end_column', sa.Integer(), nullable=False),
    sa.Column('original_severity', sa.String(length=20), nullable=True),
    sa.Column('normalized_severity', sa.String(length=20), nullable=True),
    sa.Column('message', sa.Text(), nullable=False),
    sa.Column('coverage_status', sa.String(length=30), nullable=False),
    sa.Column('attribution', sa.String(length=20), nullable=False),
    sa.CheckConstraint("attribution = 'not_assessed'", name=op.f('ck_static_findings_attribution')),
    sa.CheckConstraint("coverage_status IN ('complete_file', 'parser_or_rule_errors')", name=op.f('ck_static_findings_coverage_status')),
    sa.CheckConstraint("normalized_severity IS NULL OR normalized_severity IN ('Critical', 'High', 'Medium', 'Low')", name=op.f('ck_static_findings_normalized_severity')),
    sa.CheckConstraint("original_severity IS NULL OR original_severity IN ('INFO', 'WARNING', 'ERROR')", name=op.f('ck_static_findings_original_severity')),
    sa.CheckConstraint("revision_side IN ('head', 'baseline')", name=op.f('ck_static_findings_revision_side')),
    sa.CheckConstraint('length(analysis_revision) = 40', name=op.f('ck_static_findings_revision')),
    sa.CheckConstraint('length(trim(file_path)) > 0 AND length(trim(rule_id)) > 0 AND length(trim(message)) > 0', name=op.f('ck_static_findings_content')),
    sa.CheckConstraint('start_line > 0 AND end_line >= start_line AND start_column > 0 AND end_column > 0', name=op.f('ck_static_findings_location')),
    sa.ForeignKeyConstraint(['run_id'], ['static_analysis_runs.id'], name=op.f('fk_static_findings_run_id_static_analysis_runs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_static_findings'))
    )
    op.create_index('ix_static_findings_run_side_severity', 'static_findings', ['run_id', 'revision_side', 'normalized_severity'], unique=False)

def downgrade():
    # Destructive to static history; never run without separate approval.
    op.drop_index('ix_static_findings_run_side_severity', table_name='static_findings')
    op.drop_table('static_findings')
    op.drop_index('ix_static_files_run_side', table_name='static_analyzed_files')
    op.drop_table('static_analyzed_files')
    op.drop_index('ix_static_runs_repository_pr', table_name='static_analysis_runs')
    op.drop_index('ix_static_runs_created_id', table_name='static_analysis_runs')
    op.drop_table('static_analysis_runs')
