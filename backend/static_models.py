"""Dedicated static-analysis storage; never links to or rewrites AI reviews."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from models import Base, uuid_column


class StaticAnalysisRun(Base):
    __tablename__ = 'static_analysis_runs'
    __table_args__ = (
        CheckConstraint('pr_number > 0', name='pr_number'),
        CheckConstraint("status IN ('completed', 'partial', 'unavailable')", name='status'),
        CheckConstraint("baseline_status IN ('available', 'unavailable')", name='baseline_status'),
        CheckConstraint("(baseline_status = 'available' AND baseline_sha IS NOT NULL) OR (baseline_status = 'unavailable' AND baseline_sha IS NULL)", name='baseline_identity'),
        CheckConstraint('length(head_sha) = 40 AND length(base_sha) = 40 AND (baseline_sha IS NULL OR length(baseline_sha) = 40)', name='revision_lengths'),
        CheckConstraint('length(rules_sha256) = 64', name='rules_hash'),
        CheckConstraint('changed_files >= 0 AND files_not_retrieved >= 0 AND files_not_retrieved <= changed_files', name='coverage'),
        CheckConstraint('duration_ms IS NULL OR duration_ms >= 0', name='duration'),
        CheckConstraint('started_at IS NULL OR completed_at IS NULL OR completed_at >= started_at', name='timestamps'),
        CheckConstraint('length(trim(pr_url)) > 0 AND length(trim(repository_owner)) > 0 AND length(trim(repository_name)) > 0 AND length(trim(head_repository)) > 0 AND length(trim(engine)) > 0 AND length(trim(engine_version)) > 0 AND length(trim(rules_version)) > 0', name='identity'),
        Index('ix_static_runs_repository_pr', 'repository_owner', 'repository_name', 'pr_number'),
        Index('ix_static_runs_created_id', 'created_at', 'id'),
        Index('ix_static_runs_user_created', 'user_id', 'created_at', 'id'),
    )
    id: Mapped[UUID] = uuid_column()
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'))
    pr_url: Mapped[str] = mapped_column(String(2048))
    repository_owner: Mapped[str] = mapped_column(String(100))
    repository_name: Mapped[str] = mapped_column(String(100))
    pr_number: Mapped[int] = mapped_column(Integer)
    head_repository: Mapped[str] = mapped_column(String(201))
    head_sha: Mapped[str] = mapped_column(String(40))
    base_sha: Mapped[str] = mapped_column(String(40))
    baseline_sha: Mapped[str | None] = mapped_column(String(40))
    baseline_status: Mapped[str] = mapped_column(String(20))
    engine: Mapped[str] = mapped_column(String(100))
    engine_version: Mapped[str] = mapped_column(String(100))
    rules_version: Mapped[str] = mapped_column(String(100))
    rules_sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), server_default=func.now())
    changed_files: Mapped[int] = mapped_column(Integer)
    files_not_retrieved: Mapped[int] = mapped_column(Integer)
    warnings: Mapped[list[str]] = mapped_column(JSON)
    disclaimer: Mapped[str] = mapped_column(Text)
    findings: Mapped[list['StaticFindingRecord']] = relationship(back_populates='run', cascade='all, delete-orphan', passive_deletes=True)
    files: Mapped[list['StaticAnalyzedFile']] = relationship(back_populates='run', cascade='all, delete-orphan', passive_deletes=True)


class StaticFindingRecord(Base):
    __tablename__ = 'static_findings'
    __table_args__ = (
        CheckConstraint("revision_side IN ('head', 'baseline')", name='revision_side'),
        CheckConstraint('length(analysis_revision) = 40', name='revision'),
        CheckConstraint("original_severity IS NULL OR original_severity IN ('INFO', 'WARNING', 'ERROR')", name='original_severity'),
        CheckConstraint("normalized_severity IS NULL OR normalized_severity IN ('Critical', 'High', 'Medium', 'Low')", name='normalized_severity'),
        CheckConstraint('start_line > 0 AND end_line >= start_line AND start_column > 0 AND end_column > 0', name='location'),
        CheckConstraint("coverage_status IN ('complete_file', 'parser_or_rule_errors')", name='coverage_status'),
        CheckConstraint("attribution = 'not_assessed'", name='attribution'),
        CheckConstraint('length(trim(file_path)) > 0 AND length(trim(rule_id)) > 0 AND length(trim(message)) > 0', name='content'),
        Index('ix_static_findings_run_side_severity', 'run_id', 'revision_side', 'normalized_severity'),
    )
    id: Mapped[UUID] = uuid_column()
    run_id: Mapped[UUID] = mapped_column(ForeignKey('static_analysis_runs.id', ondelete='CASCADE'))
    revision_side: Mapped[str] = mapped_column(String(10))
    analysis_revision: Mapped[str] = mapped_column(String(40))
    rule_id: Mapped[str] = mapped_column(String(200))
    file_path: Mapped[str] = mapped_column(Text)
    start_line: Mapped[int] = mapped_column(Integer)
    end_line: Mapped[int] = mapped_column(Integer)
    start_column: Mapped[int] = mapped_column(Integer)
    end_column: Mapped[int] = mapped_column(Integer)
    original_severity: Mapped[str | None] = mapped_column(String(20))
    normalized_severity: Mapped[str | None] = mapped_column(String(20))
    message: Mapped[str] = mapped_column(Text)
    coverage_status: Mapped[str] = mapped_column(String(30))
    attribution: Mapped[str] = mapped_column(String(20))
    run: Mapped[StaticAnalysisRun] = relationship(back_populates='findings')


class StaticAnalyzedFile(Base):
    __tablename__ = 'static_analyzed_files'
    __table_args__ = (
        CheckConstraint("revision_side IN ('head', 'baseline')", name='revision_side'),
        CheckConstraint('analysis_revision IS NULL OR length(analysis_revision) = 40', name='revision'),
        CheckConstraint("status IN ('analyzed', 'skipped', 'not_present', 'error')", name='status'),
        CheckConstraint('length(trim(file_path)) > 0', name='file_path'),
        CheckConstraint('content_sha256 IS NULL OR length(content_sha256) = 64', name='content_hash'),
        CheckConstraint("status != 'analyzed' OR (analysis_revision IS NOT NULL AND reason IS NULL)", name='analyzed_metadata'),
        Index('ix_static_files_run_side', 'run_id', 'revision_side'),
    )
    id: Mapped[UUID] = uuid_column()
    run_id: Mapped[UUID] = mapped_column(ForeignKey('static_analysis_runs.id', ondelete='CASCADE'))
    file_path: Mapped[str] = mapped_column(Text)
    previous_path: Mapped[str | None] = mapped_column(Text)
    change_status: Mapped[str] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(30))
    revision_side: Mapped[str] = mapped_column(String(10))
    analysis_revision: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(Text)
    content_sha256: Mapped[str | None] = mapped_column(String(64))
    run: Mapped[StaticAnalysisRun] = relationship(back_populates='files')
