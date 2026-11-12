"""Request validation and public API response contracts."""

import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator


def parse_pull_request_url(value: str) -> tuple[str, str, int]:
    parsed = urlsplit(value)
    match = re.fullmatch(r"/([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+)/pull/([1-9][0-9]{0,9})/?", parsed.path)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "github.com"
        or parsed.query
        or parsed.fragment
        or not match
        or match[2] in {".", ".."}
        or any(character.isspace() or ord(character) < 32 for character in value)
    ):
        raise ValueError("Use https://github.com/owner/repository/pull/number without a query or fragment.")
    return match[1], match[2], int(match[3])


class FetchPullRequestRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        parse_pull_request_url(value)
        return value


class ChangedFile(BaseModel):
    filename: str
    status: str
    additions: int
    deletions: int
    patch: str | None
    patch_status: Literal["available", "unavailable", "truncated", "omitted"]


class PullRequestResponse(BaseModel):
    repository: str
    number: int
    title: str
    description: str | None
    author: str
    state: Literal["open", "closed"]
    source_branch: str
    target_branch: str
    changed_files: int
    additions: int
    deletions: int
    files: list[ChangedFile]
    files_omitted: int
    incomplete: bool
    warnings: list[str]
