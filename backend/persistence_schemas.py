"""Read-only history contracts, separate from the unchanged analysis response."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class StoredFinding(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    file_path: str
    severity: Literal["Critical", "High", "Medium", "Low"]
    category: Literal["Bug", "Security", "Performance", "Maintainability"]
    title: str
    explanation: str
    recommendation: str
    line_number: int | None


class StoredFile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    file_path: str
    analyzed: bool
    skip_reason: str | None


class ReviewSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    pr_url: str
    repository_owner: str
    repository_name: str
    pr_number: int
    provider: Literal["OpenAI", "Anthropic", "Claude", "Gemini"]
    model_identifier: str
    requested_model_identifier: str | None = None
    summary: str | None
    status: Literal["pending", "completed", "failed"]
    input_tokens: int | None
    output_tokens: int | None
    files_analyzed: int
    diff_characters_analyzed: int
    is_partial: bool
    created_at: datetime


class StoredReview(ReviewSummary):
    findings: list[StoredFinding]
    reviewed_files: list[StoredFile]
    disclaimer: str = "AI-generated recommendations. Developer verification is required; this is not a complete security audit."


class ReviewListItem(ReviewSummary):
    finding_count: int


class ReviewPage(BaseModel):
    items: list[ReviewListItem]
    total: int
    limit: int
    offset: int
