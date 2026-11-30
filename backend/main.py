from account_logging import install_oauth_log_redaction
from review_estimate import EstimateRequest, ReviewEstimate
from review_pricing import resolve_price, PricingError
from priced_transport import StandardReviewTransport
from quota_routes import router as quota_router, fetch_permission, static_permission, ai_permission
from quota_service import get_quota_service, QuotaError
from github_comment_routes import router as github_comment_router
from github_routes import router as github_router, get_github_oauth_service, github_token_for
from user_github_service import UserGitHubService
from github_oauth import GitHubOAuthService
from auth_routes import (
    OriginCheckMiddleware, account_router, admin_overview_router, admin_router, allowed_origins, auth_router, current_principal, require_admin,
)
from auth_service import Principal
import os
from pathlib import Path
from typing import Annotated
from uuid import UUID

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Response, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from github_service import GitHubError, GitHubService, Settings
from schemas import FetchPullRequestRequest, PullRequestResponse
from openai_review_service import OpenAIReviewService, ReviewSettings
from review_common import AnalysisError, AnalysisGuard, prepare_input
from claude_review_service import ClaudeReviewService, ClaudeSettings
from gemini_review_service import GeminiReviewService, GeminiSettings
from review_schemas import AnalysisResponse
from model_selection_schemas import SelectedReviewRequest, SelectedReviewResponse, ModelCatalogResponse, ProviderChoice
from model_catalog import ModelCatalog, get_model_catalog, validate_model_choice
from selected_review_adapter import selected_response
from database import DatabaseError
from analysis_readiness import AnalysisReadiness, analysis_readiness
from readiness import readiness
from security_headers import SecurityHeadersMiddleware
from dashboard_schemas import DashboardSummary
from dashboard_service import DashboardService, get_dashboard_service
from persistence_schemas import ReviewPage, StoredReview
from review_persistence_service import ReviewPersistenceService, get_review_store
from comparison_schemas import ComparisonQuery, ComparisonResponse
from review_comparison_service import ComparisonNotFoundError, ReviewComparisonService, get_review_comparison_service
from static_service import get_static_service
from static_source import StaticError
from static_schemas import StaticAnalysisResponse
from static_persistence_schemas import SavedStaticAnalysisResponse, StaticRunPage, StoredStaticRun
from static_persistence_service import StaticPersistenceService, get_static_store
from quality_metrics import PullRequestMetricsResponse, change_metrics
from quality_schemas import QualityAssessmentResponse
from quality_service import QualityAssessmentService, get_quality_service

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

install_oauth_log_redaction()
# Interactive API docs are on by default for local development; set API_DOCS_ENABLED=false in production.
_docs = os.environ.get('API_DOCS_ENABLED', 'true').strip().lower() not in {'0', 'false', 'no', 'off'}
app = FastAPI(docs_url='/docs' if _docs else None, redoc_url='/redoc' if _docs else None,
              openapi_url='/openapi.json' if _docs else None)
app.include_router(quota_router)
app.include_router(auth_router)
app.include_router(account_router)
app.include_router(admin_router)
app.include_router(admin_overview_router)
app.include_router(github_comment_router)
app.include_router(github_router)
analysis_guard = AnalysisGuard()

