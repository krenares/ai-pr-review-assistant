"""Validated query and read-only comparison contracts for persisted reviews."""

from datetime import datetime
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from persistence_schemas import StoredFile, StoredFinding

Provider = Literal['OpenAI', 'Anthropic', 'Gemini']
Severity = Literal['Critical', 'High', 'Medium', 'Low']


class ComparisonQuery(BaseModel):
    model_config = ConfigDict(extra='forbid')

    repository: str = Field(min_length=3, max_length=201)
    pr_number: int = Field(gt=0, le=2147483647)

    @field_validator('repository')
    @classmethod
    def normalize_repository(cls, value: str) -> str:
        match = re.fullmatch(r'([A-Za-z0-9-]{1,100})/([A-Za-z0-9_.-]{1,100})', value)
        if not match or match[2] in {'.', '..'}:
            raise ValueError('Use a repository identity in owner/repository format.')
        return value.lower()

    @field_validator('pr_number', mode='before')
    @classmethod
    def validate_pr_number(cls, value):
        if isinstance(value, str) and not re.fullmatch(r'[1-9][0-9]*', value):
            raise ValueError('Use a positive integer pull request number.')
        return value


class ComparisonUsage(BaseModel):
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    total_tokens_source: Literal['derived_from_stored_input_output', 'unavailable']
    thinking_tokens: None = None
    thinking_tokens_status: Literal['not_stored'] = 'not_stored'


class ComparisonCoverage(BaseModel):
    files_analyzed: int
    diff_characters_analyzed: int
    is_partial: bool
    file_details_status: Literal['available', 'not_recorded']
    reviewed_files: list[StoredFile]
    analyzed_files: list[str] | None
    skipped_files: list[StoredFile] | None
    total_pr_files: None = None
    files_not_retrieved: None = None
    coverage_percentage: None = None


class ComparisonReview(BaseModel):
    review_id: UUID
    created_at: datetime
    model_identifier: str
    requested_model_identifier: str | None = None
    stored_provider: Literal['OpenAI', 'Anthropic', 'Claude', 'Gemini']
    status: Literal['completed'] = 'completed'
    summary: str | None
    finding_count: int
    finding_counts_by_severity: dict[Severity, int]
    findings: list[StoredFinding]
    usage: ComparisonUsage
    estimated_cost_usd: None = None
    cost_status: Literal['not_stored'] = 'not_stored'
    coverage: ComparisonCoverage


class ProviderComparison(BaseModel):
    provider: Provider
    status: Literal['available', 'missing']
    review: ComparisonReview | None


class ComparisonResponse(BaseModel):
    repository: str
    pr_number: int
    selection: Literal['latest_completed_per_provider'] = 'latest_completed_per_provider'
    available_providers: list[Provider]
    missing_providers: list[Provider]
    providers: list[ProviderComparison]
    limitations: list[str] = Field(default_factory=lambda: [
        'Commit SHAs and diff snapshots are not stored; reviews of this PR may cover different revisions and scopes.',
        'Thinking-token breakdowns and monetary cost estimates are not stored.',
        'Original PR file totals, omitted-file counts, coverage percentages, and full original warnings are not stored.',
    ])
    disclaimer: str = 'AI-generated recommendations require developer verification. Finding counts alone do not measure review quality.'
