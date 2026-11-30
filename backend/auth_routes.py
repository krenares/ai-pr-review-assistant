"""Authentication HTTP boundary: cookie sessions, CSRF, origin checks and account routes."""

from __future__ import annotations

from datetime import datetime
import os
import secrets
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware

from auth_service import (
    SESSION_ABSOLUTE, AccountView, AuthError, AuthService, IssuedSession, Notice, Principal, get_auth_service, session_cookie_secure,
)
from database import DatabaseError
from email_service import Mailer, get_mailer
from notifications import deliver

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


def user_agent(request: Request) -> str | None:
    return request.headers.get('user-agent')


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


class TokenInput(Strict):
    token: str = Field(max_length=128)


class EmailInput(Strict):
    email: str = Field(max_length=254)


class EmailChangeInput(Strict):
    new_email: str = Field(max_length=254)
    current_password: str = Field(max_length=256)


class RoleInput(Strict):
    role: Literal['admin', 'user']


class AccountOut(BaseModel):
    id: UUID
    email: str
    display_name: str
    role: str
    status: str
    created_at: datetime


Delivery = Literal['sent', 'failed', 'skipped']


class AdminAccountOut(AccountOut):
    approved_at: datetime | None
    last_login_at: datetime | None
    email_verified: bool | None = None
    notification: Delivery | None = None


class SessionOut(BaseModel):
    user: AccountOut
    csrf_token: str


class SessionItem(BaseModel):
    id: UUID
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    current: bool
    device: str | None = None


class MessageOut(BaseModel):
    message: str


class VerificationOut(BaseModel):
    status: Literal['verified', 'already_verified', 'email_changed']
    message: str


class EmailStatusOut(BaseModel):
    email: str
    verified: bool
    pending_email: str | None
    available: bool


class EmailChangeOut(BaseModel):
    message: str
    delivery: Delivery


class AccountSummaryOut(BaseModel):
    total: int
    active: int
    pending: int
    deactivated: int
    rejected: int
    active_admins: int
    signed_in_last_7_days: int


class ResetIssued(BaseModel):
    # Returned only when the link could not be emailed, so the administrator can hand it over.
    reset_token: str | None
    expires_at: datetime
    notification: Delivery = 'skipped'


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


def notify_later(tasks: BackgroundTasks, notice: Notice | None, mailer: Mailer, service: AuthService) -> None:
    """Deliver after the response so timing never reveals whether an account exists."""
    if notice is not None:
        tasks.add_task(deliver, notice, mailer, service)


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
async def register(body: RegisterInput, request: Request, tasks: BackgroundTasks,
                   service: AuthService = Depends(get_auth_service), mailer: Mailer = Depends(get_mailer)) -> MessageOut:
    notice = await call(service.register, body.email, body.display_name, body.password, client_address(request))
    notify_later(tasks, notice, mailer, service)
    if await call(service.verification_enabled):
        return MessageOut(message='Request received. Check your email for a verification link; after you verify, '
                                  'an administrator must approve the account before you can sign in.')
    return MessageOut(message='Request received. An administrator must approve the account before you can sign in.')


@auth_router.post('/verify-email', response_model=VerificationOut)
async def verify_email(body: TokenInput, request: Request, response: Response,
                       service: AuthService = Depends(get_auth_service), mailer: Mailer = Depends(get_mailer)) -> VerificationOut:
    result = await call(service.verify_email, body.token, client_address(request))
    no_store(response)
    if result.status == 'email_changed':
        await run_in_threadpool(deliver, result.notice, mailer, service)  # Tell the previous address.
        clear_session_cookie(response)
        return VerificationOut(status=result.status, message='Email address changed. Every session was signed out; sign in with your new address.')
    if result.status == 'already_verified':
        return VerificationOut(status=result.status, message='This email address is already verified.')
    return VerificationOut(status=result.status, message='Email verified. An administrator will review your account; '
                                                         'you can sign in once it is approved.')


