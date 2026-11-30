"""Authentication, server-side sessions, persistent throttling and account administration.

Security properties:
- Passwords use Argon2id (pwdlib); hashes are upgraded transparently on sign-in.
- Session and reset tokens are random 256-bit values stored only as SHA-256 hashes.
- Sessions expire after 8 idle hours or 7 days absolute, and are revoked on password
  change, reset, deactivation, role change and logout.
- Failed sign-ins are throttled per account and per client in PostgreSQL, so limits
  survive restarts. Unknown accounts consume the same hashing work as known ones.
- Nothing here logs or returns passwords, hashes or token hashes.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import os
import re
import secrets
from uuid import UUID

from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from auth_models import AuthEvent, LoginThrottle, PasswordResetToken, User, UserSession
from database import DatabaseError, session_scope, verify_database_target
from models import Review
from static_models import StaticAnalysisRun

AUTH_REVISION = '0006_require_ownership'
TRANSFER_REVISION = '0005_auth_and_ownership'
SESSION_IDLE = timedelta(hours=8)
SESSION_ABSOLUTE = timedelta(days=7)
LAST_SEEN_RESOLUTION = timedelta(minutes=5)
RESET_LIFETIME = timedelta(minutes=30)
THROTTLE_WINDOW = timedelta(minutes=15)
# (failures allowed in the window, lock duration). The client limit is deliberately high
# because local deployments see every request from the development proxy address.
THROTTLE_RULES = {
    'account': (5, timedelta(minutes=15)),
    'ip': (100, timedelta(minutes=15)),
    'register': (20, timedelta(hours=1)),
    'reset': (10, timedelta(minutes=15)),
}
PASSWORD_MIN, PASSWORD_MAX = 12, 128
EMAIL = re.compile(r'^[^@\s]{1,64}@[^@\s]+\.[^@\s.]{2,}$')
CONTROL = re.compile(r'[\x00-\x1f\x7f]')
COMMON_PASSWORDS = frozenset({
    'password1234', 'password12345', '123456789012', 'qwertyuiop12', 'letmein12345',
    'administrator', 'welcome12345', 'passwordpassword', '111111111111', 'iloveyou1234',
})

_hasher = PasswordHash((Argon2Hasher(),))
_dummy_hash: str | None = None


class AuthError(Exception):
    """Safe, user-facing failure with an HTTP status."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass(frozen=True)
class AccountView:
    id: UUID
    email: str
    display_name: str
    role: str
    status: str
    created_at: datetime
    approved_at: datetime | None = None
    last_login_at: datetime | None = None


@dataclass(frozen=True)
class Principal:
    user: AccountView
    session_id: UUID
    csrf_token: str

    @property
    def id(self) -> UUID:
        return self.user.id

    @property
    def is_admin(self) -> bool:
        return self.user.role == 'admin'


@dataclass(frozen=True)
class IssuedSession:
    token: str
    principal: Principal
    expires_at: datetime


@dataclass(frozen=True)
class SessionView:
    id: UUID
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    current: bool


@dataclass(frozen=True)
class IssuedReset:
    token: str
    expires_at: datetime


@dataclass(frozen=True)
class TransferResult:
    admin_id: UUID
    reviews: int
    static_runs: int


