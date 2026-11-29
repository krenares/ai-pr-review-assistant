"""Aggregate existing saved reviews with SELECTs only. No upstream integrations."""
from collections.abc import Callable
from contextlib import AbstractContextManager
from uuid import UUID
from sqlalchemy.orm import Session
from database import session_scope
from dashboard_schemas import DashboardSummary, ProviderReviewCount
from persistence_schemas import ReviewListItem, ReviewSummary
from review_repository import ReviewRepository


class DashboardService:
    def __init__(self, sessions: Callable[[], AbstractContextManager[Session]] = session_scope):
        self.sessions = sessions

    def summary(self, *, user_id: UUID) -> DashboardSummary:
        with self.sessions() as session:
            repository = ReviewRepository(session)
            reviews, findings, providers = repository.dashboard_totals(user_id=user_id)
            recent, _ = repository.list(user_id=user_id, limit=5, offset=0)
            counts = repository.finding_counts([review.id for review in recent])
            return DashboardSummary(
                total_saved_reviews=reviews, total_saved_ai_findings=findings,
                reviews_by_provider=[ProviderReviewCount(provider=provider, saved_reviews=count)
                                     for provider, count in providers.items()],
                recent_reviews=[ReviewListItem(**ReviewSummary.model_validate(review).model_dump(),
                    finding_count=counts[review.id]) for review in recent],
            )


def get_dashboard_service() -> DashboardService:
    return DashboardService()