@auth_router.post('/verify-email/resend', status_code=202, response_model=MessageOut)
async def resend_verification(body: EmailInput, request: Request, tasks: BackgroundTasks,
                              service: AuthService = Depends(get_auth_service), mailer: Mailer = Depends(get_mailer)) -> MessageOut:
    notify_later(tasks, await call(service.resend_verification, body.email, client_address(request)), mailer, service)
    return MessageOut(message='If that address has an unverified account, a new link is on its way. Earlier links stop working.')


@auth_router.post('/password-reset/request', status_code=202, response_model=MessageOut)
async def request_reset(body: EmailInput, request: Request, tasks: BackgroundTasks,
                        service: AuthService = Depends(get_auth_service), mailer: Mailer = Depends(get_mailer)) -> MessageOut:
    notify_later(tasks, await call(service.request_password_reset, body.email, client_address(request)), mailer, service)
    return MessageOut(message='If that address belongs to an active account, a reset link is on its way. It expires in 30 minutes.')


@auth_router.post('/login', response_model=SessionOut)
async def login(body: LoginInput, request: Request, response: Response,
                service: AuthService = Depends(get_auth_service)) -> SessionOut:
    issued = await call(service.login, body.email, body.password, client_address(request), user_agent(request))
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
async def confirm_reset(body: ResetConfirmInput, request: Request, tasks: BackgroundTasks,
                        service: AuthService = Depends(get_auth_service), mailer: Mailer = Depends(get_mailer)) -> MessageOut:
    notify_later(tasks, await call(service.confirm_reset, body.token, body.password, client_address(request)), mailer, service)
    return MessageOut(message='Password updated. Sign in with your new password.')


# ---------- signed-in account management ----------
account_router = APIRouter(prefix='/api/account', tags=['Account'])


@account_router.get('/sessions', response_model=list[SessionItem])
async def list_sessions(request: Request, response: Response, principal: Principal = Depends(current_principal),
                        service: AuthService = Depends(get_auth_service)) -> list[SessionItem]:
    no_store(response)
    return [SessionItem(**item.__dict__) for item in await call(service.sessions_for, principal, user_agent(request))]


@account_router.post('/sessions/revoke-others', response_model=MessageOut)
async def revoke_others(principal: Principal = Depends(current_principal),
                        service: AuthService = Depends(get_auth_service)) -> MessageOut:
    count = await call(service.revoke_other_sessions, principal)
    return MessageOut(message=f'Signed out of {count} other {"session" if count == 1 else "sessions"}.')


@account_router.post('/sessions/revoke-all', response_model=MessageOut)
async def revoke_all(response: Response, principal: Principal = Depends(current_principal),
                     service: AuthService = Depends(get_auth_service)) -> MessageOut:
    count = await call(service.revoke_all_sessions, principal)
    clear_session_cookie(response)
    return MessageOut(message=f'Signed out of {count} {"session" if count == 1 else "sessions"}, including this one.')


@account_router.post('/sessions/{session_id}/revoke', response_model=MessageOut)
async def revoke_one(session_id: UUID, response: Response, principal: Principal = Depends(current_principal),
                     service: AuthService = Depends(get_auth_service)) -> MessageOut:
    current = await call(service.revoke_session, principal, session_id)
    if current:
        clear_session_cookie(response)
        return MessageOut(message='Signed out of this device.')
    return MessageOut(message='Session signed out.')


@account_router.get('/email', response_model=EmailStatusOut)
async def email_status(response: Response, principal: Principal = Depends(current_principal),
                       service: AuthService = Depends(get_auth_service)) -> EmailStatusOut:
    no_store(response)
    return EmailStatusOut(**(await call(service.email_status, principal)).__dict__)