def aware(value: datetime | None) -> datetime | None:
    """SQLite test rows lose tzinfo; the persistence contract is UTC."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def normalize_email(value: str) -> str:
    email = (value or '').strip().lower()
    if len(email) > 254 or not EMAIL.fullmatch(email):
        raise AuthError(422, 'Enter a valid email address.')
    return email


def clean_display_name(value: str) -> str:
    name = ' '.join((value or '').split())
    if not 1 <= len(name) <= 100 or CONTROL.search(name):
        raise AuthError(422, 'Enter a display name of 1–100 characters.')
    return name


def validate_password(password: str, email: str | None = None) -> str:
    if not isinstance(password, str) or not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise AuthError(422, f'Use a password of {PASSWORD_MIN}–{PASSWORD_MAX} characters.')
    if not password.strip() or CONTROL.search(password):
        raise AuthError(422, 'The password contains unsupported characters.')
    lowered = password.lower()
    if lowered in COMMON_PASSWORDS or len(set(password)) < 4 or (email and lowered in {email, email.split('@')[0]}):
        raise AuthError(422, 'Choose a less predictable password.')
    return password


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> tuple[bool, str | None]:
    """Constant-work verification: unknown accounts verify against a dummy hash."""
    global _dummy_hash
    if password_hash is None:
        if _dummy_hash is None:
            _dummy_hash = _hasher.hash(secrets.token_urlsafe(24))
        _hasher.verify(password or '', _dummy_hash)
        return False, None
    try:
        return _hasher.verify_and_update(password or '', password_hash)
    except Exception:
        return False, None


def account_view(user: User) -> AccountView:
    return AccountView(id=user.id, email=user.email, display_name=user.display_name, role=user.role,
                       status=user.status, created_at=aware(user.created_at), approved_at=aware(user.approved_at),
                       last_login_at=aware(user.last_login_at))


class AuthService:
    def __init__(self, sessions: Callable[[], AbstractContextManager[Session]] = session_scope,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 verify_target: Callable = verify_database_target):
        self.sessions = sessions
        self.clock = clock
        self.verify_target = verify_target

    # ---------- infrastructure ----------
    def check_ready(self) -> None:
        with self.sessions() as session:
            self.verify_target(session.connection())
            version = session.execute(text('SELECT version_num FROM alembic_version')).scalar_one_or_none()
            if version not in (AUTH_REVISION, '0007_developer_quotas'):
                raise DatabaseError('Account storage requires the approved authentication migration.')

    def event(self, session: Session, event: str, user_id: UUID | None = None, actor_id: UUID | None = None) -> None:
        session.add(AuthEvent(event=event, user_id=user_id, actor_id=actor_id, created_at=self.clock()))

    # ---------- persistent throttling ----------
    def _throttle_key(self, scope: str, value: str) -> str:
        return digest(f'{scope}:{value}')

    def _locked(self, session: Session, scope: str, value: str) -> bool:
        row = session.get(LoginThrottle, self._throttle_key(scope, value))
        return bool(row and row.locked_until and aware(row.locked_until) > self.clock())

    def _fail(self, session: Session, scope: str, value: str) -> None:
        now, (limit, lock) = self.clock(), THROTTLE_RULES[scope]
        key = self._throttle_key(scope, value)
        row = session.get(LoginThrottle, key)
        if row is None:
            row = LoginThrottle(key_hash=key, scope=scope, failures=0, window_started_at=now)
            session.add(row)
        if aware(row.window_started_at) + THROTTLE_WINDOW <= now and not (row.locked_until and aware(row.locked_until) > now):
            row.failures, row.window_started_at, row.locked_until = 0, now, None
        row.failures += 1
        if row.failures >= limit:
            row.locked_until = now + lock

    def _clear(self, session: Session, scope: str, value: str) -> None:
        row = session.get(LoginThrottle, self._throttle_key(scope, value))
        if row is not None:
            session.delete(row)

    # ---------- registration and sign-in ----------
    def register(self, email: str, display_name: str, password: str, client: str) -> None:
        """Always the same outcome for new and existing emails; never auto-activates."""
        email = normalize_email(email)
        name = clean_display_name(display_name)
        validate_password(password, email)
        password_hash = hash_password(password)  # Same cost whether or not the email exists.
        with self.sessions() as session:
            if self._locked(session, 'register', client):
                raise AuthError(429, 'Too many requests. Try again later.')
            self._fail(session, 'register', client)  # Counts every attempt from this client.
            existing = session.scalar(select(User.id).where(User.email == email))
            if existing is None:
                now = self.clock()
                user = User(email=email, display_name=name, password_hash=password_hash, role='user', status='pending',
                            created_at=now, updated_at=now, password_changed_at=now)
                session.add(user)
                session.flush()
                self.event(session, 'registration_requested', user.id)
            session.commit()

    def login(self, email: str, password: str, client: str) -> IssuedSession:
        generic = AuthError(401, 'Invalid email or password.')
        try:
            email = normalize_email(email)
        except AuthError:
            verify_password(password, None)
            raise generic from None
        with self.sessions() as session:
            if self._locked(session, 'account', email) or self._locked(session, 'ip', client):
                raise AuthError(429, 'Too many sign-in attempts. Try again later.')
            user = session.scalar(select(User).where(User.email == email))
            valid, updated_hash = verify_password(password, user.password_hash if user else None)
            if not valid:
                self._fail(session, 'account', email)
                self._fail(session, 'ip', client)
                self.event(session, 'login_failed', user.id if user else None)
                session.commit()
                raise generic
            if user.status != 'active':
                self.event(session, 'login_blocked', user.id)
                session.commit()
                raise AuthError(403, 'Your account is awaiting administrator approval.' if user.status == 'pending'
                                else 'This account is not active. Contact an administrator.')
            self._clear(session, 'account', email)
            now = self.clock()
            if updated_hash:
                user.password_hash = updated_hash
            user.last_login_at = now
            issued = self._issue_session(session, user, now)
            self.event(session, 'login', user.id)
            session.commit()
            return issued

    def _issue_session(self, session: Session, user: User, now: datetime) -> IssuedSession:
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        record = UserSession(user_id=user.id, token_hash=digest(token), csrf_token=csrf, created_at=now,
                             last_seen_at=now, expires_at=now + SESSION_ABSOLUTE)
        session.add(record)
        session.flush()
        return IssuedSession(token=token, principal=Principal(account_view(user), record.id, csrf),
                             expires_at=record.expires_at)

    def resolve(self, token: str | None) -> Principal | None:
        if not token or len(token) > 128:
            return None
        with self.sessions() as session:
            record = session.scalar(select(UserSession).where(UserSession.token_hash == digest(token)))
            if record is None or record.revoked_at is not None:
                return None
            now = self.clock()
            if aware(record.expires_at) <= now or aware(record.last_seen_at) + SESSION_IDLE <= now:
                record.revoked_at = now
                session.commit()
                return None
            user = session.get(User, record.user_id)
            if user is None or user.status != 'active':
                return None
            if now - aware(record.last_seen_at) >= LAST_SEEN_RESOLUTION:
                record.last_seen_at = now
                session.commit()
            return Principal(account_view(user), record.id, record.csrf_token)

    def logout(self, token: str | None) -> None:
        if not token or len(token) > 128:
            return
        with self.sessions() as session:
            record = session.scalar(select(UserSession).where(UserSession.token_hash == digest(token)))
            if record is not None and record.revoked_at is None:
                record.revoked_at = self.clock()
                self.event(session, 'logout', record.user_id)
                session.commit()

    def _revoke_all(self, session: Session, user_id: UUID, keep: UUID | None = None) -> int:
        query = update(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        if keep is not None:
            query = query.where(UserSession.id != keep)
        return session.execute(query.values(revoked_at=self.clock())).rowcount or 0

    # ---------- self-service account management ----------
    def sessions_for(self, principal: Principal) -> list[SessionView]:
        with self.sessions() as session:
            now = self.clock()
            rows = session.scalars(select(UserSession).where(UserSession.user_id == principal.id,
                UserSession.revoked_at.is_(None)).order_by(UserSession.created_at.desc())).all()
            return [SessionView(r.id, aware(r.created_at), aware(r.last_seen_at), aware(r.expires_at), r.id == principal.session_id)
                    for r in rows if aware(r.expires_at) > now and aware(r.last_seen_at) + SESSION_IDLE > now]

    def revoke_other_sessions(self, principal: Principal) -> int:
        with self.sessions() as session:
            count = self._revoke_all(session, principal.id, keep=principal.session_id)
            self.event(session, 'sessions_revoked', principal.id, principal.id)
            session.commit()
            return count

    def update_profile(self, principal: Principal, display_name: str) -> AccountView:
        name = clean_display_name(display_name)
        with self.sessions() as session:
            user = session.get(User, principal.id)
            user.display_name, user.updated_at = name, self.clock()
            self.event(session, 'profile_updated', user.id, user.id)
            session.commit()
            return account_view(user)

    def change_password(self, principal: Principal, current: str, new: str, client: str) -> IssuedSession:
        """Rotates the caller's session and signs out every other session."""
        with self.sessions() as session:
            if self._locked(session, 'account', principal.user.email):
                raise AuthError(429, 'Too many attempts. Try again later.')
            user = session.get(User, principal.id)
            valid, _ = verify_password(current, user.password_hash)
            if not valid:
                self._fail(session, 'account', user.email)
                self._fail(session, 'ip', client)
                session.commit()
                raise AuthError(400, 'The current password is incorrect.')
            validate_password(new, user.email)
            if verify_password(new, user.password_hash)[0]:
                raise AuthError(422, 'Choose a password different from the current one.')
            now = self.clock()
            user.password_hash, user.password_changed_at, user.updated_at = hash_password(new), now, now
            self._revoke_all(session, user.id)
            issued = self._issue_session(session, user, now)
            self.event(session, 'password_changed', user.id, user.id)
            session.commit()
            return issued

    # ---------- administrator account management (no access to review content) ----------
    def list_accounts(self, admin: Principal) -> list[AccountView]:
        with self.sessions() as session:
            order = func.coalesce(func.nullif(User.status, 'pending'), '')  # Pending first.
            return [account_view(u) for u in session.scalars(select(User).order_by(order, User.created_at.desc()))]

    def account_summary(self, admin: Principal) -> dict[str, int]:
        """Aggregate account counts for administrators: no names, emails or review content."""
        with self.sessions() as session:
            by_status = dict(session.execute(select(User.status, func.count()).group_by(User.status)).all())
            recent = self.clock() - timedelta(days=7)
            return {
                'total': sum(by_status.values()),
                'active': by_status.get('active', 0), 'pending': by_status.get('pending', 0),
                'deactivated': by_status.get('deactivated', 0), 'rejected': by_status.get('rejected', 0),
                'active_admins': self._active_admins(session),
                'signed_in_last_7_days': session.scalar(select(func.count()).select_from(User).where(
                    User.status == 'active', User.last_login_at >= recent)) or 0,
            }

    def _target(self, session: Session, admin: Principal, user_id: UUID) -> User:
        user = session.get(User, user_id)
        if user is None:
            raise AuthError(404, 'Account not found.')
        return user

    def _active_admins(self, session: Session) -> int:
        return session.scalar(select(func.count()).select_from(User).where(User.role == 'admin', User.status == 'active')) or 0

    def set_status(self, admin: Principal, user_id: UUID, action: str) -> AccountView:
        transitions = {'approve': ({'pending', 'rejected'}, 'active'), 'reject': ({'pending'}, 'rejected'),
                       'deactivate': ({'active'}, 'deactivated'), 'reactivate': ({'deactivated'}, 'active')}
        past = {'approve': 'approved', 'reject': 'rejected', 'deactivate': 'deactivated', 'reactivate': 'reactivated'}
        if action not in transitions:
            raise AuthError(404, 'Unknown account action.')
        allowed, target_status = transitions[action]
        with self.sessions() as session:
            user = self._target(session, admin, user_id)
            if user.id == admin.id:
                raise AuthError(409, 'You cannot change the status of your own account.')
            if user.status not in allowed:
                raise AuthError(409, f'This account is {user.status} and cannot be {past[action]}.')
            if action == 'deactivate' and user.role == 'admin' and self._active_admins(session) <= 1:
                raise AuthError(409, 'At least one active administrator is required.')
            now = self.clock()
            user.status, user.updated_at = target_status, now
            if action == 'approve':
                user.approved_at = now
            if target_status != 'active':
                self._revoke_all(session, user.id)
            self.event(session, f'account_{past[action]}', user.id, admin.id)
            session.commit()
            return account_view(user)

    def set_role(self, admin: Principal, user_id: UUID, role: str) -> AccountView:
        if role not in ('admin', 'user'):
            raise AuthError(422, 'Choose a valid role.')
        with self.sessions() as session:
            user = self._target(session, admin, user_id)
            if user.id == admin.id:
                raise AuthError(409, 'You cannot change your own role.')
            if user.status != 'active':
                raise AuthError(409, 'Approve or reactivate the account before changing its role.')
            if user.role == role:
                return account_view(user)
            user.role, user.updated_at = role, self.clock()
            self._revoke_all(session, user.id)  # New privileges require a fresh sign-in.
            self.event(session, 'role_changed', user.id, admin.id)
            session.commit()
            return account_view(user)

    def issue_reset(self, user_id: UUID, issued_by: UUID | None) -> IssuedReset:
        """Single-use, 30-minute token returned once; only its hash is stored."""
        with self.sessions() as session:
            user = session.get(User, user_id)
            if user is None:
                raise AuthError(404, 'Account not found.')
            if user.status != 'active':
                raise AuthError(409, 'Password resets can be issued only for active accounts.')
            now = self.clock()
            session.execute(update(PasswordResetToken).where(PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None)).values(used_at=now))  # Invalidate older links.
            token = secrets.token_urlsafe(32)
            record = PasswordResetToken(user_id=user.id, issued_by=issued_by, token_hash=digest(token),
                                        created_at=now, expires_at=now + RESET_LIFETIME)
            session.add(record)
            self.event(session, 'reset_issued', user.id, issued_by)
            session.commit()
            return IssuedReset(token, record.expires_at)

    def issue_reset_for_email(self, email: str) -> IssuedReset:
        email = normalize_email(email)
        with self.sessions() as session:
            user_id = session.scalar(select(User.id).where(User.email == email))
        if user_id is None:
            raise AuthError(404, 'Account not found.')
        return self.issue_reset(user_id, None)

    def confirm_reset(self, token: str, password: str, client: str) -> None:
        invalid = AuthError(400, 'This reset link is invalid or has expired. Ask an administrator for a new one.')
        with self.sessions() as session:
            if self._locked(session, 'reset', client):
                raise AuthError(429, 'Too many attempts. Try again later.')
            record = None
            if isinstance(token, str) and 20 <= len(token) <= 128:
                record = session.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == digest(token)))
            now = self.clock()
            user = session.get(User, record.user_id) if record is not None else None
            if record is None or record.used_at is not None or aware(record.expires_at) <= now or user is None or user.status != 'active':
                self._fail(session, 'reset', client)
                session.commit()
                raise invalid
            validate_password(password, user.email)
            user.password_hash, user.password_changed_at, user.updated_at = hash_password(password), now, now
            record.used_at = now
            self._revoke_all(session, user.id)
            self._clear(session, 'account', user.email)
            self.event(session, 'password_reset', user.id)
            session.commit()

    # ---------- one-time administrator bootstrap and historical ownership transfer ----------
    def bootstrap_admin(self, email: str, display_name: str, password: str, *,
                        expect_reviews: int, expect_static_runs: int) -> TransferResult:
        """Create the first administrator and assign every unowned historical row to it.

        One transaction. Refuses unless the schema is exactly at the transfer revision,
        no administrator exists, and the unowned counts equal the operator's expectations.
        Only `user_id` is written; no other column of any historical row changes.
        """
        email = normalize_email(email)
        name = clean_display_name(display_name)
        validate_password(password, email)
        if expect_reviews < 0 or expect_static_runs < 0:
            raise AuthError(422, 'Expected counts must be zero or positive.')
        password_hash = hash_password(password)
        with self.sessions() as session:
            self.verify_target(session.connection())
            version = session.execute(text('SELECT version_num FROM alembic_version')).scalar_one_or_none()
            if version != TRANSFER_REVISION:
                raise AuthError(409, f'Bootstrap requires schema revision {TRANSFER_REVISION}; found {version}. Nothing was changed.')
            if session.scalar(select(func.count()).select_from(User).where(User.role == 'admin')):
                raise AuthError(409, 'An administrator already exists. Nothing was changed.')
            if session.scalar(select(User.id).where(User.email == email)) is not None:
                raise AuthError(409, 'That email is already registered. Nothing was changed.')
            unowned_reviews = session.scalar(select(func.count()).select_from(Review).where(Review.user_id.is_(None))) or 0
            unowned_runs = session.scalar(select(func.count()).select_from(StaticAnalysisRun).where(StaticAnalysisRun.user_id.is_(None))) or 0
            if (unowned_reviews, unowned_runs) != (expect_reviews, expect_static_runs):
                raise AuthError(409, f'Expected {expect_reviews} reviews and {expect_static_runs} static runs without an owner, '
                                     f'found {unowned_reviews} and {unowned_runs}. Nothing was changed.')
            now = self.clock()
            admin = User(email=email, display_name=name, password_hash=password_hash, role='admin', status='active',
                         created_at=now, updated_at=now, approved_at=now, password_changed_at=now)
            session.add(admin)
            session.flush()
            reviews = session.execute(update(Review).where(Review.user_id.is_(None)).values(user_id=admin.id)).rowcount
            runs = session.execute(update(StaticAnalysisRun).where(StaticAnalysisRun.user_id.is_(None)).values(user_id=admin.id)).rowcount
            if (reviews, runs) != (expect_reviews, expect_static_runs):
                session.rollback()
                raise AuthError(409, 'Ownership transfer counts changed during the transaction. Nothing was changed.')
            self.event(session, 'admin_bootstrapped', admin.id, admin.id)
            session.commit()
            return TransferResult(admin.id, reviews, runs)

    def status_report(self) -> dict[str, object]:
        """Counts only, for cutover verification. No emails, names or identifiers."""
        with self.sessions() as session:
            self.verify_target(session.connection())
            version = session.execute(text('SELECT version_num FROM alembic_version')).scalar_one_or_none()
            report: dict[str, object] = {'revision': version}
            report['reviews'] = session.scalar(select(func.count()).select_from(Review)) or 0
            report['static_runs'] = session.scalar(select(func.count()).select_from(StaticAnalysisRun)) or 0
            if version in (TRANSFER_REVISION, AUTH_REVISION, '0007_developer_quotas'):
                report['unowned_reviews'] = session.scalar(select(func.count()).select_from(Review).where(Review.user_id.is_(None))) or 0
                report['unowned_static_runs'] = session.scalar(select(func.count()).select_from(StaticAnalysisRun).where(StaticAnalysisRun.user_id.is_(None))) or 0
                report['accounts_by_status'] = dict(session.execute(select(User.status, func.count()).group_by(User.status)).all())
                report['active_admins'] = self._active_admins(session)
            return report


def session_cookie_secure() -> bool:
    """Secure by default. Plain-HTTP local development must opt out explicitly."""
    return os.environ.get('SESSION_COOKIE_SECURE', 'true').strip().lower() not in {'0', 'false', 'no', 'off'}


def get_auth_service() -> AuthService:
    return AuthService()
