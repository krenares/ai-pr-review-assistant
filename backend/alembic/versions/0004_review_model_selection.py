"""Record requested model separately; historical requests remain unknown."""
from alembic import op
import sqlalchemy as sa

revision = '0004_review_model_selection'
down_revision = '0003_static_analysis'
branch_labels = None
depends_on = None

def upgrade():
    op.add_column('reviews', sa.Column('requested_model_identifier', sa.String(100), nullable=True))

def downgrade():
    op.drop_column('reviews', 'requested_model_identifier')
