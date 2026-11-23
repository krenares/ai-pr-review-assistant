"""Local, advisory readiness only: no discovery, SDK calls, storage or reservations."""
import math
import os
import time
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from model_selection_schemas import ProviderChoice
from openai_review_service import ReviewSettings
from claude_review_service import ClaudeSettings
from gemini_review_service import GeminiSettings
from review_common import AnalysisGuard


class ProviderReadiness(BaseModel):
    provider: ProviderChoice
    enabled: bool
    credential_present: bool
    can_initiate: bool
    status: Literal['ready', 'disabled', 'missing_credentials', 'unavailable', 'busy', 'cooldown']
    retry_after_seconds: int | None = Field(default=None, ge=0)


class AnalysisReadiness(BaseModel):
    scope: Literal['local_configuration_and_guard'] = 'local_configuration_and_guard'
    generation_verified: Literal[False] = False
    providers: list[ProviderReadiness]


def analysis_readiness(guard: AnalysisGuard) -> AnalysisReadiness:
    """Read the existing guard without acquiring it or advancing its cooldown.

    This snapshot grants no authority: execution rechecks settings, model, guard,
    PR input and storage. Authentication, billing, quota and model access are unknown.
    """
    busy = guard.lock.locked()
    remaining = math.ceil(max(0, guard.cooldown_seconds - (time.monotonic() - guard.last_started)))
    providers = []
    for provider, prefix, factory in (
        ('openai', 'OPENAI', ReviewSettings), ('claude', 'ANTHROPIC', ClaudeSettings),
        ('gemini', 'GEMINI', GeminiSettings),
    ):
        present = bool(os.getenv(f'{prefix}_API_KEY', '').strip())
        enabled = False
        status = 'unavailable'
        try:
            enabled = TypeAdapter(bool).validate_python(os.getenv(f'{prefix}_ANALYSIS_ENABLED', 'false'))
            # Same validated limits and retry configuration as execution; no client is built.
            factory.from_environment()
            status = ('disabled' if not enabled else 'missing_credentials' if not present else
                      'busy' if busy else 'cooldown' if remaining else 'ready')
        except ValidationError:
            pass  # Never serialize validation errors or environment values.
        providers.append(ProviderReadiness(provider=provider, enabled=enabled,
            credential_present=present, can_initiate=status == 'ready', status=status,
            retry_after_seconds=remaining if status == 'cooldown' else None))
    return AnalysisReadiness(providers=providers)
