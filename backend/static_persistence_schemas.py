"""Static history read contracts; unavailable original metadata stays nullable."""

from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

from static_schemas import StaticAnalysisResponse


class SavedStaticAnalysisResponse(StaticAnalysisResponse):
    scan_id: UUID


class StaticRunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    pr_url: str
    repository_owner: str
    repository_name: str
    pr_number: int
    head_repository: str
    head_sha: str
    base_sha: str
    baseline_sha: str | None
    baseline_status: Literal['available', 'unavailable']
    engine: str
    engine_version: str
    rules_version: str
    rules_sha256: str
    status: Literal['completed', 'partial', 'unavailable']
    duration_ms: int | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    changed_files: int
    files_not_retrieved: int

    @field_validator('started_at', 'completed_at', 'created_at')
    @classmethod
    def utc(cls, value: datetime | None):
        # PostgreSQL stores timezone-aware UTC; SQLite tests drop timezone offsets.
        return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


class StaticRunListItem(StaticRunSummary):
    finding_count: int  # head only, never combines revisions silently
    baseline_finding_count: int


class StoredStaticFinding(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    revision_side: Literal['head', 'baseline']
    analysis_revision: str
    rule_id: str
    file_path: str
    start_line: int
    end_line: int
    start_column: int
    end_column: int
    original_severity: Literal['INFO', 'WARNING', 'ERROR'] | None
    normalized_severity: Literal['Critical', 'High', 'Medium', 'Low'] | None
    message: str
    coverage_status: Literal['complete_file', 'parser_or_rule_errors']
    attribution: Literal['not_assessed']


class StoredStaticFile(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    file_path: str
    previous_path: str | None
    change_status: str
    language: str | None
    revision_side: Literal['head', 'baseline']
    analysis_revision: str | None
    status: Literal['analyzed', 'skipped', 'not_present', 'error']
    reason: str | None
    content_sha256: str | None


class StoredStaticRun(StaticRunSummary):
    warnings: list[str]
    disclaimer: str
    findings: list[StoredStaticFinding]
    files: list[StoredStaticFile]


class StaticRunPage(BaseModel):
    items: list[StaticRunListItem]
    total: int
    limit: int
    offset: int
