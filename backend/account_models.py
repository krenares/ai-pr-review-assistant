"""Email verification and GitHub OAuth connections. New tables only; existing tables are untouched.

Secrets are never stored in plaintext: verification and OAuth state values are SHA-256 hashes,
and GitHub access tokens and PKCE verifiers are encrypted with Fernet (AES-128-CBC + HMAC).
Accounts without an `email_verifications` row predate verification and are grandfathered.
All features are inactive until the schema reaches `0008_account_integrations`.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from models import Base


class EmailVerification(Base):
    __tablename__ = 'email_verifications'
    __table_args__ = (
        CheckConstraint('email = lower(email) AND length(email) BETWEEN 3 AND 254', name='email'),
        CheckConstraint('token_hash IS NULL OR length(token_hash) = 64', name='token_hash'),
        CheckConstraint('(token_hash IS NULL) = (token_expires_at IS NULL)', name='token_pair'),
        Index('uq_email_verifications_token_hash', 'token_hash', unique=True),
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    # The address being verified: the account email at registration, or a requested new address.
    email: Mapped[str] = mapped_column(String(254))
    token_hash: Mapped[str | None] = mapped_column(String(64))
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GitHubConnection(Base):
    __tablename__ = 'github_connections'
    __table_args__ = (
        CheckConstraint('github_user_id > 0', name='github_user_id'),
        CheckConstraint('length(github_login) BETWEEN 1 AND 39', name='github_login'),
        Index('uq_github_connections_github_user_id', 'github_user_id', unique=True),
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    github_user_id: Mapped[int] = mapped_column(BigInteger)
    github_login: Mapped[str] = mapped_column(String(39))
    scopes: Mapped[str] = mapped_column(String(300), default='', server_default='')
    token_ciphertext: Mapped[str] = mapped_column(Text)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refresh_ciphertext: Mapped[str | None] = mapped_column(Text)
    refresh_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GitHubOAuthState(Base):
    """Single-use, short-lived authorization request bound to one signed-in session."""
    __tablename__ = 'github_oauth_states'
    __table_args__ = (
        CheckConstraint('length(state_hash) = 64', name='state_hash'),
        CheckConstraint('expires_at > created_at', name='expiry'),
        Index('ix_github_oauth_states_user', 'user_id'),
    )
    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id', ondelete='CASCADE'))
    session_id: Mapped[UUID] = mapped_column(ForeignKey('user_sessions.id', ondelete='CASCADE'))
    verifier_ciphertext: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SessionDevice(Base):
    """Coarse device label ("Chrome on macOS") for a session. Never the raw user agent or IP."""
    __tablename__ = 'session_devices'
    __table_args__ = (CheckConstraint('length(label) BETWEEN 1 AND 60', name='label'),)
    session_id: Mapped[UUID] = mapped_column(ForeignKey('user_sessions.id', ondelete='CASCADE'), primary_key=True)
    label: Mapped[str] = mapped_column(String(60))
