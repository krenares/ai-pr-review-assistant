from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError

from github_service import GitHubError, GitHubService, Settings
from schemas import FetchPullRequestRequest, PullRequestResponse

app = FastAPI()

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
