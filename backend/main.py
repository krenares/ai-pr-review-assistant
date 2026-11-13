from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError

from github_service import GitHubError, GitHubService, Settings
from schemas import FetchPullRequestRequest, PullRequestResponse
from openai_review_service import AnalysisError, AnalysisGuard, OpenAIReviewService, ReviewSettings
from review_schemas import AnalysisResponse

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

app = FastAPI()
analysis_guard = AnalysisGuard()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/pull-requests/fetch", response_model=PullRequestResponse)
async def fetch_pull_request(request: FetchPullRequestRequest) -> PullRequestResponse:
    try:
        settings = Settings.from_environment()
    except ValidationError:
        raise HTTPException(503, "Invalid GitHub timeout configuration on the server.") from None
    try:
        return await GitHubService(settings).fetch(request.url)
    except GitHubError as error:
        raise HTTPException(error.status_code, error.message) from None


@app.post("/api/reviews/analyze", response_model=AnalysisResponse)
async def analyze_pull_request(request: FetchPullRequestRequest) -> AnalysisResponse:
    acquired = False
    try:
        settings = ReviewSettings.from_environment()
        settings.require_enabled()
        github_settings = Settings.from_environment()
        analysis_guard.acquire()
        acquired = True
        pr = await GitHubService(github_settings).fetch(request.url)
        return await OpenAIReviewService(settings).analyze(pr)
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
