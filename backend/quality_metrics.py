"""Deterministic descriptions of existing evidence, not calibrated predictions."""
from typing import Literal
from pydantic import BaseModel, Field
from schemas import PullRequestResponse
from comparison_schemas import ComparisonResponse
from static_persistence_schemas import StoredStaticRun

SEVERITIES = ('Critical', 'High', 'Medium', 'Low')
CATEGORIES = ('Bug', 'Security', 'Performance', 'Maintainability')


class ChangeMetrics(BaseModel):
    source: Literal['github_pr_metadata', 'saved_static_snapshot', 'not_stored']
    revision: str | None = None
    changed_files: int | None = Field(default=None, ge=0)
    additions: int | None = Field(default=None, ge=0)
    deletions: int | None = Field(default=None, ge=0)
    changed_lines: int | None = Field(default=None, ge=0)
    patch_coverage: Literal['complete', 'incomplete', 'unknown'] = 'unknown'
    note: str


class SourceMetrics(BaseModel):
    source: Literal['OpenAI', 'Anthropic', 'Gemini', 'Semgrep']
    record_id: str | None
    revision_side: Literal['ai_unknown', 'head', 'baseline']
    status: Literal['available', 'missing']
    finding_reports: int | None
    by_severity: dict[str, int] | None
    by_category: dict[str, int] | None
    coverage: Literal['reported_scope', 'incomplete', 'unknown', 'missing']


class QualityMetrics(BaseModel):
    policy: Literal['reported-severity-v1'] = 'reported-severity-v1'
    change: ChangeMetrics
    sources: list[SourceMetrics]
    review_priority: Literal['Critical', 'High', 'Medium', 'Low', 'no_reported_findings', 'unknown']
    missing_sources: list[str]
    limited_sources: list[str]
    revision_alignment: Literal['unknown'] = 'unknown'
    methodology: str = ('Review priority is the highest reported AI or Semgrep head severity; baseline findings are excluded. '
        'Duplicate reports remain counted per source but cannot increase priority beyond that severity. '
        'No reports means no reported findings in the supplied scope, never safety. Missing data remains unknown. '
        'This is not a calibrated defect prediction, security score, agreement measure or unique-defect count.')


class PullRequestMetricsResponse(PullRequestResponse):
    change_metrics: ChangeMetrics


def change_metrics(pr: PullRequestResponse | None = None, scan: StoredStaticRun | None = None) -> ChangeMetrics:
    if pr is not None:
        incomplete = pr.incomplete or pr.files_omitted > 0 or len(pr.files) != pr.changed_files or bool(pr.warnings) or any(
            f.patch_status != 'available' or f.patch is None for f in pr.files)
        return ChangeMetrics(source='github_pr_metadata', changed_files=pr.changed_files,
            additions=pr.additions, deletions=pr.deletions, changed_lines=pr.additions+pr.deletions,
            patch_coverage='incomplete' if incomplete else 'complete',
            note='GitHub-reported totals, not sums of retrieved patches. Added + removed lines measures churn, not unique lines, complexity or defect probability. PR revision is not captured by this retrieval contract.')
    return ChangeMetrics(source='saved_static_snapshot' if scan else 'not_stored',
        changed_files=scan.changed_files if scan else None, revision=scan.head_sha if scan else None,
        note='Historical AI reviews do not store PR churn totals. Only the saved static snapshot file total is available when present; additions, deletions and changed lines are not stored. No live GitHub retrieval was performed.')


def breakdown(findings, attribute, keys):
    counts = dict.fromkeys(keys, 0)
    for finding in findings:
        value = getattr(finding, attribute)
        counts[value if value in counts else 'Unknown'] = counts.get(value if value in counts else 'Unknown', 0)+1
    return counts


def quality_metrics(ai: ComparisonResponse, scan: StoredStaticRun | None) -> QualityMetrics:
    sources = []
    for slot in ai.providers:
        r = slot.review
        coverage = ('missing' if r is None else 'incomplete' if r.coverage.is_partial else
                    'unknown' if r.coverage.file_details_status == 'not_recorded' else 'reported_scope')
        sources.append(SourceMetrics(source=slot.provider, record_id=str(r.review_id) if r else None,
            revision_side='ai_unknown', status=slot.status,
            finding_reports=r.finding_count if r else None,
            by_severity=r.finding_counts_by_severity if r else None,
            by_category=breakdown(r.findings, 'category', CATEGORIES) if r else None, coverage=coverage))
    for side in ('head', 'baseline'):
        available = scan is not None and (side == 'head' or scan.baseline_status == 'available')
        findings = [f for f in scan.findings if f.revision_side == side] if available else []
        files = [f for f in scan.files if f.revision_side == side] if available else []
        coverage = ('missing' if not available else 'incomplete' if scan.status != 'completed' or scan.files_not_retrieved or scan.warnings or any(
            f.status in {'skipped', 'error'} for f in files) or any(f.coverage_status != 'complete_file' for f in findings)
            else 'unknown' if not files else 'reported_scope')
        sources.append(SourceMetrics(source='Semgrep', record_id=str(scan.id) if scan else None,
            revision_side=side, status='available' if available else 'missing',
            finding_reports=len(findings) if available else None,
            by_severity=breakdown(findings, 'normalized_severity', SEVERITIES) if available else None,
            by_category=None, coverage=coverage))
    current = [s for s in sources if s.revision_side != 'baseline']
    highest = next((severity for severity in SEVERITIES if any((s.by_severity or {}).get(severity, 0) for s in current)), None)
    unknown_severity = any((s.by_severity or {}).get('Unknown', 0) for s in current)
    priority = ('unknown' if unknown_severity else highest) or ('unknown' if any(s.status == 'missing' or s.coverage != 'reported_scope' for s in current) else 'no_reported_findings')
    label = lambda s: s.source if s.revision_side == 'ai_unknown' else f'Semgrep {s.revision_side}'
    return QualityMetrics(change=change_metrics(scan=scan), sources=sources, review_priority=priority,
        missing_sources=[label(s) for s in sources if s.status == 'missing'],
        limited_sources=[label(s) for s in sources if s.coverage in {'incomplete', 'unknown'}])
