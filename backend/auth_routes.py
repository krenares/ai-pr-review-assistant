"""Authentication HTTP boundary: cookie sessions, CSRF, origin checks and account routes."""

from __future__ import annotations

from datetime import datetime
import os
import secrets
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware

from auth_service import (
    SESSION_ABSOLUTE, AccountView, AuthError, AuthService, IssuedSession, Principal, get_auth_service, session_cookie_secure,
)
from database import DatabaseError

SESSION_COOKIE = 'prr_session'
CSRF_HEADER = 'X-CSRF-Token'
SAFE_METHODS = {'GET', 'HEAD', 'OPTIONS'}
UNAVAILABLE = 'Account services are unavailable. The authentication migration may be pending.'


def allowed_origins() -> list[str]:
    configured = os.environ.get('APP_ALLOWED_ORIGINS', '')
    origins = [item.strip().rstrip('/') for item in configured.split(',') if item.strip()]
    return origins or ['http://localhost:5173', 'http://127.0.0.1:5173']


class OriginCheckMiddleware(BaseHTTPMiddleware):
    """Reject state-changing API requests sent by a browser from an unexpected origin.

    Browsers attach Origin to cross-site POSTs, so a present-but-unlisted origin is always
    refused. Requests without Origin/Referer (non-browser clients) still need the
    session-bound CSRF token on every authenticated mutation.
    """

    async def dispatch(self, request: Request, call_next):
        if request.method not in SAFE_METHODS and request.url.path.startswith('/api/'):
            origin = request.headers.get('origin')
            if origin is None and (referer := request.headers.get('referer')):
                parts = referer.split('/')
                origin = '/'.join(parts[:3]) if len(parts) >= 3 else referer
            if origin is not None and origin.rstrip('/') not in allowed_origins():
                return JSONResponse({'detail': 'Request origin is not allowed.'}, status_code=403)
        return await call_next(request)


def tokens_match(supplied: str | None, expected: str) -> bool:
    """Constant-time comparison that also rejects non-ASCII header values instead of raising."""
    if not supplied:
        return False
    return secrets.compare_digest(supplied.encode('utf-8', 'surrogateescape'), expected.encode('utf-8'))


def client_address(request: Request) -> str:
    return request.client.host if request.client else 'unknown'


def unavailable() -> HTTPException:
    return HTTPException(503, UNAVAILABLE)


def http_error(error: AuthError) -> HTTPException:
    return HTTPException(error.status, error.message)


async def current_principal(request: Request, service: AuthService = Depends(get_auth_service)) -> Principal:
    """Valid, unexpired session for an active account; CSRF token required for mutations."""
    try:
        principal = await run_in_threadpool(service.resolve, request.cookies.get(SESSION_COOKIE))
    except DatabaseError:
        raise unavailable() from None
    if principal is None:
        raise HTTPException(401, 'Sign in to continue.')
    if request.method not in SAFE_METHODS:
        supplied = request.headers.get(CSRF_HEADER, '')
        if not tokens_match(supplied, principal.csrf_token):
            raise HTTPException(403, 'The request could not be verified. Reload the page and try again.')
    return principal


async def require_admin(principal: Principal = Depends(current_principal)) -> Principal:
    if not principal.is_admin:
        raise HTTPException(403, 'Administrator access is required.')
    return principal


# ---------- schemas ----------
class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class RegisterInput(Strict):
    email: str = Field(max_length=254)
    display_name: str = Field(max_length=100)
    password: str = Field(max_length=256)


class LoginInput(Strict):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


class ResetConfirmInput(Strict):
    token: str = Field(max_length=128)
    password: str = Field(max_length=256)


class PasswordChangeInput(Strict):
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class ProfileInput(Strict):
    display_name: str = Field(max_length=100)


class RoleInput(Strict):
    role: Literal['admin', 'user']


class AccountOut(BaseModel):
    id: UUID
    email: str
    display_name: str
    role: str
    status: str
    created_at: datetime


class AdminAccountOut(AccountOut):
    approved_at: datetime | None
    last_login_at: datetime | None


class SessionOut(BaseModel):
    user: AccountOut
    csrf_token: str


class SessionItem(BaseModel):
    id: UUID
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    current: bool


class MessageOut(BaseModel):
    message: str


class AccountSummaryOut(BaseModel):
    total: int
    active: int
    pending: int
    deactivated: int
    rejected: int
    active_admins: int
    signed_in_last_7_days: int


class ResetIssued(BaseModel):
    reset_token: str
    expires_at: datetime


def account_out(view: AccountView) -> AccountOut:
    return AccountOut(id=view.id, email=view.email, display_name=view.display_name, role=view.role,
                      status=view.status, created_at=view.created_at)


def session_out(principal: Principal) -> SessionOut:
    return SessionOut(user=account_out(principal.user), csrf_token=principal.csrf_token)


def set_session_cookie(response: Response, issued: IssuedSession) -> None:
    response.set_cookie(SESSION_COOKIE, issued.token, max_age=int(SESSION_ABSOLUTE.total_seconds()),
                        httponly=True, secure=session_cookie_secure(), samesite='lax', path='/')


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, httponly=True, secure=session_cookie_secure(), samesite='lax', path='/')


def no_store(response: Response) -> None:
    response.headers['Cache-Control'] = 'no-store'


async def call(service_method, *args):
    try:
        return await run_in_threadpool(service_method, *args)
    except AuthError as error:
        raise http_error(error) from None
    except DatabaseError:
        raise unavailable() from None


# ---------- public authentication routes ----------
auth_router = APIRouter(prefix='/api/auth', tags=['Authentication'])


