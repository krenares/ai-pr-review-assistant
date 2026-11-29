"""Persistence models, independent of GitHub/OpenAI transport schemas."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, MetaData,
    String, Text, UniqueConstraint, Uuid, func, text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "pk": "pk_%(table_name)s", "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "ix": "ix_%(table_name)s_%(column_0_name)s", "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
    })


def uuid_column():
    return mapped_column(Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        CheckConstraint("provider IN ('OpenAI', 'Anthropic', 'Claude', 'Gemini')", name="provider"),
        CheckConstraint("status IN ('pending', 'completed', 'failed')", name="status"),
        CheckConstraint("pr_number > 0", name="pr_number"),
        CheckConstraint("input_tokens IS NULL OR input_tokens >= 0", name="input_tokens"),
        CheckConstraint("output_tokens IS NULL OR output_tokens >= 0", name="output_tokens"),
        CheckConstraint("files_analyzed >= 0 AND diff_characters_analyzed >= 0", name="coverage"),
        CheckConstraint("length(trim(pr_url)) > 0 AND length(trim(repository_owner)) > 0 AND length(trim(repository_name)) > 0 AND length(trim(model_identifier)) > 0", name="identity"),
        CheckConstraint("status != 'completed' OR (summary IS NOT NULL AND length(trim(summary)) > 0)", name="completed_summary"),
        Index("ix_reviews_repository_pr", "repository_owner", "repository_name", "pr_number"),
        Index("ix_reviews_created_at", "created_at"),
        Index("ix_reviews_user_created", "user_id", "created_at", "id"),
    )

    id: Mapped[UUID] = uuid_column()
    # Every review belongs to exactly one account; users are deactivated, never deleted.
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    pr_url: Mapped[str] = mapped_column(String(2048))
    repository_owner: Mapped[str] = mapped_column(String(100))
    repository_name: Mapped[str] = mapped_column(String(100))
    pr_number: Mapped[int] = mapped_column(Integer)
    provider: Mapped[str] = mapped_column(String(20))
    model_identifier: Mapped[str] = mapped_column(String(100))
    # Deferred so existing databases remain readable before the additive migration.
    requested_model_value: Mapped[str | None] = mapped_column('requested_model_identifier', String(100), nullable=True, deferred=True)

    @property
    def requested_model_identifier(self) -> str | None:
        # Never trigger a lazy SELECT for a column absent on historical schemas.
        return self.__dict__.get('requested_model_value')

    summary: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    files_analyzed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    diff_characters_analyzed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    is_partial: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), server_default=func.now())

    findings: Mapped[list["Finding"]] = relationship(back_populates="review", cascade="all, delete-orphan", passive_deletes=True)
    reviewed_files: Mapped[list["ReviewedFile"]] = relationship(back_populates="review", cascade="all, delete-orphan", passive_deletes=True)


class Finding(Base):
    __tablename__ = "findings"
    __table_args__ = (
        CheckConstraint("severity IN ('Critical', 'High', 'Medium', 'Low')", name="severity"),
        CheckConstraint("category IN ('Bug', 'Security', 'Performance', 'Maintainability')", name="category"),
        CheckConstraint("line_number IS NULL OR line_number > 0", name="line_number"),
        CheckConstraint("length(trim(file_path)) > 0 AND length(trim(title)) > 0 AND length(trim(explanation)) > 0 AND length(trim(recommendation)) > 0", name="content"),
        Index("ix_findings_review_severity", "review_id", "severity"),
    )

    id: Mapped[UUID] = uuid_column()
    review_id: Mapped[UUID] = mapped_column(ForeignKey("reviews.id", ondelete="CASCADE"))
    file_path: Mapped[str] = mapped_column(String(512))
    severity: Mapped[str] = mapped_column(String(20))
    category: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(160))
    explanation: Mapped[str] = mapped_column(Text)
    recommendation: Mapped[str] = mapped_column(Text)
    line_number: Mapped[int | None] = mapped_column(Integer)
    review: Mapped[Review] = relationship(back_populates="findings")


class ReviewedFile(Base):
    __tablename__ = "reviewed_files"
    __table_args__ = (
        UniqueConstraint("review_id", "file_path"),
        CheckConstraint("length(trim(file_path)) > 0", name="file_path"),
        CheckConstraint("(analyzed AND skip_reason IS NULL) OR (NOT analyzed AND skip_reason IS NOT NULL AND length(trim(skip_reason)) > 0)", name="skip_reason"),
    )

    id: Mapped[UUID] = uuid_column()
    review_id: Mapped[UUID] = mapped_column(ForeignKey("reviews.id", ondelete="CASCADE"))
    file_path: Mapped[str] = mapped_column(String(512))
    analyzed: Mapped[bool] = mapped_column(Boolean)
    skip_reason: Mapped[str | None] = mapped_column(Text)
    review: Mapped[Review] = relationship(back_populates="reviewed_files")


# Register account tables on the shared metadata so ownership foreign keys resolve.
import auth_models  # noqa: E402,F401
