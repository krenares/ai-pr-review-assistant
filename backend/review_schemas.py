"""Structured provider output and the application's review API contract."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from schemas import FetchPullRequestRequest


class AnalyzeReviewRequest(FetchPullRequestRequest):
    provider: Literal['openai', 'claude', 'gemini'] = 'openai'


class ReviewFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_path: str = Field(min_length=1, max_length=512)
    severity: Literal["Critical", "High", "Medium", "Low"]
    category: Literal["Bug", "Security", "Performance", "Maintainability"]
    title: str = Field(min_length=1, max_length=160)
    explanation: str = Field(min_length=1, max_length=2000)
    recommended_fix: str = Field(min_length=1, max_length=2000)
    # One-based position in the supplied unified diff, NOT a source-file line.
    diff_line: int | None = Field(ge=1)


class ModelReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1, max_length=4000)
    findings: list[ReviewFinding] = Field(max_length=20)


class SkippedFile(BaseModel):
    file_path: str
    reason: str


class ReviewCoverage(BaseModel):
    total_files: int
    analyzed_files: list[str]
    skipped_files: list[SkippedFile]
    files_not_retrieved: int
    diff_characters: int
    partial: bool
    warnings: list[str]


class TokenUsage(BaseModel):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)


class AnalysisResponse(BaseModel):
    repository: str
    number: int
    summary: str
    findings: list[ReviewFinding]
    model: str
    usage: TokenUsage | None
    coverage: ReviewCoverage
    disclaimer: str = "AI-generated recommendations. Developer verification is required; this is not a complete security audit."