@auth_router.post('/register', status_code=202, response_model=MessageOut)
async def register(body: RegisterInput, request: Request, service: AuthService = Depends(get_auth_service)) -> MessageOut:
    await call(service.register, body.email, body.display_name, body.password, client_address(request))
    return MessageOut(message='Request received. An administrator must approve the account before you can sign in.')


@auth_router.post('/login', response_model=SessionOut)
async def login(body: LoginInput, request: Request, response: Response,
                service: AuthService = Depends(get_auth_service)) -> SessionOut:
    issued = await call(service.login, body.email, body.password, client_address(request))
    set_session_cookie(response, issued)
    no_store(response)
    return session_out(issued.principal)


@auth_router.get('/session', response_model=SessionOut)
async def session(response: Response, principal: Principal = Depends(current_principal)) -> SessionOut:
    no_store(response)
    return session_out(principal)


@auth_router.post('/logout', status_code=204)
async def logout(request: Request, service: AuthService = Depends(get_auth_service)) -> Response:
    """Idempotent. A live session must present its CSRF token; stale cookies are just cleared."""
    token = request.cookies.get(SESSION_COOKIE)
    try:
        principal = await run_in_threadpool(service.resolve, token)
        if principal is not None:
            supplied = request.headers.get(CSRF_HEADER, '')
            if not tokens_match(supplied, principal.csrf_token):
                raise HTTPException(403, 'The request could not be verified. Reload the page and try again.')
            await run_in_threadpool(service.logout, token)
    except DatabaseError:
        raise unavailable() from None
    response = Response(status_code=204)
    clear_session_cookie(response)
    return response


@auth_router.post('/password-reset/confirm', response_model=MessageOut)
async def confirm_reset(body: ResetConfirmInput, request: Request,
                        service: AuthService = Depends(get_auth_service)) -> MessageOut:
    await call(service.confirm_reset, body.token, body.password, client_address(request))
    return MessageOut(message='Password updated. Sign in with your new password.')


# ---------- signed-in account management ----------
account_router = APIRouter(prefix='/api/account', tags=['Account'])


@account_router.get('/sessions', response_model=list[SessionItem])
async def list_sessions(response: Response, principal: Principal = Depends(current_principal),
                        service: AuthService = Depends(get_auth_service)) -> list[SessionItem]:
    no_store(response)
    return [SessionItem(**item.__dict__) for item in await call(service.sessions_for, principal)]


@account_router.post('/sessions/revoke-others', response_model=MessageOut)
async def revoke_others(principal: Principal = Depends(current_principal),
                        service: AuthService = Depends(get_auth_service)) -> MessageOut:
    count = await call(service.revoke_other_sessions, principal)
    return MessageOut(message=f'Signed out of {count} other {"session" if count == 1 else "sessions"}.')


@account_router.post('/profile', response_model=AccountOut)
async def update_profile(body: ProfileInput, principal: Principal = Depends(current_principal),
                         service: AuthService = Depends(get_auth_service)) -> AccountOut:
    return account_out(await call(service.update_profile, principal, body.display_name))


@account_router.post('/password', response_model=SessionOut)
async def change_password(body: PasswordChangeInput, request: Request, response: Response,
                          principal: Principal = Depends(current_principal),
                          service: AuthService = Depends(get_auth_service)) -> SessionOut:
    issued = await call(service.change_password, principal, body.current_password, body.new_password, client_address(request))
    set_session_cookie(response, issued)
    no_store(response)
    return session_out(issued.principal)


# ---------- administrator account management ----------
admin_router = APIRouter(prefix='/api/admin/users', tags=['Account administration'])


def admin_out(view: AccountView) -> AdminAccountOut:
    return AdminAccountOut(**account_out(view).model_dump(), approved_at=view.approved_at, last_login_at=view.last_login_at)


@admin_router.get('', response_model=list[AdminAccountOut])
async def list_accounts(response: Response, admin: Principal = Depends(require_admin),
                        service: AuthService = Depends(get_auth_service)) -> list[AdminAccountOut]:
    no_store(response)
    return [admin_out(item) for item in await call(service.list_accounts, admin)]


@admin_router.post('/{user_id}/role', response_model=AdminAccountOut)
async def change_role(user_id: UUID, body: RoleInput, admin: Principal = Depends(require_admin),
                      service: AuthService = Depends(get_auth_service)) -> AdminAccountOut:
    return admin_out(await call(service.set_role, admin, user_id, body.role))


@admin_router.post('/{user_id}/password-reset', response_model=ResetIssued)
async def issue_reset(user_id: UUID, response: Response, admin: Principal = Depends(require_admin),
                      service: AuthService = Depends(get_auth_service)) -> ResetIssued:
    no_store(response)
    issued = await call(service.issue_reset, user_id, admin.id)
    return ResetIssued(reset_token=issued.token, expires_at=issued.expires_at)


# Registered last so the literal /role and /password-reset paths match first.
@admin_router.post('/{user_id}/{action}', response_model=AdminAccountOut)
async def change_status(user_id: UUID, action: Literal['approve', 'reject', 'deactivate', 'reactivate'],
                        admin: Principal = Depends(require_admin),
                        service: AuthService = Depends(get_auth_service)) -> AdminAccountOut:
    return admin_out(await call(service.set_status, admin, user_id, action))


# Aggregate counts only; separate prefix so it never collides with per-account routes.
admin_overview_router = APIRouter(prefix='/api/admin', tags=['Account administration'])


@admin_overview_router.get('/summary', response_model=AccountSummaryOut)
async def account_summary(response: Response, admin: Principal = Depends(require_admin),
                          service: AuthService = Depends(get_auth_service)) -> AccountSummaryOut:
    no_store(response)
    return AccountSummaryOut(**await call(service.account_summary, admin))
