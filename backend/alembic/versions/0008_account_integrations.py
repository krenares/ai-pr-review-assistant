"""Email verification, GitHub OAuth connections and session device labels: four new tables, no change to existing rows.

Existing accounts get no verification row and therefore stay signed-in-able (grandfathered).
"""
from alembic import op
import sqlalchemy as sa

revision = '0008_account_integrations'
down_revision = '0007_developer_quotas'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('email_verifications',
        sa.Column('user_id', sa.Uuid(), sa.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('email', sa.String(254), nullable=False),
        sa.Column('token_hash', sa.String(64), nullable=True),
        sa.Column('token_expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint('email = lower(email) AND length(email) BETWEEN 3 AND 254', name=op.f('ck_email_verifications_email')),
        sa.CheckConstraint('token_hash IS NULL OR length(token_hash) = 64', name=op.f('ck_email_verifications_token_hash')),
        sa.CheckConstraint('(token_hash IS NULL) = (token_expires_at IS NULL)', name=op.f('ck_email_verifications_token_pair')))
    op.create_index('uq_email_verifications_token_hash', 'email_verifications', ['token_hash'], unique=True)
    op.create_table('github_connections',
        sa.Column('user_id', sa.Uuid(), sa.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('github_user_id', sa.BigInteger(), nullable=False),
        sa.Column('github_login', sa.String(39), nullable=False),
        sa.Column('scopes', sa.String(300), nullable=False, server_default=''),
        sa.Column('token_ciphertext', sa.Text(), nullable=False),
        sa.Column('token_expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('refresh_ciphertext', sa.Text(), nullable=True),
        sa.Column('refresh_expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint('github_user_id > 0', name=op.f('ck_github_connections_github_user_id')),
        sa.CheckConstraint('length(github_login) BETWEEN 1 AND 39', name=op.f('ck_github_connections_github_login')))
    op.create_index('uq_github_connections_github_user_id', 'github_connections', ['github_user_id'], unique=True)
    op.create_table('github_oauth_states',
        sa.Column('state_hash', sa.String(64), primary_key=True),
        sa.Column('user_id', sa.Uuid(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('session_id', sa.Uuid(), sa.ForeignKey('user_sessions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('verifier_ciphertext', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint('length(state_hash) = 64', name=op.f('ck_github_oauth_states_state_hash')),
        sa.CheckConstraint('expires_at > created_at', name=op.f('ck_github_oauth_states_expiry')))
    op.create_index('ix_github_oauth_states_user', 'github_oauth_states', ['user_id'])
    op.create_table('session_devices',
        sa.Column('session_id', sa.Uuid(), sa.ForeignKey('user_sessions.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('label', sa.String(60), nullable=False),
        sa.CheckConstraint('length(label) BETWEEN 1 AND 60', name=op.f('ck_session_devices_label')))


def downgrade():
    # Removes only the new tables. Connected GitHub tokens and pending verifications are discarded.
    op.drop_table('session_devices')
    op.drop_index('ix_github_oauth_states_user', table_name='github_oauth_states')
    op.drop_table('github_oauth_states')
    op.drop_index('uq_github_connections_github_user_id', table_name='github_connections')
    op.drop_table('github_connections')
    op.drop_index('uq_email_verifications_token_hash', table_name='email_verifications')
    op.drop_table('email_verifications')
