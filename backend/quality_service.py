"""Read saved AI/static results through existing repositories in one session."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from sqlalchemy.orm import Session

from comparison_schemas import ComparisonQuery
from database import session_scope
from quality_schemas import QualityAssessmentResponse, StaticAssessment
from review_comparison_service import comparison_response
from review_repository import ReviewRepository
from static_repository import StaticAnalysisRepository
from static_persistence_service import stored_static_run


class QualityAssessmentService:
    def __init__(self, sessions: Callable[[], AbstractContextManager[Session]] = session_scope):
        self.sessions = sessions

    def assess(self, query: ComparisonQuery) -> QualityAssessmentResponse:
        owner, repository = query.repository.split('/')
        with self.sessions() as session:
            reviews = ReviewRepository(session).latest_completed_for_pr(owner, repository, query.pr_number)
            scan = StaticAnalysisRepository(session).latest_completed_for_pr(owner, repository, query.pr_number)
            return QualityAssessmentResponse(repository=query.repository, pr_number=query.pr_number,
                status='available' if reviews or scan is not None else 'empty',
                ai=comparison_response(query.repository, query.pr_number, reviews),
                static_analysis=StaticAssessment(status='available' if scan is not None else 'missing',
                    scan=stored_static_run(scan) if scan is not None else None))


def get_quality_service() -> QualityAssessmentService:
    return QualityAssessmentService()
