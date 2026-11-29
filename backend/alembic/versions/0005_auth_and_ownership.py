"""Add accounts, sessions, resets, throttles and audit events; add nullable ownership.

Additive only: no existing row is changed. `reviews.user_id` and
`static_analysis_runs.user_id` start NULL and are assigned by the one-time
`auth_cli bootstrap-admin` transfer before 0006 enforces NOT NULL.
"""
from alembic import op
import sqlalchemy as sa

revision = '0005_auth_and_ownership'
down_revision = '0004_review_model_selection'
branch_labels = None
depends_on = None

UUID_DEFAULT = sa.text('gen_random_uuid()')


def timestamp(name, *, nullable=False, default=True):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable,
                     server_default=sa.func.now() if default else None)


def upgrade():
    op.create_table('users',
        sa.Column('id', sa.Uuid(), server_default=UUID_DEFAULT, nullable=False),
        sa.Column('email', sa.String(length=254), nullable=False),
        sa.Column('display_name', sa.String(length=100), nullable=False),
        sa.Column('password_hash', sa.Text(), nullable=False),
        sa.Column('role', sa.String(length=10), server_default='user', nullable=False),
        sa.Column('status', sa.String(length=12), server_default='pending', nullable=False),
        timestamp('created_at'), timestamp('updated_at'),
        timestamp('approved_at', nullable=True, default=False), timestamp('last_login_at', nullable=True, default=False),
        timestamp('password_changed_at'),
        sa.CheckConstraint("role IN ('admin', 'user')", name=op.f('ck_users_role')),
        sa.CheckConstraint("status IN ('pending', 'active', 'deactivated', 'rejected')", name=op.f('ck_users_status')),
        sa.CheckConstraint('email = lower(email) AND length(email) BETWEEN 3 AND 254', name=op.f('ck_users_email')),
        sa.CheckConstraint('length(trim(display_name)) BETWEEN 1 AND 100', name=op.f('ck_users_display_name')),
        sa.CheckConstraint('length(password_hash) > 0', name=op.f('ck_users_password_hash')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    )
    op.create_index('uq_users_email', 'users', ['email'], unique=True)
    op.create_index('ix_users_status_created', 'users', ['status', 'created_at'])

    op.create_table('user_sessions',
        sa.Column('id', sa.Uuid(), server_default=UUID_DEFAULT, nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('csrf_token', sa.String(length=64), nullable=False),
        timestamp('created_at'), timestamp('last_seen_at'), timestamp('expires_at', default=False),
        timestamp('revoked_at', nullable=True, default=False),
        sa.CheckConstraint('length(token_hash) = 64', name=op.f('ck_user_sessions_token_hash')),
        sa.CheckConstraint('length(csrf_token) >= 32', name=op.f('ck_user_sessions_csrf_token')),
        sa.CheckConstraint('expires_at > created_at', name=op.f('ck_user_sessions_expiry')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_user_sessions_user_id_users'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_user_sessions')),
    )
    op.create_index('uq_user_sessions_token_hash', 'user_sessions', ['token_hash'], unique=True)
    op.create_index('ix_user_sessions_user', 'user_sessions', ['user_id', 'revoked_at'])

    op.create_table('password_reset_tokens',
        sa.Column('id', sa.Uuid(), server_default=UUID_DEFAULT, nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('issued_by', sa.Uuid(), nullable=True),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        timestamp('created_at'), timestamp('expires_at', default=False), timestamp('used_at', nullable=True, default=False),
        sa.CheckConstraint('length(token_hash) = 64', name=op.f('ck_password_reset_tokens_token_hash')),
        sa.CheckConstraint('expires_at > created_at', name=op.f('ck_password_reset_tokens_expiry')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_password_reset_tokens_user_id_users'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['issued_by'], ['users.id'], name=op.f('fk_password_reset_tokens_issued_by_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_password_reset_tokens')),
    )
    op.create_index('uq_password_reset_tokens_token_hash', 'password_reset_tokens', ['token_hash'], unique=True)
    op.create_index('ix_password_reset_tokens_user', 'password_reset_tokens', ['user_id'])

    op.create_table('login_throttles',
        sa.Column('key_hash', sa.String(length=64), nullable=False),
        sa.Column('scope', sa.String(length=12), nullable=False),
        sa.Column('failures', sa.Integer(), server_default='0', nullable=False),
        timestamp('window_started_at', default=False), timestamp('locked_until', nullable=True, default=False),
        sa.CheckConstraint("scope IN ('account', 'ip', 'register', 'reset')", name=op.f('ck_login_throttles_scope')),
        sa.CheckConstraint('length(key_hash) = 64', name=op.f('ck_login_throttles_key_hash')),
        sa.CheckConstraint('failures >= 0', name=op.f('ck_login_throttles_failures')),
        sa.PrimaryKeyConstraint('key_hash', name=op.f('pk_login_throttles')),
    )

    op.create_table('auth_events',
        sa.Column('id', sa.Uuid(), server_default=UUID_DEFAULT, nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=True),
        sa.Column('actor_id', sa.Uuid(), nullable=True),
        sa.Column('event', sa.String(length=40), nullable=False),
        timestamp('created_at'),
        sa.CheckConstraint('length(event) BETWEEN 1 AND 40', name=op.f('ck_auth_events_event')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_auth_events_user_id_users'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['actor_id'], ['users.id'], name=op.f('fk_auth_events_actor_id_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_auth_events')),
    )
    op.create_index('ix_auth_events_created', 'auth_events', ['created_at'])
    op.create_index('ix_auth_events_user', 'auth_events', ['user_id'])

    # Nullable ownership; existing rows keep every value and are assigned by the bootstrap.
    for table, fk_name, index_name in (
        ('reviews', 'fk_reviews_user_id_users', 'ix_reviews_user_created'),
        ('static_analysis_runs', 'fk_static_analysis_runs_user_id_users', 'ix_static_runs_user_created'),
    ):
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column('user_id', sa.Uuid(), nullable=True))
            batch.create_foreign_key(op.f(fk_name), 'users', ['user_id'], ['id'], ondelete='RESTRICT')
        op.create_index(index_name, table, ['user_id', 'created_at', 'id'])


def downgrade():
    # Removes accounts and ownership assignments only; review and scan rows are kept.
    for table, fk_name, index_name in (
        ('static_analysis_runs', 'fk_static_analysis_runs_user_id_users', 'ix_static_runs_user_created'),
        ('reviews', 'fk_reviews_user_id_users', 'ix_reviews_user_created'),
    ):
        op.drop_index(index_name, table_name=table)
        with op.batch_alter_table(table) as batch:
            batch.drop_constraint(op.f(fk_name), type_='foreignkey')
            batch.drop_column('user_id')
    op.drop_index('ix_auth_events_user', table_name='auth_events')
    op.drop_index('ix_auth_events_created', table_name='auth_events')
    op.drop_table('auth_events')
    op.drop_table('login_throttles')
    op.drop_index('ix_password_reset_tokens_user', table_name='password_reset_tokens')
    op.drop_index('uq_password_reset_tokens_token_hash', table_name='password_reset_tokens')
    op.drop_table('password_reset_tokens')
    op.drop_index('ix_user_sessions_user', table_name='user_sessions')
    op.drop_index('uq_user_sessions_token_hash', table_name='user_sessions')
    op.drop_table('user_sessions')
    op.drop_index('ix_users_status_created', table_name='users')
    op.drop_index('uq_users_email', table_name='users')
    op.drop_table('users')
