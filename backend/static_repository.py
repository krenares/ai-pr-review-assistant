"""Static-only queries. Sessions and commits belong to the persistence service."""

from __future__ import annotations

from uuid import UUID
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from static_models import StaticAnalysisRun, StaticFindingRecord


class StaticAnalysisRepository:
    def __init__(self, session: Session):
        self.session = session

    def add(self, run: StaticAnalysisRun) -> StaticAnalysisRun:
        self.session.add(run)
        self.session.flush()
        return run

    # Every read is scoped to one owner; there is intentionally no unscoped variant.
    def get(self, run_id: UUID, *, user_id: UUID) -> StaticAnalysisRun | None:
        return self.session.scalar(select(StaticAnalysisRun).where(StaticAnalysisRun.id == run_id, StaticAnalysisRun.user_id == user_id)
            .options(selectinload(StaticAnalysisRun.findings), selectinload(StaticAnalysisRun.files)))

    def list(self, *, user_id: UUID, limit: int, offset: int) -> tuple[list[StaticAnalysisRun], int]:
        count = self.session.scalar(select(func.count()).select_from(StaticAnalysisRun).where(StaticAnalysisRun.user_id == user_id)) or 0
        records = list(self.session.scalars(select(StaticAnalysisRun).where(StaticAnalysisRun.user_id == user_id)
            .order_by(StaticAnalysisRun.created_at.desc(), StaticAnalysisRun.id.desc()).limit(limit).offset(offset)))
        return records, count

    def latest_completed_for_pr(self, owner: str, repository: str, pr_number: int, *, user_id: UUID) -> StaticAnalysisRun | None:
        return self.session.scalar(select(StaticAnalysisRun).where(
            StaticAnalysisRun.user_id == user_id,
            func.lower(StaticAnalysisRun.repository_owner) == owner.lower(),
            func.lower(StaticAnalysisRun.repository_name) == repository.lower(),
            StaticAnalysisRun.pr_number == pr_number, StaticAnalysisRun.status == 'completed',
        ).order_by(StaticAnalysisRun.created_at.desc(), StaticAnalysisRun.id.desc()).limit(1)
            .options(selectinload(StaticAnalysisRun.findings), selectinload(StaticAnalysisRun.files)))

    def finding_counts(self, ids: list[UUID]) -> dict[tuple[UUID, str], int]:
        if not ids: return {}
        return {(run_id, side): count for run_id, side, count in self.session.execute(
            select(StaticFindingRecord.run_id, StaticFindingRecord.revision_side, func.count())
            .where(StaticFindingRecord.run_id.in_(ids))
            .group_by(StaticFindingRecord.run_id, StaticFindingRecord.revision_side))}