@account_router.post('/email', response_model=EmailChangeOut)
async def change_email(body: EmailChangeInput, request: Request, principal: Principal = Depends(current_principal),
                       service: AuthService = Depends(get_auth_service), mailer: Mailer = Depends(get_mailer)) -> EmailChangeOut:
    notice = await call(service.request_email_change, principal, body.new_email, body.current_password, client_address(request))
    # An address already in use gets no message, but the caller sees the same outcome.
    delivery = await run_in_threadpool(deliver, notice, mailer, service) if notice is not None else 'sent'
    if delivery == 'failed':
        return EmailChangeOut(message='The confirmation email could not be sent. Your email address was not changed; try again later.',
                              delivery=delivery)
    if delivery == 'skipped':
        return EmailChangeOut(message='Email delivery is disabled on this server, so the change cannot be confirmed. '
                                      'Your email address was not changed.', delivery=delivery)
    return EmailChangeOut(message='Check the new address for a confirmation link. Your current address stays active until you confirm.',
                          delivery=delivery)


@account_router.post('/profile', response_model=AccountOut)
async def update_profile(body: ProfileInput, principal: Principal = Depends(current_principal),
                         service: AuthService = Depends(get_auth_service)) -> AccountOut:
    return account_out(await call(service.update_profile, principal, body.display_name))


@account_router.post('/password', response_model=SessionOut)
async def change_password(body: PasswordChangeInput, request: Request, response: Response, tasks: BackgroundTasks,
                          principal: Principal = Depends(current_principal),
                          service: AuthService = Depends(get_auth_service), mailer: Mailer = Depends(get_mailer)) -> SessionOut:
    issued = await call(service.change_password, principal, body.current_password, body.new_password, client_address(request),
                        user_agent(request))
    notify_later(tasks, Notice('password_changed', issued.principal.user.email, issued.principal.user.display_name, principal.id),
                 mailer, service)
    set_session_cookie(response, issued)
    no_store(response)
    return session_out(issued.principal)


# ---------- administrator account management ----------
admin_router = APIRouter(prefix='/api/admin/users', tags=['Account administration'])


def admin_out(view: AccountView, notification: str | None = None) -> AdminAccountOut:
    return AdminAccountOut(**account_out(view).model_dump(), approved_at=view.approved_at, last_login_at=view.last_login_at,
                           email_verified=view.email_verified, notification=notification)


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
                      service: AuthService = Depends(get_auth_service), mailer: Mailer = Depends(get_mailer)) -> ResetIssued:
    no_store(response)
    issued = await call(service.issue_reset, user_id, admin.id)
    delivery = await run_in_threadpool(deliver, Notice('reset', issued.email, issued.name, user_id, issued.token), mailer, service)
    # Once emailed, the administrator never sees the link.
    return ResetIssued(reset_token=None if delivery == 'sent' else issued.token, expires_at=issued.expires_at, notification=delivery)


# Registered last so the literal /role and /password-reset paths match first.
@admin_router.post('/{user_id}/{action}', response_model=AdminAccountOut)
async def change_status(user_id: UUID, action: Literal['approve', 'reject', 'deactivate', 'reactivate'],
                        admin: Principal = Depends(require_admin),
                        service: AuthService = Depends(get_auth_service), mailer: Mailer = Depends(get_mailer)) -> AdminAccountOut:
    view = await call(service.set_status, admin, user_id, action)
    if action not in ('approve', 'reject'):
        return admin_out(view)
    notice = Notice('approved' if action == 'approve' else 'rejected', view.email, view.display_name, view.id)
    return admin_out(view, await run_in_threadpool(deliver, notice, mailer, service))


# Aggregate counts only; separate prefix so it never collides with per-account routes.
admin_overview_router = APIRouter(prefix='/api/admin', tags=['Account administration'])


@admin_overview_router.get('/summary', response_model=AccountSummaryOut)
async def account_summary(response: Response, admin: Principal = Depends(require_admin),
                          service: AuthService = Depends(get_auth_service)) -> AccountSummaryOut:
    no_store(response)
    return AccountSummaryOut(**await call(service.account_summary, admin))
