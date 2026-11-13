"""Lazy PostgreSQL configuration. Never log URLs or original database errors."""

from contextlib import contextmanager
from functools import lru_cache
from io import StringIO
import os
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker


class DatabaseError(RuntimeError):
    """A credential-free error safe to report to a caller."""


def database_url() -> URL:
    """Read only DATABASE_URL, preserving environment-over-dotenv precedence."""
    value = os.environ.get("DATABASE_URL")
    if value is None and os.environ.get("PYTHON_DOTENV_DISABLED", "").lower() not in {
        "1", "true", "yes", "on",
    }:
        path = Path(__file__).resolve().parent / ".env"
        try:
            with path.open(encoding="utf-8") as source:
                for line in source:
                    candidate = line.strip().removeprefix("export ").lstrip()
                    if candidate.split("=", 1)[0].strip() == "DATABASE_URL":
                        value = dotenv_values(
                            stream=StringIO(candidate), interpolate=False,
                        ).get("DATABASE_URL")
                        break
        except FileNotFoundError:
            pass
        except OSError:
            raise DatabaseError("Database configuration could not be loaded.") from None
    try:
        url = make_url(value or "")
        valid = (
            url.drivername in {"postgresql", "postgresql+psycopg"}
            and url.host in {"127.0.0.1", "localhost", "::1"}
            and url.port == 5433
            and url.database == "pr_review_assistant"
            and url.username == "pr_review_app"
            and bool(url.password)
            and not url.query
        )
    except (ValueError, TypeError, SQLAlchemyError):
        valid = False
    if not valid:
        raise DatabaseError(
            "Configure DATABASE_URL for pr_review_app on the local "
            "pr_review_assistant database, port 5433; URL query overrides are disabled."
        ) from None
    return url.set(drivername="postgresql+psycopg")


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """No connection is made until an explicit database operation."""
    return create_engine(
        database_url(), echo=False, hide_parameters=True,
        pool_pre_ping=True, pool_size=5, max_overflow=0,
        connect_args={
            "connect_timeout": 5,
            "options": "-c timezone=UTC -c search_path=public -c statement_timeout=10000",
        },
    )


def verify_database_target(connection) -> None:
    """Check the actual server identity before any migration DDL is allowed."""
    row = connection.execute(text(
        "SELECT current_database(), current_user, inet_server_port(), "
        "current_setting('server_version_num')::integer, host(inet_server_addr())"
    )).one()
    if (row[0] != "pr_review_assistant" or row[1] != "pr_review_app"
            or row[2] != 5433 or not 180000 <= row[3] < 190000
            or row[4] not in {"127.0.0.1", "::1"}):
        raise DatabaseError("Database target verification failed; no migration was applied.")


@contextmanager
def session_scope():
    """Explicit commit by the caller; otherwise work is rolled back on close."""
    session = None
    try:
        session = sessionmaker(bind=get_engine(), expire_on_commit=False)()
        yield session
    except SQLAlchemyError:
        raise DatabaseError("Database operation failed; check local database availability.") from None
    finally:
        if session is not None:
            try:
                session.close()
            except SQLAlchemyError:
                raise DatabaseError("Database session cleanup failed.") from None


def get_db_session():
    """Future FastAPI dependency; intentionally unused by current endpoints."""
    with session_scope() as session:
        yield session
