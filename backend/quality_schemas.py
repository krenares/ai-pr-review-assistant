"""Saved-result aggregation contracts; no scores, merged defects or inferred revisions."""

from typing import Literal
from pydantic import BaseModel, Field
from comparison_schemas import ComparisonResponse
from static_persistence_schemas import StoredStaticRun
from quality_metrics import QualityMetrics


class StaticAssessment(BaseModel):
    selection: Literal['latest_completed'] = 'latest_completed'
    status: Literal['available', 'missing']
    scan: StoredStaticRun | None


class QualityAssessmentResponse(BaseModel):
    repository: str
    pr_number: int
    status: Literal['available', 'empty']
    ai: ComparisonResponse
    static_analysis: StaticAssessment
    revision_alignment: Literal['unknown'] = 'unknown'
    historical_ai_revision: None = None
    quality_metrics: QualityMetrics | None = None
    limitations: list[str] = Field(default_factory=lambda: [
        'Historical AI review commit SHAs and input snapshots were not stored; their revisions are unknown.',
        'The selected static scan has its own head and baseline revisions; matching repository/PR does not establish matching revisions or coverage.',
        'Only completed records are selected. Newer partial or unavailable static runs remain accessible in scan history.',
        'Finding reports are kept separate by source and revision; they are not a unique-defect count or labeled evidence of agreement or accuracy.',
    ])
    disclaimer: str = 'Saved AI-generated and rule-based recommendations require developer verification. This assessment is not a quality score or a safety certification.'
