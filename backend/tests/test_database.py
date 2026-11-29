"""Offline database checks: synthetic configuration and in-memory SQLite only."""

import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from alembic import command
from alembic.config import Config
from io import StringIO
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

import database
from models import Base, Finding, Review, ReviewedFile
from auth_support import OWNER, seed_user


SYNTHETIC_URL = "postgresql://pr_review_app:synthetic-only@127.0.0.1:5433/pr_review_assistant"


def review(**overrides):
    values = dict(user_id=OWNER, pr_url="https://github.com/example/synthetic/pull/1",
                  repository_owner="example", repository_name="synthetic", pr_number=1,
                  provider="OpenAI", model_identifier="synthetic-model",
                  summary="Synthetic test review", status="completed")
    return Review(**(values | overrides))


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"DATABASE_URL": SYNTHETIC_URL, "PYTHON_DOTENV_DISABLED": "1"})
        self.env.start()
        self.addCleanup(self.env.stop)
        database.get_engine.cache_clear()
        self.addCleanup(database.get_engine.cache_clear)

    def test_valid_url_uses_psycopg_and_redacts_password(self):
        url = database.database_url()
        self.assertEqual(url.drivername, "postgresql+psycopg")
        self.assertNotIn("synthetic-only", str(url))

    def test_invalid_or_other_targets_rejected_safely(self):
        for value in ("", "not-a-url", SYNTHETIC_URL.replace("5433", "5432"),
                      SYNTHETIC_URL.replace("127.0.0.1", "remote.example"),
                      SYNTHETIC_URL.replace("/pr_review_assistant", "/postgres"),
                      SYNTHETIC_URL.replace("pr_review_app:", "other_user:"),
                      SYNTHETIC_URL + "?host=remote.example", SYNTHETIC_URL.replace("5433", "badport")):
            with self.subTest(target_kind=value.split(":", 1)[0]):
                with patch.dict(os.environ, {"DATABASE_URL": value}):
                    with self.assertRaises(database.DatabaseError) as error:
                        database.database_url()
                    self.assertNotIn("synthetic-only", str(error.exception))

    def test_disabled_dotenv_never_opens_file(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(Path, "open") as opened:
            os.environ["PYTHON_DOTENV_DISABLED"] = "1"
            with self.assertRaises(database.DatabaseError):
                database.database_url()
            opened.assert_not_called()

    def test_targeted_dotenv_loading_and_environment_precedence(self):
        contents = "UNRELATED_SETTING=ignored\nDATABASE_URL=" + SYNTHETIC_URL + "\n"
        with patch.dict(os.environ, {}, clear=True), patch.object(Path, "open", return_value=StringIO(contents)):
            self.assertEqual(database.database_url().database, "pr_review_assistant")
        with patch.object(Path, "open") as opened:
            database.database_url()
            opened.assert_not_called()

    def test_engine_is_lazy_and_hides_parameters(self):
        with patch("database.create_engine") as factory:
            database.get_engine()
            self.assertFalse(factory.call_args.kwargs["echo"])
            self.assertTrue(factory.call_args.kwargs["hide_parameters"])
            self.assertEqual(factory.call_args.kwargs["connect_args"]["connect_timeout"], 5)

    def test_session_failures_are_sanitized_and_closed(self):
        session = Mock()
        with patch("database.get_engine"), patch("database.sessionmaker", return_value=Mock(return_value=session)):
            with self.assertRaises(database.DatabaseError) as error:
                with database.session_scope():
                    raise OperationalError("synthetic-only", {}, Exception("synthetic-only"))
            self.assertNotIn("synthetic-only", str(error.exception))
            session.close.assert_called_once()

    def test_server_identity_checked(self):
        conn = Mock()
        good = ("pr_review_assistant", "pr_review_app", 5433, 180002, "127.0.0.1")
        conn.execute.return_value.one.return_value = good
        database.verify_database_target(conn)
        for row in (("postgres", *good[1:]), (*good[:2], 5432, *good[3:]),
                    (*good[:3], 140015, good[4]), (*good[:4], "192.0.2.1")):
            conn.execute.return_value.one.return_value = row
            with self.assertRaises(database.DatabaseError):
                database.verify_database_target(conn)

    def test_initial_migration_renders_without_database_or_secrets(self):
        output = StringIO()
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"), output_buffer=output)
        with patch("database.get_engine", side_effect=AssertionError("No database connection permitted")):
            command.upgrade(config, "0001_initial_schema", sql=True)
        sql = output.getvalue()
        for table in ("reviews", "findings", "reviewed_files", "alembic_version"):
            self.assertIn("CREATE TABLE " + table, sql)
        self.assertEqual(sql.count("ON DELETE CASCADE"), 2)
        self.assertNotIn("synthetic-only", sql)


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", echo=False)
        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(dbapi_connection, _):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(self.engine)
        seed_user(self.engine)
        self.session = Session(self.engine)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.session.close)

    def test_zero_findings_review(self):
        item = review()
        self.session.add(item)
        self.session.flush()
        self.assertIsNotNone(item.id)
        self.assertEqual(item.findings, [])
        self.assertIsNotNone(item.created_at.tzinfo)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Review)), 1)
        self.session.rollback()
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Review)), 0)

    def test_relationships_and_database_delete_cascade(self):
        item = review()
        item.findings.append(Finding(file_path="calculator.py", severity="High", category="Bug",
                                     title="Synthetic finding", explanation="Synthetic explanation",
                                     recommendation="Synthetic fix", line_number=3))
        item.reviewed_files.extend([
            ReviewedFile(file_path="calculator.py", analyzed=True),
            ReviewedFile(file_path="image.png", analyzed=False, skip_reason="Binary file"),
        ])
        self.session.add(item)
        self.session.commit()
        self.session.expire_all()
        self.assertEqual(self.session.get(Review, item.id).findings[0].review.id, item.id)
        self.session.execute(Review.__table__.delete().where(Review.id == item.id))
        self.session.flush()
        for model in (Finding, ReviewedFile):
            self.assertEqual(self.session.scalar(select(func.count()).select_from(model)), 0)

    def test_review_constraints(self):
        for overrides in ({"provider": "Unknown"}, {"status": "unknown"}, {"pr_number": 0},
                          {"input_tokens": -1}, {"output_tokens": -1}, {"files_analyzed": -1},
                          {"diff_characters_analyzed": -1}, {"summary": None}, {"repository_name": " "}):
            with self.subTest(columns=list(overrides)):
                self.session.add(review(**overrides))
                with self.assertRaises(IntegrityError):
                    self.session.flush()
                self.session.rollback()

    def test_child_constraints(self):
        for values in ({"severity": "Unknown"}, {"category": "Unknown"}, {"line_number": 0}):
            item = review()
            item.findings.append(Finding(**(dict(file_path="app.py", severity="High", category="Bug",
                title="Synthetic", explanation="Synthetic", recommendation="Synthetic") | values)))
            self.session.add(item)
            with self.assertRaises(IntegrityError):
                self.session.flush()
            self.session.rollback()

    def test_reviewed_file_unique_and_skip_constraints(self):
        for files in ([ReviewedFile(file_path="a.py", analyzed=True), ReviewedFile(file_path="a.py", analyzed=True)],
                      [ReviewedFile(file_path="a.py", analyzed=False)],
                      [ReviewedFile(file_path="a.py", analyzed=True, skip_reason="Unexpected")]):
            item = review()
            item.reviewed_files.extend(files)
            self.session.add(item)
            with self.assertRaises(IntegrityError):
                self.session.flush()
            self.session.rollback()

    def test_orphan_foreign_key_rejected(self):
        from uuid import uuid4
        self.session.add(ReviewedFile(review_id=uuid4(), file_path="a.py", analyzed=True))
        with self.assertRaises(IntegrityError):
            self.session.flush()
