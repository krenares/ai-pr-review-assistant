"""Add developer policies and permanent holds; no ownership/data backfill."""
from alembic import op
import sqlalchemy as sa
revision='0007_developer_quotas'
down_revision='0006_require_ownership'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('developer_policies',
        sa.Column('user_id',sa.Uuid(),sa.ForeignKey('users.id',ondelete='RESTRICT'),primary_key=True),
        *[sa.Column(k,sa.Boolean(),nullable=False,server_default=sa.false()) for k in ('fetch_enabled','static_enabled','ai_enabled')],
        sa.Column('providers',sa.String(80),nullable=False,server_default=''),
        sa.Column('monthly_reviews',sa.Integer(),nullable=False,server_default='0'),
        sa.Column('monthly_usd',sa.Numeric(14,8),nullable=False,server_default='0'),
        sa.Column('input_tokens',sa.Integer(),nullable=False,server_default='0'),
        sa.Column('output_tokens',sa.Integer(),nullable=False,server_default='0'),
        sa.CheckConstraint('monthly_reviews >= 0 AND monthly_usd >= 0 AND input_tokens >= 0 AND output_tokens >= 0',name=op.f('ck_developer_policies_limits')))
    op.create_table('usage_reservations',
        sa.Column('id',sa.Uuid(),primary_key=True,server_default=sa.text('(gen_random_uuid())')),
        sa.Column('user_id',sa.Uuid(),sa.ForeignKey('users.id',ondelete='RESTRICT'),nullable=False),
        sa.Column('request_key',sa.String(36),nullable=False),
        sa.Column('month',sa.String(7),nullable=False),
        sa.Column('provider',sa.String(10),nullable=False),
        sa.Column('model',sa.String(100),nullable=False),
        sa.Column('payload_hash',sa.String(64),nullable=False),
        sa.Column('hold_usd',sa.Numeric(14,8),nullable=False),
        sa.Column('input_bound',sa.Integer(),nullable=False),
        sa.Column('output_cap',sa.Integer(),nullable=False),
        sa.Column('state',sa.String(12),nullable=False),
        sa.Column('pricing_json',sa.String(2000),nullable=False),
        sa.Column('usage_json',sa.String(2000),nullable=True),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),
        sa.UniqueConstraint('user_id','request_key',name=op.f('uq_usage_reservations_user_id')),
        sa.CheckConstraint("state IN ('uncertain','completed')",name=op.f('ck_usage_reservations_state')),
        sa.CheckConstraint('hold_usd >= 0 AND input_bound > 0 AND output_cap > 0',name=op.f('ck_usage_reservations_bounds')))
    op.create_index('ix_usage_reservations_user_id','usage_reservations',['user_id'])
    op.create_index('ix_usage_reservations_month','usage_reservations',['month'])

def downgrade():
    raise RuntimeError('Quota accounting cannot be automatically downgraded or erased.')
