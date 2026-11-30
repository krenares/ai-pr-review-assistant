"""Per-user GitHub connections through the OAuth web flow.

Security properties:
- The flow starts only after password re-entry and is bound to the signed-in session: the
  random ``state`` is stored only as a SHA-256 hash, expires after 10 minutes and works once.
- PKCE (S256) protects the authorization code; ``allow_signup=false`` keeps GitHub from
  creating accounts mid-flow.
- Access and refresh tokens are encrypted at rest with Fernet (GITHUB_TOKEN_ENCRYPTION_KEY,
  comma-separated for rotation; the first key encrypts). They are never logged or returned.
- Only fixed GitHub hosts are contacted, without redirects or ambient proxy settings.
- Scopes default to none. A GitHub App (recommended) grants fine-grained, read-only
  repository access chosen at installation; an OAuth App may opt into ``repo`` explicitly.
"""

from __future__ import annotations

from base64 import urlsafe_b64encode
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import logging
import os
import re
import secrets
from urllib.parse import urlencode, urlsplit
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from account_models import GitHubConnection, GitHubOAuthState
from auth_models import User, UserSession
from auth_service import AuthError, AuthService, Principal, SESSION_IDLE, aware, digest
from database import session_scope
from email_service import LOOPBACK, public_app_url

logger = logging.getLogger(__name__)
STATE_LIFETIME = timedelta(minutes=10)
REFRESH_MARGIN = timedelta(minutes=5)
ALLOWED_SCOPES = {'read:user', 'public_repo', 'repo', 'read:org'}
LOGIN = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$')
MAX_BODY = 1_000_000
API_HEADERS = {'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'ai-pr-review-assistant'}
# Outcomes passed to the account page as a fixed vocabulary, never free text.
Outcome = str
OUTCOMES = {'connected', 'denied', 'invalid', 'expired', 'session', 'already_linked', 'failed', 'unavailable'}


class OAuthSettings(BaseModel):
    client_id: str | None = Field(default=None, max_length=100)
    client_secret: SecretStr | None = Field(default=None, repr=False, exclude=True)
    encryption_keys: SecretStr | None = Field(default=None, repr=False, exclude=True)
    redirect_uri: str
    scopes: tuple[str, ...] = ()
    timeout_seconds: float = Field(default=10, gt=0, le=30, allow_inf_nan=False)

    @field_validator('client_id')
    @classmethod
    def client_id_shape(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r'[A-Za-z0-9._-]{4,100}', value):
            raise ValueError('GITHUB_OAUTH_CLIENT_ID has an unexpected format.')
        return value

    @field_validator('redirect_uri')
    @classmethod
    def redirect_shape(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ('http', 'https') or not parts.hostname or parts.query or parts.fragment or parts.username:
            raise ValueError('GITHUB_OAUTH_REDIRECT_URI must be an absolute http(s) URL without query or fragment.')
        if parts.scheme == 'http' and parts.hostname not in LOOPBACK:
            raise ValueError('GITHUB_OAUTH_REDIRECT_URI must use https outside local development.')
        return value

    @field_validator('scopes')
    @classmethod
    def scopes_allowed(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        unknown = set(value) - ALLOWED_SCOPES
        if unknown:
            raise ValueError('GITHUB_OAUTH_SCOPES may contain only: ' + ', '.join(sorted(ALLOWED_SCOPES)))
        return value

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret and self.client_secret.get_secret_value()
                    and self.encryption_keys and self.encryption_keys.get_secret_value())

    def cipher(self) -> MultiFernet:
        keys = [key.strip() for key in (self.encryption_keys.get_secret_value() if self.encryption_keys else '').split(',') if key.strip()]
        if not keys:
            raise ValueError('GITHUB_TOKEN_ENCRYPTION_KEY is not set.')
        try:
            return MultiFernet([Fernet(key.encode()) for key in keys])
        except (ValueError, TypeError):
            raise ValueError('GITHUB_TOKEN_ENCRYPTION_KEY must be one or more Fernet keys.') from None

    @classmethod
    def from_environment(cls) -> 'OAuthSettings':
        env = os.environ.get
        redirect = (env('GITHUB_OAUTH_REDIRECT_URI') or '').strip() or f'{public_app_url()}/api/github/oauth/callback'
        return cls(client_id=(env('GITHUB_OAUTH_CLIENT_ID') or '').strip() or None,
                   client_secret=env('GITHUB_OAUTH_CLIENT_SECRET') or None,
                   encryption_keys=env('GITHUB_TOKEN_ENCRYPTION_KEY') or None,
                   redirect_uri=redirect,
                   scopes=tuple(sorted({item for item in re.split(r'[\s,]+', env('GITHUB_OAUTH_SCOPES') or '') if item})),
                   timeout_seconds=env('GITHUB_REQUEST_TIMEOUT_SECONDS') or 10)


@dataclass(frozen=True)
class ConnectionStatus:
    configured: bool
    available: bool
    connected: bool
    login: str | None = None
    scopes: tuple[str, ...] = ()
    connected_at: datetime | None = None


@dataclass(frozen=True)
class Repository:
    full_name: str
    private: bool
    html_url: str
    updated_at: str | None


class GitHubOAuthError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def pkce_challenge(verifier: str) -> str:
    return urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()


class GitHubOAuthService:
    def __init__(self, auth: AuthService | None = None, settings: OAuthSettings | None = None,
                 sessions: Callable[[], AbstractContextManager[Session]] = session_scope,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 transport: httpx.AsyncBaseTransport | None = None):
        self.auth = auth or AuthService(sessions=sessions, clock=clock)
        self._settings = settings
        self.sessions, self.clock, self.transport = sessions, clock, transport

    # ---------- configuration ----------
    def settings(self) -> OAuthSettings | None:
        if self._settings is None:
            try:
                self._settings = OAuthSettings.from_environment()
            except (ValidationError, ValueError):
                logger.warning('GitHub OAuth configuration is invalid; connections are disabled.')
                return None
        return self._settings

    def _ready_settings(self) -> OAuthSettings:
        settings = self.settings()
        if settings is None or not settings.configured:
            raise GitHubOAuthError(503, 'GitHub connections are not configured on this server.')
        try:
            settings.cipher()
        except ValueError:
            raise GitHubOAuthError(503, 'GitHub connections are not configured on this server.') from None
        return settings

    def _client(self, base_url: str, settings: OAuthSettings, **headers: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=base_url, headers={**API_HEADERS, **headers}, timeout=settings.timeout_seconds,
                                 follow_redirects=False, trust_env=False, transport=self.transport)

    # ---------- status ----------
    def status(self, principal: Principal) -> ConnectionStatus:
        settings = self.settings()
        configured = bool(settings and settings.configured)
        if configured:
            try:settings.cipher()
            except ValueError:configured = False
        with self.sessions() as session:
            available = self.auth.features_ready(session)
            row = session.get(GitHubConnection, principal.id) if available else None
        if row is None:
            return ConnectionStatus(configured, available, False)
        return ConnectionStatus(configured, available, True, row.github_login,
                                tuple(item for item in row.scopes.split(',') if item), aware(row.created_at))

    # ---------- authorization ----------
    def start(self, principal: Principal, password: str, client: str) -> str:
        settings = self._ready_settings()
        self.auth.reauthenticate(principal, password, client)
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        now = self.clock()
        with self.sessions() as session:
            if not self.auth.features_ready(session):
                raise GitHubOAuthError(503, 'GitHub connections need the 0008_account_integrations database migration.')
            # One outstanding authorization per account: older links stop working.
            session.execute(delete(GitHubOAuthState).where(GitHubOAuthState.user_id == principal.id))
            session.add(GitHubOAuthState(state_hash=digest(state), user_id=principal.id, session_id=principal.session_id,
                                         verifier_ciphertext=settings.cipher().encrypt(verifier.encode()).decode(),
                                         created_at=now, expires_at=now + STATE_LIFETIME))
            session.commit()
        query = {'client_id': settings.client_id, 'redirect_uri': settings.redirect_uri, 'state': state,
                 'code_challenge': pkce_challenge(verifier), 'code_challenge_method': 'S256', 'allow_signup': 'false'}
        if settings.scopes:
            query['scope'] = ' '.join(settings.scopes)
        return 'https://github.com/login/oauth/authorize?' + urlencode(query)

    def _consume_state(self, principal: Principal | None, state: str | None) -> tuple[Outcome | None, str | None]:
        """Validate and burn the state. Returns (failure outcome, PKCE verifier)."""
        if not isinstance(state, str) or not 20 <= len(state) <= 128:
            return 'invalid', None
        settings = self._ready_settings()
        with self.sessions() as session:
            if not self.auth.features_ready(session):
                return 'unavailable', None
            row = session.get(GitHubOAuthState, digest(state))
            if row is None or row.used_at is not None:
                return 'invalid', None
            if principal is None or row.user_id != principal.id or row.session_id != principal.session_id:
                return 'session', None  # Never burn another session's state.
            # A single conditional UPDATE wins even across processes. Reading then
            # assigning alone allowed two callbacks to exchange the same code.
            claimed=session.execute(update(GitHubOAuthState).where(
                GitHubOAuthState.state_hash==row.state_hash,GitHubOAuthState.used_at.is_(None)
            ).values(used_at=self.clock())).rowcount
            if claimed!=1:return 'invalid',None
            session.commit()
            if aware(row.expires_at) <= self.clock():
                return 'expired', None
            try:
                return None, settings.cipher().decrypt(row.verifier_ciphertext.encode()).decode()
            except InvalidToken:
                return 'failed', None

    async def complete(self, principal: Principal | None, code: str | None, state: str | None, error: str | None) -> Outcome:
        from starlette.concurrency import run_in_threadpool
        try:
            failure, verifier = await run_in_threadpool(self._consume_state, principal, state)
        except GitHubOAuthError:
            return 'unavailable'
        if failure:
            return failure
        if error:
            return 'denied'
        if not isinstance(code, str) or not 1 <= len(code) <= 512:
            return 'invalid'
        settings = self._ready_settings()
        try:
            tokens = await self._token_request(settings, {'code': code, 'redirect_uri': settings.redirect_uri, 'code_verifier': verifier})
            async with self._client('https://api.github.com', settings, Authorization=f'Bearer {tokens["access_token"]}') as client:
                response = await client.get('/user')
            identity = self._json(response) if response.status_code == 200 else None
            github_id, login = (identity or {}).get('id'), (identity or {}).get('login')
            if type(github_id) is not int or github_id <= 0 or not isinstance(login, str) or not LOGIN.fullmatch(login):
                return 'failed'
        except (httpx.HTTPError, GitHubOAuthError):
            return 'failed'
        return await run_in_threadpool(self._store, principal, github_id, login, tokens, settings, digest(state))

    def _store(self, principal: Principal, github_id: int, login: str, tokens: dict, settings: OAuthSettings, state_hash: str) -> Outcome:
        cipher, now = settings.cipher(), self.clock()
        with self.sessions() as session:
            user=session.scalar(select(User).where(User.id==principal.id).with_for_update())
            state=session.scalar(select(GitHubOAuthState).where(GitHubOAuthState.state_hash==state_hash).with_for_update())
            signed=session.get(UserSession,principal.session_id)
            if (user is None or user.status!='active' or signed is None or signed.revoked_at is not None
                or aware(signed.expires_at)<=now or aware(signed.last_seen_at)+SESSION_IDLE<=now):return 'session'
            if state is None or state.used_at is None or state.session_id!=principal.session_id:return 'invalid'
            other = session.scalar(select(GitHubConnection.user_id).where(GitHubConnection.github_user_id == github_id))
            if other is not None and other != principal.id:
                return 'already_linked'
            row = session.get(GitHubConnection, principal.id)
            if row is None:
                row = GitHubConnection(user_id=principal.id, created_at=now)
                session.add(row)
            row.github_user_id, row.github_login, row.updated_at = github_id, login, now
            self._apply_tokens(row, tokens, cipher, now)
            self.auth.event(session, 'github_connected', principal.id, principal.id)
            session.commit()
        return 'connected'

    @staticmethod
    def _apply_tokens(row: GitHubConnection, tokens: dict, cipher: MultiFernet, now: datetime) -> None:
        row.token_ciphertext = cipher.encrypt(tokens['access_token'].encode()).decode()
        row.scopes = ','.join(sorted(s for s in re.split(r'[\s,]+', tokens.get('scope') or '') if s))[:300]
        expires_in, refresh = tokens.get('expires_in'), tokens.get('refresh_token')
        row.token_expires_at = now + timedelta(seconds=expires_in) if type(expires_in) is int and expires_in > 0 else None
        if isinstance(refresh, str) and refresh:
            row.refresh_ciphertext = cipher.encrypt(refresh.encode()).decode()
            refresh_in = tokens.get('refresh_token_expires_in')
            row.refresh_expires_at = now + timedelta(seconds=refresh_in) if type(refresh_in) is int and refresh_in > 0 else None
        else:
            row.refresh_ciphertext = row.refresh_expires_at = None

    @staticmethod
    def _json(response: httpx.Response) -> dict | None:
        if len(response.content) > MAX_BODY:
            return None
        try:
            value = response.json()
        except ValueError:
            return None
        return value if isinstance(value, dict) else None

    async def _token_request(self, settings: OAuthSettings, fields: dict[str, str | None]) -> dict:
        body = {'client_id': settings.client_id, 'client_secret': settings.client_secret.get_secret_value(),
                **{key: value for key, value in fields.items() if value is not None}}
        async with self._client('https://github.com', settings, Accept='application/json') as client:
            response = await client.post('/login/oauth/access_token', data=body)
        value = self._json(response) if response.status_code == 200 else None
        token = (value or {}).get('access_token')
        if not isinstance(token, str) or not 10 <= len(token) <= 512 or (value or {}).get('error'):
            raise GitHubOAuthError(502, 'GitHub did not issue a token.')
        if value.get('token_type','bearer')!='bearer' or not re.fullmatch(r'[A-Za-z0-9_.-]{10,512}',token):
            raise GitHubOAuthError(502, 'GitHub returned invalid token metadata.')
        if value.get('scope') is not None and (not isinstance(value['scope'],str) or len(value['scope'])>300):
            raise GitHubOAuthError(502, 'GitHub returned invalid token metadata.')
        for name in ('expires_in','refresh_token_expires_in'):
            if name in value and (type(value[name]) is not int or not 0<value[name]<=366*86400):
                raise GitHubOAuthError(502, 'GitHub returned invalid token metadata.')
        if 'refresh_token' in value and (not isinstance(value['refresh_token'],str) or not re.fullmatch(r'[A-Za-z0-9_.-]{10,512}',value['refresh_token'])):
            raise GitHubOAuthError(502, 'GitHub returned invalid token metadata.')
        if fields.get('grant_type')=='refresh_token' and not (value.get('expires_in') and value.get('refresh_token') and value.get('refresh_token_expires_in')):
            raise GitHubOAuthError(502, 'GitHub returned incomplete renewal metadata.')
        return value

    # ---------- use and removal ----------
    def _load(self, user_id: UUID) -> tuple[GitHubConnection, OAuthSettings] | None:
        settings = self.settings()
        if settings is None or not settings.configured:
            return None
        with self.sessions() as session:
            if not self.auth.features_ready(session):
                return None
            row = session.get(GitHubConnection, user_id)
            if row is not None:
                session.expunge(row)
            return (row, settings) if row is not None else None

    async def token_for(self, user_id: UUID) -> str | None:
        """The user's decrypted access token, refreshed when it is about to expire."""
        from starlette.concurrency import run_in_threadpool
        loaded = await run_in_threadpool(self._load, user_id)
        if loaded is None:
            return None
        row, settings = loaded
        try:
            cipher = settings.cipher()
            now = self.clock()
            if row.token_expires_at is None or aware(row.token_expires_at) - REFRESH_MARGIN > now:
                return cipher.decrypt(row.token_ciphertext.encode()).decode()
            if not row.refresh_ciphertext or (row.refresh_expires_at and aware(row.refresh_expires_at) <= now):
                raise GitHubOAuthError(409, 'Your GitHub connection expired. Reconnect GitHub in Account settings.')
            refresh = cipher.decrypt(row.refresh_ciphertext.encode()).decode()
            # Refresh tokens work once. Claim durably before the network operation;
            # an interrupted exchange must reconnect, never replay the old secret.
            if not await run_in_threadpool(self._claim_refresh,user_id,row):
                raise GitHubOAuthError(409,'GitHub renewal is already in progress. Refresh connection status before reconnecting.')
            tokens = await self._token_request(settings, {'grant_type': 'refresh_token', 'refresh_token': refresh})
        except (InvalidToken, ValueError):
            raise GitHubOAuthError(409, 'Your GitHub connection could not be read. Reconnect GitHub in Account settings.') from None
        except httpx.HTTPError:
            raise GitHubOAuthError(502, 'GitHub could not renew your connection. Try again shortly.') from None
        except GitHubOAuthError as failure:
            if failure.status == 502:
                raise GitHubOAuthError(409, 'Your GitHub connection expired. Reconnect GitHub in Account settings.') from None
            raise
        if not await run_in_threadpool(self._save_refresh, user_id, tokens, settings, row.token_ciphertext):
            raise GitHubOAuthError(409,'Your GitHub connection changed during renewal. Reconnect in Account settings.')
        return tokens['access_token']

    def _claim_refresh(self,user_id:UUID,old:GitHubConnection)->bool:
        with self.sessions() as session:
            changed=session.execute(update(GitHubConnection).where(
                GitHubConnection.user_id==user_id,GitHubConnection.token_ciphertext==old.token_ciphertext,
                GitHubConnection.refresh_ciphertext==old.refresh_ciphertext
            ).values(refresh_ciphertext=None,refresh_expires_at=None)).rowcount
            session.commit()
            return changed==1

    def _save_refresh(self, user_id: UUID, tokens: dict, settings: OAuthSettings, previous_token:str) -> bool:
        with self.sessions() as session:
            row = session.scalar(select(GitHubConnection).where(GitHubConnection.user_id==user_id).with_for_update())
            if row is None or row.token_ciphertext!=previous_token or row.refresh_ciphertext is not None:
                return False  # Disconnect/reconnect must never be undone by an old response.
            now = self.clock()
            self._apply_tokens(row, tokens, settings.cipher(), now)
            row.updated_at = now
            session.commit()
            return True

    async def disconnect(self, principal: Principal, password: str, client: str) -> bool:
        """Delete the stored connection, then ask GitHub to revoke the grant (best effort)."""
        from starlette.concurrency import run_in_threadpool
        await run_in_threadpool(self.auth.reauthenticate, principal, password, client)
        token = None
        try:
            token = await self.token_for(principal.id)
        except GitHubOAuthError:
            pass
        removed = await run_in_threadpool(self._remove, principal)
        if not removed:
            raise GitHubOAuthError(404, 'No GitHub account is connected.')
        settings = self.settings()
        if not token or settings is None or not settings.configured:
            return False
        try:
            async with self._client('https://api.github.com', settings) as http:
                response = await http.request('DELETE', f'/applications/{settings.client_id}/grant', json={'access_token': token},
                                              auth=(settings.client_id, settings.client_secret.get_secret_value()))
            return response.status_code == 204
        except httpx.HTTPError:
            return False

    def _remove(self, principal: Principal) -> bool:
        with self.sessions() as session:
            if not self.auth.features_ready(session):
                return False
            # Match callback's state-before-connection locking order.
            session.execute(delete(GitHubOAuthState).where(GitHubOAuthState.user_id == principal.id))
            removed = session.execute(delete(GitHubConnection).where(GitHubConnection.user_id == principal.id)).rowcount
            if removed:
                self.auth.event(session, 'github_disconnected', principal.id, principal.id)
            session.commit()
            return bool(removed)

    async def repositories(self, principal: Principal) -> list[Repository]:
        token = await self.token_for(principal.id)
        if token is None:
            raise GitHubOAuthError(404, 'No GitHub account is connected.')
        settings = self._ready_settings()
        try:
            async with self._client('https://api.github.com', settings, Authorization=f'Bearer {token}') as client:
                response = await client.get('/user/repos', params={'per_page': 100, 'sort': 'updated'})
        except httpx.TimeoutException:
            raise GitHubOAuthError(504, 'GitHub timed out. Try again.') from None
        except httpx.HTTPError:
            raise GitHubOAuthError(502, 'Could not reach GitHub. Try again.') from None
        if response.status_code == 401:
            raise GitHubOAuthError(409, 'GitHub rejected your connection. Reconnect GitHub in Account settings.')
        if response.status_code != 200 or len(response.content) > MAX_BODY * 5:
            raise GitHubOAuthError(502, 'GitHub returned an unexpected response.')
        try:
            items = response.json()
        except ValueError:
            items = None
        if not isinstance(items, list):
            raise GitHubOAuthError(502, 'GitHub returned an unexpected response.')
        repos = []
        for item in items[:100]:
            if not isinstance(item, dict):
                continue
            name, url = item.get('full_name'), item.get('html_url')
            if (isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}', name)
                    and isinstance(url, str) and url == f'https://github.com/{name}'):
                updated = item.get('updated_at') if isinstance(item.get('updated_at'), str) else None
                repos.append(Repository(name, item.get('private') is True, url, updated))
        return repos


def get_github_oauth_service() -> GitHubOAuthService:
    return GitHubOAuthService()
