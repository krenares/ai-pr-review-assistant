"""Map completed provider results to atomic database writes and typed reads."""

from collections.abc import Callable
from contextlib import AbstractContextManager
import re
from uuid import UUID
from typing import Literal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from database import DatabaseError, session_scope, verify_database_target
from models import Finding, Review, ReviewedFile
from persistence_schemas import ReviewListItem, ReviewPage, ReviewSummary, StoredReview
from review_repository import ReviewRepository
from review_schemas import AnalysisResponse
from schemas import PullRequestResponse, parse_pull_request_url


OWNERSHIP_REVISION = '0006_require_ownership'
from schema_revisions import OWNERSHIP_ENFORCED
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def source_line_number(patch: str | None, diff_position: int | None) -> int | None:
    """Resolve added lines to the new file; removed/ambiguous lines remain null."""
    if not patch or diff_position is None:
        return None
    next_line = None
    for position, line in enumerate(patch.splitlines(), 1):
        hunk = HUNK.match(line)
        if hunk:
            next_line = int(hunk[1])
        elif next_line is not None:
            if position == diff_position:
                return next_line if line.startswith("+") and next_line > 0 else None
            if line.startswith(("+", " ")):
                next_line += 1
            elif not line.startswith(("-", "\\")):
                next_line = None
        if position >= diff_position:
            break
    return None


class ReviewPersistenceService:
    def __init__(self, sessions: Callable[[], AbstractContextManager[Session]] = session_scope):
        self.sessions = sessions

    def check_ready(self, provider: str = 'OpenAI', *, require_model_identity: bool = False) -> None:
        """Short preflight; no transaction or connection is held during AI calls."""
        with self.sessions() as session:
            verify_database_target(session.connection())
            revision = session.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
            # Ownership must be enforced before any new review can be saved.
            if revision not in OWNERSHIP_ENFORCED:
                raise DatabaseError("The review database requires the expected migration.")
            if require_model_identity:
                session.execute(select(Review.requested_model_value).limit(0))
            for model in (Review, Finding, ReviewedFile):
                session.execute(select(model).limit(0))

    def save(self, pr_url: str, pr: PullRequestResponse, result: AnalysisResponse, *, user_id: UUID, provider: Literal['OpenAI', 'Anthropic', 'Gemini'] = 'OpenAI', requested_model_identifier: str | None = None) -> UUID:
        if provider not in {'OpenAI', 'Anthropic', 'Gemini'}:
            raise ValueError('Unsupported review provider.')
        if requested_model_identifier is not None and (not requested_model_identifier.strip() or len(requested_model_identifier) > 100):
            raise ValueError('Invalid requested model identity.')
        owner, repository = pr.repository.split("/", 1)
        # Store the identity actually retrieved server-side (including redirects/casing).
        canonical_url = f"https://github.com/{owner}/{repository}/pull/{pr.number}"
        parse_pull_request_url(pr_url)
        files = {file.filename: file for file in pr.files}
        analyzed = set(result.coverage.analyzed_files)
        skipped = {file.file_path: file.reason for file in result.coverage.skipped_files}
        reviewed_files = []
        for path in dict.fromkeys([*result.coverage.analyzed_files, *skipped]):
            # Oversized paths were already excluded by the analysis service. Preserve
            # partial coverage instead of truncating their identities to fit the schema.
            if len(path) > 512:
                continue
            reviewed_files.append(ReviewedFile(
                file_path=path, analyzed=path in analyzed,
                skip_reason=None if path in analyzed else skipped[path],
            ))
        review = Review(
            user_id=user_id, pr_url=canonical_url, repository_owner=owner, repository_name=repository,
            pr_number=pr.number, provider=provider, model_identifier=result.model, requested_model_value=requested_model_identifier,
            summary=result.summary, status="completed",
            input_tokens=result.usage.input_tokens if result.usage else None,
            output_tokens=result.usage.output_tokens if result.usage else None,
            files_analyzed=len(analyzed), diff_characters_analyzed=result.coverage.diff_characters,
            is_partial=result.coverage.partial or len(reviewed_files) < len(analyzed | skipped.keys()),
            findings=[Finding(
                file_path=item.file_path, severity=item.severity, category=item.category,
                title=item.title, explanation=item.explanation, recommendation=item.recommended_fix,
                line_number=source_line_number(
                    files[item.file_path].patch if item.file_path in files else None, item.diff_line,
                ),
            ) for item in result.findings],
            reviewed_files=reviewed_files,
        )
        with self.sessions() as session:
            ReviewRepository(session).add(review)
            review_id = review.id
            session.commit()
        return review_id

    def get(self, review_id: UUID, *, user_id: UUID) -> StoredReview | None:
        with self.sessions() as session:
            review = ReviewRepository(session).get(review_id, user_id=user_id)
            return StoredReview.model_validate(review) if review else None

    def list(self, *, user_id: UUID, limit: int = 20, offset: int = 0) -> ReviewPage:
        if not 1 <= limit <= 100 or not 0 <= offset <= 100000:
            raise ValueError("Use limit 1–100 and offset 0–100000.")
        with self.sessions() as session:
            repository = ReviewRepository(session)
            reviews, total = repository.list(user_id=user_id, limit=limit, offset=offset)
            counts = repository.finding_counts([item.id for item in reviews])
            return ReviewPage(items=[ReviewListItem(
                **ReviewSummary.model_validate(item).model_dump(), finding_count=counts[item.id],
            ) for item in reviews],
                              total=total, limit=limit, offset=offset)


def get_review_store() -> ReviewPersistenceService:
    """Dependency creates no session until an operation is requested."""
    return ReviewPersistenceService()
