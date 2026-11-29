"""Accounts, server-side sessions, reset tokens, persistent throttles and audit events.

Secrets are never stored: session and reset tokens are kept only as SHA-256 hashes and
passwords only as Argon2id hashes. Users are deactivated, never deleted, so review
ownership foreign keys can use RESTRICT.
"""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from models import Base, uuid_column

ROLES = ('admin', 'user')
STATUSES = ('pending', 'active', 'deactivated', 'rejected')
THROTTLE_SCOPES = ('account', 'ip', 'register', 'reset')


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = 'users'
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'user')", name='role'),
        CheckConstraint("status IN ('pending', 'active', 'deactivated', 'rejected')", name='status'),
        CheckConstraint('email = lower(email) AND length(email) BETWEEN 3 AND 254', name='email'),
        CheckConstraint('length(trim(display_name)) BETWEEN 1 AND 100', name='display_name'),
        CheckConstraint('length(password_hash) > 0', name='password_hash'),
        Index('uq_users_email', 'email', unique=True),
        Index('ix_users_status_created', 'status', 'created_at'),
    )
    id: Mapped[UUID] = uuid_column()
    email: Mapped[str] = mapped_column(String(254))
    display_name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(10), default='user', server_default='user')
    status: Mapped[str] = mapped_column(String(12), default='pending', server_default='pending')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, server_default=func.now())
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    password_changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, server_default=func.now())


class UserSession(Base):
    __tablename__ = 'user_sessions'
    __table_args__ = (
        CheckConstraint('length(token_hash) = 64', name='token_hash'),
        CheckConstraint('length(csrf_token) >= 32', name='csrf_token'),
        CheckConstraint('expires_at > created_at', name='expiry'),
        Index('uq_user_sessions_token_hash', 'token_hash', unique=True),
        Index('ix_user_sessions_user', 'user_id', 'revoked_at'),
    )
    id: Mapped[UUID] = uuid_column()
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    token_hash: Mapped[str] = mapped_column(String(64))
    # Not a credential on its own: it only accompanies a valid HttpOnly session cookie.
    csrf_token: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PasswordResetToken(Base):
    __tablename__ = 'password_reset_tokens'
    __table_args__ = (
        CheckConstraint('length(token_hash) = 64', name='token_hash'),
        CheckConstraint('expires_at > created_at', name='expiry'),
        Index('uq_password_reset_tokens_token_hash', 'token_hash', unique=True),
        Index('ix_password_reset_tokens_user', 'user_id'),
    )
    id: Mapped[UUID] = uuid_column()
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    issued_by: Mapped[UUID | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    token_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginThrottle(Base):
    """Persistent sliding-window failure counters keyed by a hash of the scope value."""
    __tablename__ = 'login_throttles'
    __table_args__ = (
        CheckConstraint("scope IN ('account', 'ip', 'register', 'reset')", name='scope'),
        CheckConstraint('length(key_hash) = 64', name='key_hash'),
        CheckConstraint('failures >= 0', name='failures'),
    )
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope: Mapped[str] = mapped_column(String(12))
    failures: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuthEvent(Base):
    """Minimal audit trail: no IP addresses, tokens, passwords or request bodies."""
    __tablename__ = 'auth_events'
    __table_args__ = (
        CheckConstraint('length(event) BETWEEN 1 AND 40', name='event'),
        Index('ix_auth_events_created', 'created_at'),
        Index('ix_auth_events_user', 'user_id'),
    )
    id: Mapped[UUID] = uuid_column()
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey('users.id', ondelete='SET NULL'))
    event: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, server_default=func.now())
