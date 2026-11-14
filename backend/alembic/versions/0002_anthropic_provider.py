"""Allow Anthropic provider identity without rewriting existing review rows.

Revision ID: 0002_anthropic_provider
Revises: 0001_initial_schema
"""

from alembic import op

revision = '0002_anthropic_provider'
down_revision = '0001_initial_schema'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f('ck_reviews_provider'), 'reviews', type_='check')
    op.create_check_constraint(op.f('ck_reviews_provider'), 'reviews',
                               "provider IN ('OpenAI', 'Anthropic', 'Claude', 'Gemini')")


def downgrade() -> None:
    # PostgreSQL validates the restored constraint. If Anthropic rows exist,
    # downgrade fails transactionally rather than deleting or relabeling them.
    op.drop_constraint(op.f('ck_reviews_provider'), 'reviews', type_='check')
    op.create_check_constraint(op.f('ck_reviews_provider'), 'reviews',
                               "provider IN ('OpenAI', 'Claude', 'Gemini')")
