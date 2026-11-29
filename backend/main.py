from github_comment_routes import router as github_comment_router
from pathlib import Path
from typing import Annotated
from uuid import UUID

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Response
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

app = FastAPI()
app.include_router(github_comment_router)
analysis_guard = AnalysisGuard()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-GitHub-Comment-Confirmation"],
    expose_headers=["Location"],
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get('/api/analysis-readiness', response_model=AnalysisReadiness)
def get_analysis_readiness(response: Response) -> AnalysisReadiness:
    response.headers['Cache-Control'] = 'no-store'
    return analysis_readiness(analysis_guard)


@app.get('/api/dashboard', response_model=DashboardSummary)
def dashboard_summary(service: DashboardService = Depends(get_dashboard_service)) -> DashboardSummary:
    try:
        return service.summary()
    except (DatabaseError, ValidationError):
        raise HTTPException(503, 'Saved dashboard data is unavailable. Check FastAPI and PostgreSQL, then try again.') from None


@app.post("/api/pull-requests/fetch", response_model=PullRequestMetricsResponse | PullRequestResponse)
async def fetch_pull_request(request: FetchPullRequestRequest, include_metrics: bool = Query(default=False)) -> PullRequestResponse:
    try:
        settings = Settings.from_environment()
    except ValidationError:
        raise HTTPException(503, "Invalid GitHub timeout configuration on the server.") from None
    try:
        pr = await GitHubService(settings).fetch(request.url)
        return PullRequestMetricsResponse(**pr.model_dump(), change_metrics=change_metrics(pr=pr)) if include_metrics else pr
    except GitHubError as error:
        raise HTTPException(error.status_code, error.message) from None


@app.post('/api/static-analyses', response_model=SavedStaticAnalysisResponse)
async def analyze_static(request: FetchPullRequestRequest, response: Response,
    store: StaticPersistenceService = Depends(get_static_store)) -> StaticAnalysisResponse:
    scanned = False
    try:
        await run_in_threadpool(store.check_ready)
        result = await get_static_service().analyze(request.url)
        scanned = True
        scan_id = await run_in_threadpool(store.save, request.url, result)
        response.headers['Location'] = f'/api/static-analyses/{scan_id}'
        return result.model_copy(update={'scan_id': scan_id})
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
    store: StaticPersistenceService = Depends(get_static_store)) -> StaticRunPage:
    try:
        return store.list(limit=limit, offset=offset)
    except (DatabaseError, ValidationError):
        raise HTTPException(503, 'Static-analysis storage is unavailable.') from None


@app.get('/api/static-analyses/{scan_id}', response_model=StoredStaticRun)
def get_static_analysis(scan_id: UUID, store: StaticPersistenceService = Depends(get_static_store)) -> StoredStaticRun:
    try:
        result = store.get(scan_id)
    except (DatabaseError, ValidationError):
        raise HTTPException(503, 'Static-analysis storage is unavailable.') from None
    if result is None:
        raise HTTPException(404, 'Static analysis not found.')
    return result


@app.get('/api/models', response_model=ModelCatalogResponse)
async def available_models(provider: ProviderChoice = Query(default='openai'),
    catalog: ModelCatalog = Depends(get_model_catalog)) -> ModelCatalogResponse:
    return await catalog.get(provider)


@app.post("/api/reviews/analyze", response_model=SelectedReviewResponse, response_model_exclude_unset=True)
async def analyze_pull_request(
    request: SelectedReviewRequest,
    response: Response,
    store: ReviewPersistenceService = Depends(get_review_store),
    catalog: ModelCatalog = Depends(get_model_catalog),
) -> AnalysisResponse:
    acquired = False
    analysis_completed = False
    provider_name = {'openai': 'OpenAI', 'claude': 'Claude', 'gemini': 'Gemini'}[request.provider]
    try:
        if request.model is not None:
            validate_model_choice(request.provider, request.model)
        settings = (GeminiSettings.from_environment() if request.provider == 'gemini' else
                    ClaudeSettings.from_environment() if request.provider == 'claude' else ReviewSettings.from_environment())
        settings.require_enabled()
        selected_model = await catalog.resolve(request.provider, request.model, settings.model)
        settings = settings.model_copy(update={'model': selected_model})
        github_settings = Settings.from_environment()
        analysis_guard.acquire()
        acquired = True
        pr = await GitHubService(github_settings).fetch(request.url)
        prepare_input(pr, settings)
        if request.provider == 'gemini':
            await run_in_threadpool(store.check_ready, 'Gemini', require_model_identity=True)
            result = await GeminiReviewService(settings).analyze(pr)
        elif request.provider == 'claude':
            await run_in_threadpool(store.check_ready, 'Anthropic', require_model_identity=True)
            result = await ClaudeReviewService(settings).analyze(pr)
        else:
            await run_in_threadpool(store.check_ready, require_model_identity=True)
            result = await OpenAIReviewService(settings).analyze(pr)
        result = selected_response(result, selected_model, explicit=request.model is not None)
        analysis_completed = True
        if request.provider == 'gemini':
            review_id = await run_in_threadpool(store.save, request.url, pr, result, provider='Gemini', requested_model_identifier=selected_model)
        elif request.provider == 'claude':
            review_id = await run_in_threadpool(store.save, request.url, pr, result, provider='Anthropic', requested_model_identifier=selected_model)
        else:
            review_id = await run_in_threadpool(store.save, request.url, pr, result, requested_model_identifier=selected_model)
        response.headers["Location"] = f"/api/reviews/{review_id}"
        return result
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
) -> ReviewPage:
    try:
        return store.list(limit=limit, offset=offset)
    except DatabaseError:
        raise HTTPException(503, "Review storage is unavailable.") from None


@app.get('/api/reviews/comparison', response_model=ComparisonResponse)
def compare_reviews(
    query: Annotated[ComparisonQuery, Query()],
    service: ReviewComparisonService = Depends(get_review_comparison_service),
) -> ComparisonResponse:
    try:
        return service.compare(query)
    except ComparisonNotFoundError:
        raise HTTPException(404, 'No completed saved reviews were found for this pull request.') from None
    except DatabaseError:
        raise HTTPException(503, 'Review storage is unavailable.') from None


@app.get('/api/quality-assessment', response_model=QualityAssessmentResponse)
def quality_assessment(query: Annotated[ComparisonQuery, Query()],
    service: QualityAssessmentService = Depends(get_quality_service)) -> QualityAssessmentResponse:
    try:
        return service.assess(query)
    except (DatabaseError, ValidationError):
        raise HTTPException(503, 'Saved quality assessment is unavailable. Check local database availability.') from None


@app.get("/api/reviews/{review_id}", response_model=StoredReview)
def get_review(
    review_id: UUID,
    store: ReviewPersistenceService = Depends(get_review_store),
) -> StoredReview:
    try:
        review = store.get(review_id)
    except DatabaseError:
        raise HTTPException(503, "Review storage is unavailable.") from None
    if review is None:
        raise HTTPException(404, "Review not found.")
    return review
