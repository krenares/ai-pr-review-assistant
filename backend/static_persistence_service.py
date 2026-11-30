"""Atomic static-only writes and typed reads, separate from AI persistence."""

from collections.abc import Callable
from contextlib import AbstractContextManager
import re
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from database import DatabaseError, session_scope, verify_database_target
from schemas import parse_pull_request_url
from static_models import StaticAnalysisRun, StaticAnalyzedFile, StaticFindingRecord
from static_persistence_schemas import StaticRunListItem, StaticRunPage, StaticRunSummary, StoredStaticRun
from static_repository import StaticAnalysisRepository
from static_schemas import StaticAnalysisResponse

STATIC_REVISION = '0006_require_ownership'  # Ownership must be enforced before saving scans.
from schema_revisions import OWNERSHIP_ENFORCED


def stored_static_run(record: StaticAnalysisRun) -> StoredStaticRun:
    """Pure mapping shared by saved details and read-only assessment."""
    result = StoredStaticRun.model_validate(record)
    result.findings.sort(key=lambda item: (item.revision_side != 'head', item.file_path, item.start_line, item.start_column, item.rule_id, str(item.id)))
    result.files.sort(key=lambda item: (item.revision_side != 'head', item.file_path, str(item.id)))
    return result


class StaticPersistenceService:
    def __init__(self, sessions: Callable[[], AbstractContextManager[Session]] = session_scope):
        self.sessions = sessions

    def check_ready(self) -> None:
        with self.sessions() as session:
            verify_database_target(session.connection())
            version = session.execute(text('SELECT version_num FROM alembic_version')).scalar_one_or_none()
            if version not in OWNERSHIP_ENFORCED:
                raise DatabaseError('Static-analysis migration approval and application are required.')
            for model in (StaticAnalysisRun, StaticFindingRecord, StaticAnalyzedFile):
                session.execute(select(model).limit(0))

    def save(self, pr_url: str, result: StaticAnalysisResponse, *, user_id: UUID) -> UUID:
        owner, name, number = parse_pull_request_url(pr_url)
        if result.repository.lower() != f'{owner}/{name}'.lower() or result.pr_number != number:
            raise DatabaseError('Static-analysis identity did not match the requested pull request.')
        owner, name = result.repository.split('/')
        for sha in (result.head_sha, result.base_sha, result.baseline_sha):
            if sha is not None and not re.fullmatch('[0-9a-f]{40}', sha):
                raise DatabaseError('Static-analysis revision metadata is invalid.')
        if bool(result.baseline_sha) != (result.baseline_status == 'available'):
            raise DatabaseError('Static-analysis baseline metadata is inconsistent.')
        findings = []
        for side, items in (('head', result.findings), ('baseline', result.baseline_findings)):
            expected = result.head_sha if side == 'head' else result.baseline_sha
            for item in items:
                if expected is None or item.analysis_revision != expected:
                    raise DatabaseError('Static finding revision does not match its run.')
                values = item.model_dump(exclude={'severity'})
                findings.append(StaticFindingRecord(**values, normalized_severity=item.severity, revision_side=side))
        for item in result.files:
            expected = result.head_sha if item.revision_side == 'head' else result.baseline_sha
            if item.analysis_revision != expected:
                raise DatabaseError('Static file revision does not match its run.')
        run = StaticAnalysisRun(user_id=user_id,
            pr_url=f'https://github.com/{owner}/{name}/pull/{number}', repository_owner=owner, repository_name=name,
            pr_number=number, head_repository=result.head_repository, head_sha=result.head_sha, base_sha=result.base_sha,
            baseline_sha=result.baseline_sha, baseline_status=result.baseline_status,
            engine=result.engine, engine_version=result.engine_version, rules_version=result.rules_version,
            rules_sha256=result.rules_sha256, status=result.status, duration_ms=result.duration_ms,
            started_at=result.started_at, completed_at=result.completed_at,
            changed_files=result.changed_files, files_not_retrieved=result.files_not_retrieved,
            warnings=list(result.warnings), disclaimer=result.disclaimer,
            findings=findings, files=[StaticAnalyzedFile(**item.model_dump()) for item in result.files],
        )
        with self.sessions() as session:
            StaticAnalysisRepository(session).add(run)
            run_id = run.id
            session.commit()
        return run_id

    def get(self, run_id: UUID, *, user_id: UUID) -> StoredStaticRun | None:
        with self.sessions() as session:
            record = StaticAnalysisRepository(session).get(run_id, user_id=user_id)
            if record is None: return None
            return stored_static_run(record)

    def list(self, *, user_id: UUID, limit: int = 20, offset: int = 0) -> StaticRunPage:
        if not 1 <= limit <= 100 or not 0 <= offset <= 100000:
            raise ValueError('Use limit 1–100 and offset 0–100000.')
        with self.sessions() as session:
            repository = StaticAnalysisRepository(session)
            records, total = repository.list(user_id=user_id, limit=limit, offset=offset)
            counts = repository.finding_counts([r.id for r in records])
            return StaticRunPage(items=[StaticRunListItem(**StaticRunSummary.model_validate(r).model_dump(),
                finding_count=counts.get((r.id, 'head'), 0), baseline_finding_count=counts.get((r.id, 'baseline'), 0))
                for r in records], total=total, limit=limit, offset=offset)


def get_static_store() -> StaticPersistenceService:
    return StaticPersistenceService()
