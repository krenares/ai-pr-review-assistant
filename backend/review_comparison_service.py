"""Compare stored reviews only; no provider, GitHub, pricing, or write operations."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import timezone
from uuid import UUID

from sqlalchemy.orm import Session

from comparison_schemas import (
    ComparisonCoverage, ComparisonQuery, ComparisonResponse, ComparisonReview,
    ComparisonUsage, Provider, ProviderComparison,
)
from database import session_scope
from models import Review
from persistence_schemas import StoredFile, StoredFinding
from review_repository import ReviewRepository

PROVIDERS: tuple[Provider, ...] = ('OpenAI', 'Anthropic', 'Gemini')
SEVERITIES = ('Critical', 'High', 'Medium', 'Low')


class ComparisonNotFoundError(Exception):
    pass


def comparison_review(review: Review) -> ComparisonReview:
    counts = {severity: 0 for severity in SEVERITIES}
    findings = sorted(review.findings, key=lambda item: (
        SEVERITIES.index(item.severity), item.file_path,
        item.line_number is None, item.line_number or 0, str(item.id),
    ))
    for finding in findings:
        counts[finding.severity] += 1
    files = sorted(review.reviewed_files, key=lambda item: (item.file_path, str(item.id)))
    usage_known = review.input_tokens is not None and review.output_tokens is not None
    created_at = review.created_at
    # The persistence contract is UTC; SQLite test rows lose timezone information.
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return ComparisonReview(
        review_id=review.id, created_at=created_at.astimezone(timezone.utc),
        model_identifier=review.model_identifier, requested_model_identifier=review.requested_model_identifier, stored_provider=review.provider,
        summary=review.summary, finding_count=len(findings), finding_counts_by_severity=counts,
        findings=[StoredFinding.model_validate(item) for item in findings],
        usage=ComparisonUsage(
            input_tokens=review.input_tokens, output_tokens=review.output_tokens,
            total_tokens=review.input_tokens + review.output_tokens if usage_known else None,
            total_tokens_source='derived_from_stored_input_output' if usage_known else 'unavailable',
        ),
        coverage=ComparisonCoverage(
            files_analyzed=review.files_analyzed, diff_characters_analyzed=review.diff_characters_analyzed,
            is_partial=review.is_partial, file_details_status='available' if files else 'not_recorded',
            reviewed_files=[StoredFile.model_validate(item) for item in files],
            analyzed_files=[item.file_path for item in files if item.analyzed] if files else None,
            skipped_files=[StoredFile.model_validate(item) for item in files if not item.analyzed] if files else None,
        ),
    )


def comparison_response(repository: str, pr_number: int, reviews: list[Review]) -> ComparisonResponse:
    """Shared presentation mapping, including explicit slots when all providers are missing."""
    selected = {'Anthropic' if review.provider == 'Claude' else review.provider: review for review in reviews}
    return ComparisonResponse(
        repository=repository, pr_number=pr_number,
        available_providers=[provider for provider in PROVIDERS if provider in selected],
        missing_providers=[provider for provider in PROVIDERS if provider not in selected],
        providers=[ProviderComparison(
            provider=provider, status='available' if provider in selected else 'missing',
            review=comparison_review(selected[provider]) if provider in selected else None,
        ) for provider in PROVIDERS],
    )


class ReviewComparisonService:
    def __init__(self, sessions: Callable[[], AbstractContextManager[Session]] = session_scope):
        self.sessions = sessions

    def compare(self, query: ComparisonQuery, *, user_id: UUID) -> ComparisonResponse:
        owner, repository = query.repository.split('/')
        with self.sessions() as session:
            reviews = ReviewRepository(session).latest_completed_for_pr(owner, repository, query.pr_number, user_id=user_id)
            if not reviews:
                raise ComparisonNotFoundError()
            return comparison_response(query.repository, query.pr_number, reviews)


def get_review_comparison_service() -> ReviewComparisonService:
    return ReviewComparisonService()
