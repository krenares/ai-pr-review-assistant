"""Read-only saved AI review metrics; unrelated to evaluation or static findings."""
from typing import Literal
from pydantic import BaseModel, Field
from comparison_schemas import Provider
from persistence_schemas import ReviewListItem


class ProviderReviewCount(BaseModel):
    provider: Provider
    saved_reviews: int = Field(ge=0)


class DashboardSummary(BaseModel):
    scope: Literal['saved_ai_reviews'] = 'saved_ai_reviews'
    total_saved_reviews: int = Field(ge=0)
    total_saved_ai_findings: int = Field(ge=0)
    reviews_by_provider: list[ProviderReviewCount]
    recent_reviews: list[ReviewListItem] = Field(max_length=5)
    recent_limit: Literal[5] = 5
