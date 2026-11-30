"""Migration environment with credential-free errors and target verification."""

from alembic import context
from alembic.util import CommandError
from sqlalchemy.exc import SQLAlchemyError

from database import DatabaseError, get_engine, verify_database_target
from models import Base
import auth_models
import quota_models
import static_models  # Register additive static metadata without changing AI models.

target_metadata = Base.metadata

if context.is_offline_mode():
    # Offline SQL needs only a dialect, never credentials or a live connection.
    context.configure(
        dialect_name="postgresql", target_metadata=target_metadata,
        literal_binds=True, dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    try:
        engine = get_engine()
        with engine.connect() as connection:
            verify_database_target(connection)
            connection.rollback()
            context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
            with context.begin_transaction():
                context.run_migrations()
    except (DatabaseError, SQLAlchemyError):
        raise CommandError("Database migration failed. Check the local target and configuration; details withheld for credential safety.") from None
