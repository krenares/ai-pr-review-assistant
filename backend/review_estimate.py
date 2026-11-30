"""Advisory, read-only reservation previews. Never grants dispatch authority."""
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field
from model_selection_schemas import SelectedReviewRequest, ProviderChoice

class EstimateRequest(SelectedReviewRequest):
    model: str = Field(min_length=1,max_length=100,pattern=r'^[A-Za-z0-9._:-]+$')

class ReviewEstimate(BaseModel):
    repository: str
    number: int
    provider: ProviderChoice
    model: str
    estimate_kind: Literal['conservative_reservation_not_final_charge'] = 'conservative_reservation_not_final_charge'
    max_reservation_usd: str | None
    input_token_bound: int
    input_allowance: int | None
    output_token_cap: int
    quota_sufficient: bool
    blocking_reasons: list[Literal['provider_disabled','credential_missing','permission_denied','input_limit','output_limit','review_limit','spend_limit','model_input_limit']]
    provider_enabled: bool
    planned_files: int
    partial: bool
    pricing_checked_at: datetime
    pricing_expires_at: datetime
    pricing_hash: str
    valid_until: datetime
