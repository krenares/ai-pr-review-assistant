"""Require ownership after the verified one-time transfer.

Refuses to run while any review or static-analysis run is unassigned, so it can
never silently orphan or reassign historical records.
"""
from alembic import op
import sqlalchemy as sa

revision = '0006_require_ownership'
down_revision = '0005_auth_and_ownership'
branch_labels = None
depends_on = None

TABLES = ('reviews', 'static_analysis_runs')


def upgrade():
    connection = op.get_bind()
    for table in TABLES:
        unassigned = connection.execute(sa.text(f'SELECT count(*) FROM {table} WHERE user_id IS NULL')).scalar_one()
        if unassigned:
            raise RuntimeError(f'{table} has {unassigned} unassigned rows. Run the approved bootstrap transfer first; nothing was changed.')
    for table in TABLES:
        with op.batch_alter_table(table) as batch:
            batch.alter_column('user_id', existing_type=sa.Uuid(), nullable=False)


def downgrade():
    for table in TABLES:
        with op.batch_alter_table(table) as batch:
            batch.alter_column('user_id', existing_type=sa.Uuid(), nullable=True)
