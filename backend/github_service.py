"""Bounded, public-only GitHub REST retrieval. Never request submitted URLs."""

import os
from typing import Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from schemas import ChangedFile, PullRequestResponse, parse_pull_request_url

MAX_FILES = 200
PAGE_SIZE = 100
MAX_PATCH_CHARACTERS = 20_000
MAX_TOTAL_PATCH_CHARACTERS = 200_000


class GitHubError(Exception):
    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        self.message = message
        super().__init__(message)


class Settings(BaseModel):
    timeout_seconds: float = Field(default=10, gt=0, le=30, allow_inf_nan=False)
    token: str | None = Field(default=None, repr=False, exclude=True)

    @classmethod
    def from_environment(cls) -> "Settings":
        return cls(
            timeout_seconds=os.getenv("GITHUB_REQUEST_TIMEOUT_SECONDS", "10"),
            token=os.getenv("GITHUB_TOKEN") or None,
        )


# Validate upstream data before mapping it into our smaller public contract.
class Repository(BaseModel):
    private: bool


class Branch(BaseModel):
    ref: str


class BaseBranch(Branch):
    repo: Repository


class Author(BaseModel):
    login: str


class GitHubPullRequest(BaseModel):
    number: int
    title: str
    body: str | None
    user: Author | None
    state: Literal["open", "closed"]
    head: Branch
    base: BaseBranch
    changed_files: int = Field(ge=0)
    additions: int = Field(ge=0)
    deletions: int = Field(ge=0)


class GitHubFile(BaseModel):
    filename: str
    status: str
    additions: int = Field(ge=0)
    deletions: int = Field(ge=0)
    patch: str | None = None


class GitHubService:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self.transport = transport

    async def _get(self, client: httpx.AsyncClient, path: str, **params: int) -> object:
        try:
            response = await client.get(path, params=params)
        except httpx.TimeoutException:
            raise GitHubError(504, "GitHub timed out. Please try again.") from None
        except httpx.RequestError:
            raise GitHubError(502, "Could not reach GitHub. Please try again.") from None

        status = response.status_code
        if status == 404:
            raise GitHubError(404, "Public pull request not found. Check the repository and PR number.")
        if status == 429 or (status == 403 and (
            response.headers.get("x-ratelimit-remaining") == "0"
            or "retry-after" in response.headers
            or "rate limit" in response.text.lower()
        )):
            raise GitHubError(429, "GitHub rate limit reached. Wait before trying again; an optional server-side token may increase the limit.")
        if status == 401:
            raise GitHubError(502, "GitHub rejected the server authentication configuration.")
        if status == 403:
            raise GitHubError(403, "GitHub denied access to this public pull request.")
        if status != 200:
            raise GitHubError(502, "GitHub returned an unexpected response. Please try again.")
        try:
            return response.json()
        except ValueError:
            raise GitHubError(502, "GitHub returned invalid data. Please try again.") from None

    async def fetch(self, url: str) -> PullRequestResponse:
        owner, repo, number = parse_pull_request_url(url)
        path = f"/repos/{owner}/{repo}/pulls/{number}"
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ai-pr-review-assistant",
        }
        if self.settings.token:
            headers["Authorization"] = f"Bearer {self.settings.token}"

        # Fixed hostname, reconstructed paths, no redirects, no ambient proxy auth.
        async with httpx.AsyncClient(
            base_url="https://api.github.com",
            headers=headers,
            timeout=self.settings.timeout_seconds,
            follow_redirects=False,
            trust_env=False,
            transport=self.transport,
        ) as client:
            try:
                pr = GitHubPullRequest.model_validate(await self._get(client, path))
            except ValidationError:
                raise GitHubError(502, "GitHub returned incomplete pull request metadata.") from None
            if pr.base.repo.private:
                raise GitHubError(403, "Only public repositories are supported.")

            files: list[ChangedFile] = []
            warnings: list[str] = []
            remaining_patch_characters = MAX_TOTAL_PATCH_CHARACTERS
            seen: set[str] = set()
            for page in range(1, MAX_FILES // PAGE_SIZE + 1):
                if len(files) >= pr.changed_files:
                    break
                try:
                    data = await self._get(client, f"{path}/files", per_page=PAGE_SIZE, page=page)
                    if not isinstance(data, list) or len(data) > PAGE_SIZE:
                        raise ValueError("Invalid files page")
                    batch = [GitHubFile.model_validate(item) for item in data]
                except (GitHubError, ValidationError, ValueError) as error:
                    message = error.message if isinstance(error, GitHubError) else "GitHub returned invalid changed-file data."
                    warnings.append(f"File retrieval stopped: {message}")
                    break

                for item in batch:
                    if item.filename in seen:
                        warnings.append("GitHub returned duplicate files; the pull request may have changed during retrieval.")
                        continue
                    seen.add(item.filename)
                    patch = item.patch
                    patch_status = "available"
                    if not patch:
                        patch = None
                        patch_status = "unavailable"
                    elif remaining_patch_characters == 0:
                        patch = None
                        patch_status = "omitted"
                    else:
                        limit = min(MAX_PATCH_CHARACTERS, remaining_patch_characters)
                        if len(patch) > limit:
                            patch = patch[:limit]
                            patch_status = "truncated"
                        remaining_patch_characters -= len(patch)
                    files.append(ChangedFile(
                        filename=item.filename, status=item.status,
                        additions=item.additions, deletions=item.deletions,
                        patch=patch, patch_status=patch_status,
                    ))
                if len(batch) < PAGE_SIZE:
                    break

        files_omitted = max(0, pr.changed_files - len(files))
        if files_omitted:
            warnings.append(f"{files_omitted} file(s) were not returned. The MVP retrieves at most {MAX_FILES} files; GitHub may also return an incomplete list.")
        if any(file.patch_status == "unavailable" for file in files):
            warnings.append("GitHub did not provide some patches (for example, binary or large files). GitHub-provided patches may themselves be incomplete.")
        if any(file.patch_status in {"truncated", "omitted"} for file in files):
            warnings.append(f"Some patches were truncated or omitted: limits are {MAX_PATCH_CHARACTERS:,} characters per file and {MAX_TOTAL_PATCH_CHARACTERS:,} characters total.")
        return PullRequestResponse(
            repository=f"{owner}/{repo}", number=pr.number, title=pr.title,
            description=pr.body, author=pr.user.login if pr.user else "[deleted]",
            state=pr.state, source_branch=pr.head.ref, target_branch=pr.base.ref,
            changed_files=pr.changed_files, additions=pr.additions, deletions=pr.deletions,
            files=files, files_omitted=files_omitted,
            incomplete=bool(warnings), warnings=warnings,
        )
