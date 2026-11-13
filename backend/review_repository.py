"""SQL queries only; the caller owns the session and transaction."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from models import Finding, Review


class ReviewRepository:
    def __init__(self, session: Session):
        self.session = session

    def add(self, review: Review) -> Review:
        self.session.add(review)
        self.session.flush()
        return review

    def get(self, review_id: UUID) -> Review | None:
        return self.session.scalar(
            select(Review).where(Review.id == review_id).options(
                selectinload(Review.findings), selectinload(Review.reviewed_files),
            )
        )

    def list(self, *, limit: int, offset: int) -> tuple[list[Review], int]:
        total = self.session.scalar(select(func.count()).select_from(Review))
        reviews = list(self.session.scalars(
            select(Review).order_by(Review.created_at.desc(), Review.id.desc())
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
