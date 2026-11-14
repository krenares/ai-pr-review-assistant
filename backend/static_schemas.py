"""Static-only contracts; source text is deliberately absent from responses."""

from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field

Language = Literal['Python', 'JavaScript', 'TypeScript', 'Java', 'C#']


class StaticFinding(BaseModel):
    file_path: str
    rule_id: str
    severity: Literal['High', 'Medium', 'Low']
    original_severity: Literal['INFO', 'WARNING', 'ERROR'] | None = None
    message: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    start_column: int = Field(ge=1)
    end_column: int = Field(ge=1)
    analysis_revision: str
    coverage_status: Literal['complete_file', 'parser_or_rule_errors']
    attribution: Literal['not_assessed'] = 'not_assessed'


class StaticFileCoverage(BaseModel):
    file_path: str
    previous_path: str | None = None
    change_status: str
    language: Language | None
    revision_side: Literal['head', 'baseline']
    analysis_revision: str | None
    status: Literal['analyzed', 'skipped', 'not_present', 'error']
    reason: str | None = None
    content_sha256: str | None = None


class StaticAnalysisResponse(BaseModel):
    scan_id: UUID | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    repository: str
    pr_number: int
    head_repository: str
    head_sha: str
    base_sha: str
    baseline_sha: str | None
    baseline_status: Literal['available', 'unavailable']
    engine: Literal['Semgrep CE'] = 'Semgrep CE'
    engine_version: str
    rules_version: str
    rules_sha256: str
    status: Literal['completed', 'partial', 'unavailable']
    changed_files: int
    files_not_retrieved: int
    files: list[StaticFileCoverage]
    findings: list[StaticFinding]
    baseline_findings: list[StaticFinding]
    warnings: list[str]
    disclaimer: str = 'Rule-based recommendations require developer verification. No findings does not establish safety. Baseline findings are separate; new/existing issue attribution is not implemented.'