# Innermost: baseline security headers on every handler response.
app.add_middleware(SecurityHeadersMiddleware)
# Added first so it runs inside CORS: unexpected browser origins never reach a handler.
app.add_middleware(OriginCheckMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-GitHub-Comment-Confirmation", "X-CSRF-Token", "X-Review-Request-ID"],
    expose_headers=["Location"],
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get('/health/ready')
def health_ready(response: Response) -> dict[str, object]:
    """Readiness for startup scripts and load balancers: database reachable and schema current."""
    ready, checks = readiness()
    response.status_code = 200 if ready else 503
    response.headers['Cache-Control'] = 'no-store'
    return {'status': 'ready' if ready else 'not_ready', 'checks': checks}


@app.get('/api/analysis-readiness', response_model=AnalysisReadiness)
def get_analysis_readiness(response: Response, admin: Principal = Depends(ai_permission)) -> AnalysisReadiness:
    response.headers['Cache-Control'] = 'no-store'
    result = analysis_readiness(analysis_guard)
    if not admin.is_admin:
        try:
            snapshot = get_quota_service().snapshot(admin.id)
            policy = snapshot['policy']
            for provider in result.providers:
                if not policy['fetch_enabled'] or provider.provider not in policy['providers'] or snapshot['remaining_reviews'] == 0 or float(snapshot['remaining_usd']) <= 0:
                    provider.can_initiate = False
                    provider.status = 'unavailable'
        except DatabaseError:
            raise HTTPException(503,'Developer permissions are unavailable.') from None
    return result


@app.get('/api/dashboard', response_model=DashboardSummary)
def dashboard_summary(service: DashboardService = Depends(get_dashboard_service),
                      principal: Principal = Depends(current_principal)) -> DashboardSummary:
    try:
        return service.summary(user_id=principal.id)
    except (DatabaseError, ValidationError):
        raise HTTPException(503, 'Saved dashboard data is unavailable. Check FastAPI and PostgreSQL, then try again.') from None


async def github_service_for(principal: Principal, oauth: GitHubOAuthService) -> GitHubService:
    """Public-only retrieval with server defaults, or the caller's own connected GitHub account."""
    settings = Settings.from_environment()
    token = await github_token_for(principal, oauth)
    return UserGitHubService(settings.model_copy(update={'token': token})) if token else GitHubService(settings)


@app.post("/api/pull-requests/fetch", response_model=PullRequestMetricsResponse | PullRequestResponse)
async def fetch_pull_request(request: FetchPullRequestRequest, include_metrics: bool = Query(default=False),
                             admin: Principal = Depends(fetch_permission),
                             oauth: GitHubOAuthService = Depends(get_github_oauth_service)) -> PullRequestResponse:
    try:
        github = await github_service_for(admin, oauth)
    except ValidationError:
        raise HTTPException(503, "Invalid GitHub timeout configuration on the server.") from None
    try:
        pr = await github.fetch(request.url)
        return PullRequestMetricsResponse(**pr.model_dump(), change_metrics=change_metrics(pr=pr)) if include_metrics else pr
    except GitHubError as error:
        raise HTTPException(error.status_code, error.message) from None


@app.post('/api/static-analyses', response_model=SavedStaticAnalysisResponse)
async def analyze_static(request: FetchPullRequestRequest, response: Response,
    store: StaticPersistenceService = Depends(get_static_store),
    admin: Principal = Depends(static_permission)) -> StaticAnalysisResponse:
    scanned = False
    try:
        await run_in_threadpool(store.check_ready)
        result = await get_static_service().analyze(request.url)
        scanned = True
        scan_id = await run_in_threadpool(lambda: store.save(request.url, result, user_id=admin.id))
        response.headers['Location'] = f'/api/static-analyses/{scan_id}'
        return result.model_copy(update={'scan_id': scan_id})
    except QuotaError as error:
        raise HTTPException(error.status,error.message) from None
    except DatabaseError:
        message = ('Static analysis completed but could not be saved. No automatic retry was made.' if scanned else
            'Static-analysis storage is unavailable or its migration is pending. No static scan was started.')
        raise HTTPException(503, message) from None
    except StaticError as error:
        raise HTTPException(error.status_code, error.message) from None
    except (ValidationError, OSError):
        raise HTTPException(503, 'Static analyzer configuration is unavailable.') from None


@app.get('/api/static-analyses', response_model=StaticRunPage)
def list_static_analyses(limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    store: StaticPersistenceService = Depends(get_static_store),
    principal: Principal = Depends(current_principal)) -> StaticRunPage:
    try:
        return store.list(user_id=principal.id, limit=limit, offset=offset)
    except (DatabaseError, ValidationError):
        raise HTTPException(503, 'Static-analysis storage is unavailable.') from None


@app.get('/api/static-analyses/{scan_id}', response_model=StoredStaticRun)
def get_static_analysis(scan_id: UUID, store: StaticPersistenceService = Depends(get_static_store),
                        principal: Principal = Depends(current_principal)) -> StoredStaticRun:
    try:
        result = store.get(scan_id, user_id=principal.id)
    except (DatabaseError, ValidationError):
        raise HTTPException(503, 'Static-analysis storage is unavailable.') from None
    if result is None:
        raise HTTPException(404, 'Static analysis not found.')
    return result


@app.get('/api/models', response_model=ModelCatalogResponse)
async def available_models(provider: ProviderChoice = Query(default='openai'),
    catalog: ModelCatalog = Depends(get_model_catalog), admin: Principal = Depends(ai_permission)) -> ModelCatalogResponse:
    try:
        await run_in_threadpool(get_quota_service().check, admin, 'ai', provider)
    except QuotaError as error:
        raise HTTPException(error.status,error.message) from None
    except DatabaseError:
        raise HTTPException(503,'Developer permissions are unavailable.') from None
    return await catalog.get(provider)


@app.post('/api/reviews/estimate',response_model=ReviewEstimate)
async def estimate_review(request:EstimateRequest,response:Response,
    principal:Principal=Depends(ai_permission),quota=Depends(get_quota_service),
    catalog:ModelCatalog=Depends(get_model_catalog),oauth:GitHubOAuthService=Depends(get_github_oauth_service)):
    response.headers['Cache-Control']='no-store'
    try:
        await run_in_threadpool(quota.check,principal,'fetch')
        await run_in_threadpool(quota.check,principal,'ai',request.provider)
        validate_model_choice(request.provider,request.model)
        settings=(GeminiSettings.from_environment() if request.provider=='gemini' else
                  ClaudeSettings.from_environment() if request.provider=='claude' else ReviewSettings.from_environment())
        model=await catalog.resolve(request.provider,request.model,settings.model)
        price=resolve_price(request.provider,model)
        pr=await (await github_service_for(principal,oauth)).fetch(request.url)
        return await run_in_threadpool(quota.preview,principal,request.provider,model,pr,settings,price)
    except PricingError:
        raise HTTPException(503,'Fresh verified pricing is unavailable. No AI request or reservation was made.') from None
    except QuotaError as error:raise HTTPException(error.status,error.message) from None
    except (GitHubError,AnalysisError) as error:raise HTTPException(error.status_code,error.message) from None
    except (DatabaseError,ValidationError):
        raise HTTPException(503,'The reservation preview is unavailable. No AI request or reservation was made.') from None


@app.post("/api/reviews/analyze", response_model=SelectedReviewResponse, response_model_exclude_unset=True)
async def analyze_pull_request(
    request: SelectedReviewRequest,
    response: Response,
    store: ReviewPersistenceService = Depends(get_review_store),
    catalog: ModelCatalog = Depends(get_model_catalog),
    admin: Principal = Depends(ai_permission),
    quota=Depends(get_quota_service),
    request_key: str | None = Header(default=None,alias='X-Review-Request-ID'),
    oauth: GitHubOAuthService = Depends(get_github_oauth_service),
) -> AnalysisResponse:
    acquired = False
    reservation = None
    analysis_completed = False
    provider_name = {'openai': 'OpenAI', 'claude': 'Claude', 'gemini': 'Gemini'}[request.provider]
    try:
        if request.model is not None:
            validate_model_choice(request.provider, request.model)
        settings = (GeminiSettings.from_environment() if request.provider == 'gemini' else
                    ClaudeSettings.from_environment() if request.provider == 'claude' else ReviewSettings.from_environment())
        settings.require_enabled()
        await run_in_threadpool(quota.check, admin, 'fetch')
        await run_in_threadpool(quota.check, admin, 'ai', request.provider)
        selected_model = await catalog.resolve(request.provider, request.model, settings.model)
        price = resolve_price(request.provider,selected_model)
        settings = settings.model_copy(update={'model': selected_model})
        github = await github_service_for(admin, oauth)
        analysis_guard.acquire()
        acquired = True
        pr = await github.fetch(request.url)
        prepare_input(pr, settings)
        if request.provider == 'gemini':
            await run_in_threadpool(store.check_ready, 'Gemini', require_model_identity=True)
            reservation = await run_in_threadpool(quota.reserve, admin, request.provider, selected_model, pr, settings, request_key, price.catalog_hash)
            if reservation is not None: settings = settings.model_copy(update={'max_output_tokens': reservation[1]})
            result = await GeminiReviewService(settings, transport=StandardReviewTransport(request.provider,selected_model,settings.max_output_tokens,expected_hash=price.catalog_hash)).analyze(pr)
        elif request.provider == 'claude':
            await run_in_threadpool(store.check_ready, 'Anthropic', require_model_identity=True)
            reservation = await run_in_threadpool(quota.reserve, admin, request.provider, selected_model, pr, settings, request_key, price.catalog_hash)
            if reservation is not None: settings = settings.model_copy(update={'max_output_tokens': reservation[1]})
            result = await ClaudeReviewService(settings, transport=StandardReviewTransport(request.provider,selected_model,settings.max_output_tokens,expected_hash=price.catalog_hash)).analyze(pr)
        else:
            await run_in_threadpool(store.check_ready, require_model_identity=True)
            reservation = await run_in_threadpool(quota.reserve, admin, request.provider, selected_model, pr, settings, request_key, price.catalog_hash)
            if reservation is not None: settings = settings.model_copy(update={'max_output_tokens': reservation[1]})
            result = await OpenAIReviewService(settings, transport=StandardReviewTransport(request.provider,selected_model,settings.max_output_tokens,expected_hash=price.catalog_hash)).analyze(pr)
        result = selected_response(result, selected_model, explicit=request.model is not None)
        await run_in_threadpool(quota.validate_usage, admin, reservation, result.usage)
        analysis_completed = True
        if request.provider == 'gemini':
            review_id = await run_in_threadpool(lambda: store.save(request.url, pr, result, user_id=admin.id, provider='Gemini', requested_model_identifier=selected_model))
        elif request.provider == 'claude':
            review_id = await run_in_threadpool(lambda: store.save(request.url, pr, result, user_id=admin.id, provider='Anthropic', requested_model_identifier=selected_model))
        else:
            review_id = await run_in_threadpool(lambda: store.save(request.url, pr, result, user_id=admin.id, requested_model_identifier=selected_model))
        await run_in_threadpool(quota.complete, admin, reservation, result.usage)
        response.headers["Location"] = f"/api/reviews/{review_id}"
        return result
    except PricingError:
        raise HTTPException(503,'Fresh verified pricing is unavailable for this exact model. No provider request was made.') from None
    except QuotaError as error:
        raise HTTPException(error.status,error.message) from None
    except DatabaseError:
        message = (
            "Analysis completed but could not be saved. No automatic retry was made; "
            "repeating analysis may incur another API charge."
            if analysis_completed else
            f"Review storage is unavailable. No {provider_name} request was made."
        )
        raise HTTPException(503, message) from None
    except ValidationError:
        raise HTTPException(503, "Invalid backend analysis configuration.") from None
    except GitHubError as error:
        raise HTTPException(error.status_code, error.message) from None
    except AnalysisError as error:
        raise HTTPException(error.status_code, {
            "message": error.message,
            "skipped_files": [file.model_dump() for file in error.skipped_files],
        }) from None
    finally:
        if acquired:
            analysis_guard.release()


@app.get("/api/reviews", response_model=ReviewPage)
def list_reviews(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    store: ReviewPersistenceService = Depends(get_review_store),
    principal: Principal = Depends(current_principal),
) -> ReviewPage:
    try:
        return store.list(user_id=principal.id, limit=limit, offset=offset)
    except DatabaseError:
        raise HTTPException(503, "Review storage is unavailable.") from None


@app.get('/api/reviews/comparison', response_model=ComparisonResponse)
def compare_reviews(
    query: Annotated[ComparisonQuery, Query()],
    service: ReviewComparisonService = Depends(get_review_comparison_service),
    principal: Principal = Depends(current_principal),
) -> ComparisonResponse:
    try:
        return service.compare(query, user_id=principal.id)
    except ComparisonNotFoundError:
        raise HTTPException(404, 'No completed saved reviews were found for this pull request.') from None
    except DatabaseError:
        raise HTTPException(503, 'Review storage is unavailable.') from None


@app.get('/api/quality-assessment', response_model=QualityAssessmentResponse)
def quality_assessment(query: Annotated[ComparisonQuery, Query()],
    service: QualityAssessmentService = Depends(get_quality_service),
    principal: Principal = Depends(current_principal)) -> QualityAssessmentResponse:
    try:
        return service.assess(query, user_id=principal.id)
    except (DatabaseError, ValidationError):
        raise HTTPException(503, 'Saved quality assessment is unavailable. Check local database availability.') from None


@app.get("/api/reviews/{review_id}", response_model=StoredReview)
def get_review(
    review_id: UUID,
    store: ReviewPersistenceService = Depends(get_review_store),
    principal: Principal = Depends(current_principal),
) -> StoredReview:
    try:
        review = store.get(review_id, user_id=principal.id)
    except DatabaseError:
        raise HTTPException(503, "Review storage is unavailable.") from None
    if review is None:
        raise HTTPException(404, "Review not found.")
    return review


@app.get('/api/pricing')
def review_prices(response:Response,provider:ProviderChoice=Query(default='openai'),principal:Principal=Depends(current_principal)):
    response.headers['Cache-Control']='no-store'
    from model_catalog import APPROVED
    from model_catalog_policy import static_exclusion
    entries=[]
    for model in APPROVED[provider]:
        if static_exclusion(provider,model):continue
        try:
            price=resolve_price(provider,model)
            entries.append(dict(status='verified',**price.snapshot()))
        except PricingError:entries.append(dict(model=model,status='unavailable'))
    return dict(currency='USD',estimate_kind='conservative_upper_bound_not_invoice',models=entries)
