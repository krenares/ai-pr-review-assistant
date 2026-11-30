"""GitHub account connection routes. Tokens never appear in any response, URL we build, or log."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from auth_routes import SESSION_COOKIE, Strict, client_address, current_principal, no_store
from auth_service import AuthError, AuthService, Principal, get_auth_service
from database import DatabaseError
from github_oauth import OUTCOMES, GitHubOAuthError, GitHubOAuthService

router = APIRouter(prefix='/api/github', tags=['GitHub connection'])


def get_github_oauth_service(auth: AuthService = Depends(get_auth_service)) -> GitHubOAuthService:
    return GitHubOAuthService(auth, sessions=auth.sessions, clock=auth.clock)


class PasswordConfirmation(Strict):
    current_password: str = Field(max_length=256)


class ConnectionOut(BaseModel):
    configured: bool
    available: bool
    connected: bool
    login: str | None
    scopes: list[str]
    connected_at: datetime | None


class StartOut(BaseModel):
    authorization_url: str


class DisconnectOut(BaseModel):
    message: str
    revoked_on_github: bool


class RepositoryOut(BaseModel):
    full_name: str
    private: bool
    html_url: str
    updated_at: str | None


def failure(error: Exception) -> HTTPException:
    if isinstance(error, (AuthError, GitHubOAuthError)):
        return HTTPException(error.status, error.message)
    return HTTPException(503, 'GitHub connection storage is unavailable.')


@router.get('/connection', response_model=ConnectionOut)
async def connection(response: Response, principal: Principal = Depends(current_principal),
                     service: GitHubOAuthService = Depends(get_github_oauth_service)) -> ConnectionOut:
    no_store(response)
    try:
        status = await run_in_threadpool(service.status, principal)
    except DatabaseError as error:
        raise failure(error) from None
    return ConnectionOut(configured=status.configured, available=status.available, connected=status.connected,
                         login=status.login, scopes=list(status.scopes), connected_at=status.connected_at)


@router.post('/oauth/start', response_model=StartOut)
async def start(body: PasswordConfirmation, request: Request, response: Response,
                principal: Principal = Depends(current_principal),
                service: GitHubOAuthService = Depends(get_github_oauth_service)) -> StartOut:
    no_store(response)
    try:
        url = await run_in_threadpool(service.start, principal, body.current_password, client_address(request))
    except (AuthError, GitHubOAuthError, DatabaseError) as error:
        raise failure(error) from None
    return StartOut(authorization_url=url)


@router.get('/oauth/callback', include_in_schema=False)
async def callback(request: Request, service: GitHubOAuthService = Depends(get_github_oauth_service)) -> RedirectResponse:
    """GitHub redirects the browser here. The state, not CSRF headers, proves the request is ours.

    Always answers with a redirect to the account page carrying a fixed outcome word, so codes,
    states and error descriptions from the query string are never reflected."""
    params = request.query_params
    try:
        principal = await run_in_threadpool(service.auth.resolve, request.cookies.get(SESSION_COOKIE))
        outcome = await service.complete(principal, params.get('code'), params.get('state'), params.get('error'))
    except DatabaseError:
        outcome = 'unavailable'
    response = RedirectResponse(f'/account?github={outcome if outcome in OUTCOMES else "failed"}#github', status_code=303)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


@router.post('/connection/disconnect', response_model=DisconnectOut)
async def disconnect(body: PasswordConfirmation, request: Request, principal: Principal = Depends(current_principal),
                     service: GitHubOAuthService = Depends(get_github_oauth_service)) -> DisconnectOut:
    try:
        revoked = await service.disconnect(principal, body.current_password, client_address(request))
    except (AuthError, GitHubOAuthError, DatabaseError) as error:
        raise failure(error) from None
    return DisconnectOut(message='GitHub disconnected.' if revoked else
                         'GitHub disconnected here. To remove the authorization completely, revoke it in your GitHub settings.',
                         revoked_on_github=revoked)


@router.get('/repositories', response_model=list[RepositoryOut])
async def repositories(response: Response, principal: Principal = Depends(current_principal),
                       service: GitHubOAuthService = Depends(get_github_oauth_service)) -> list[RepositoryOut]:
    no_store(response)
    try:
        items = await service.repositories(principal)
    except (GitHubOAuthError, DatabaseError) as error:
        raise failure(error) from None
    return [RepositoryOut(**item.__dict__) for item in items]


async def github_token_for(principal: Principal, service: GitHubOAuthService) -> str | None:
    """The caller's own connected GitHub token, or None to use the public-only server defaults."""
    try:
        return await service.token_for(principal.id)
    except GitHubOAuthError as error:
        raise HTTPException(error.status, error.message) from None
    except DatabaseError:
        return None  # The connection is an enhancement; public access keeps working.
