"""SQL queries only; the caller owns the session and transaction."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import case, func, select, text
from sqlalchemy.orm import Session, selectinload, undefer

from models import Finding, Review
from database import DatabaseError


class ReviewRepository:
    def __init__(self, session: Session):
        self.session = session

    def model_identity_options(self):
        # A read-only schema check supports pre-migration history without inventing requests.
        if self.session.get_bind().dialect.name == 'sqlite':
            query = "SELECT name FROM pragma_table_info('reviews') WHERE name = 'requested_model_identifier'"
        else:
            query = "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'reviews' AND column_name = 'requested_model_identifier'"
        exists = self.session.execute(text(query)).scalar_one_or_none()
        return [undefer(Review.requested_model_value)] if exists else []

    def add(self, review: Review) -> Review:
        self.session.add(review)
        self.session.flush()
        return review

    # Every read is scoped to one owner; there is intentionally no unscoped variant.
    def get(self, review_id: UUID, *, user_id: UUID) -> Review | None:
        return self.session.scalar(
            select(Review).where(Review.id == review_id, Review.user_id == user_id).options(*self.model_identity_options(),
                selectinload(Review.findings), selectinload(Review.reviewed_files),
            )
        )

    def list(self, *, user_id: UUID, limit: int, offset: int) -> tuple[list[Review], int]:
        total = self.session.scalar(select(func.count()).select_from(Review).where(Review.user_id == user_id))
        reviews = list(self.session.scalars(
            select(Review).where(Review.user_id == user_id).options(*self.model_identity_options()).order_by(Review.created_at.desc(), Review.id.desc())
            .limit(limit).offset(offset)
        ))
        return reviews, total or 0

    def finding_counts(self, review_ids: list[UUID]) -> dict[UUID, int]:
        if not review_ids:
            return {}
        counts = dict(self.session.execute(
            select(Finding.review_id, func.count()).where(Finding.review_id.in_(review_ids))
            .group_by(Finding.review_id)
        ).all())
        return {review_id: counts.get(review_id, 0) for review_id in review_ids}

    def latest_completed_for_pr(self, owner: str, repository: str, pr_number: int, *, user_id: UUID) -> list[Review]:
        """At most three parents; filter owner and identity before ranking canonical providers."""
        provider = case((Review.provider == 'Claude', 'Anthropic'), else_=Review.provider)
        ranked = select(
            Review.id.label('review_id'),
            func.row_number().over(partition_by=provider,
                                   order_by=(Review.created_at.desc(), Review.id.desc())).label('position'),
        ).where(
            Review.user_id == user_id,
            func.lower(Review.repository_owner) == owner.lower(),
            func.lower(Review.repository_name) == repository.lower(),
            Review.pr_number == pr_number,
            Review.status == 'completed',
            Review.provider.in_(['OpenAI', 'Anthropic', 'Claude', 'Gemini']),
        ).subquery()
        return list(self.session.scalars(
            select(Review).join(ranked, Review.id == ranked.c.review_id).where(ranked.c.position == 1)
            .options(*self.model_identity_options(), selectinload(Review.findings), selectinload(Review.reviewed_files))
        ))

    def dashboard_totals(self, *, user_id: UUID) -> tuple[int, int, dict[str, int]]:
        """All saved statuses/runs; group child findings first to avoid join inflation."""
        provider = case((Review.provider == 'Claude', 'Anthropic'), else_=Review.provider)
        finding_counts = select(Finding.review_id, func.count().label('count')).group_by(Finding.review_id).subquery()
        rows = self.session.execute(select(provider, func.count(Review.id),
            func.coalesce(func.sum(finding_counts.c.count), 0)).select_from(Review)
            .outerjoin(finding_counts, Review.id == finding_counts.c.review_id).where(Review.user_id == user_id)
            .group_by(provider)).all()
        providers = {'OpenAI': 0, 'Anthropic': 0, 'Gemini': 0}
        total_reviews = total_findings = 0
        for name, reviews, findings in rows:
            if name not in providers:
                raise DatabaseError('Saved review provider metadata is unavailable.')
            providers[name] = int(reviews)
            total_reviews += int(reviews)
            total_findings += int(findings)
        return total_reviews, total_findings, providers
