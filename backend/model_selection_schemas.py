"""Application-only additions; frozen benchmark review schemas remain unchanged."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from review_schemas import AnalyzeReviewRequest, AnalysisResponse

ProviderChoice = Literal['openai', 'claude', 'gemini']

class SelectedReviewRequest(AnalyzeReviewRequest):
    model_config = ConfigDict(extra='forbid')
    model: str | None = Field(default=None, min_length=1, max_length=100, pattern=r'^[A-Za-z0-9._:-]+$')

class SelectedReviewResponse(AnalysisResponse):
    requested_model: str | None = None

class ModelOption(BaseModel):
    id: str
    availability: Literal['listed', 'unverified', 'unavailable']
    selectable: bool
    is_default: bool
    compatibility: Literal['supported', 'requires_adapter', 'incompatible', 'unknown'] = 'unknown'
    reason: str = 'Compatibility has not been established.'
    recommended: bool = False
    exclusion: str | None = Field(default=None, exclude=True)

class ModelCatalogResponse(BaseModel):
    provider: ProviderChoice
    default_model: str | None
    status: Literal['discovered', 'fallback', 'missing_credentials', 'empty', 'configuration_error', 'partial']
    models: list[ModelOption]
    message: str
    cache_seconds: int
    discovery_complete: bool | None = None
    discovered_count: int = 0
    pages_fetched: int = 0
    omitted_invalid_ids: int = 0
    hidden_count: int = 0
    policy_version: str = 'review-catalog-2026-11-23'
