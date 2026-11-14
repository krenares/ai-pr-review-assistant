"""Opt-in, bounded Claude Messages reviews with validated structured output."""

import asyncio
import json
import logging
import os

import httpx2
from anthropic import (
    APIConnectionError, APIError, APIStatusError, APITimeoutError,
    AsyncAnthropic, AuthenticationError, PermissionDeniedError, RateLimitError,
)
from pydantic import BaseModel, Field, SecretStr, ValidationError

from review_common import AnalysisError, INSTRUCTIONS, SENSITIVE_CONTENT, changed_line_positions, prepare_input
from review_schemas import AnalysisResponse, ModelReview, TokenUsage
from schemas import PullRequestResponse

for name in ('anthropic', 'httpx2', 'httpcore2'):
    logger = logging.getLogger(name)
    logger.setLevel(logging.CRITICAL + 1)
    logger.disabled = True


class ClaudeSettings(BaseModel):
    enabled: bool = False
    api_key: SecretStr = Field(default=SecretStr(''), exclude=True, repr=False)
    model: str = Field(default='claude-haiku-5-5', min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9._:-]+$')
    timeout_seconds: float = Field(default=30, gt=0, le=60, allow_inf_nan=False)
    max_output_tokens: int = Field(default=1500, ge=256, le=4000)
    max_retries: int = Field(default=0, ge=0, le=0)
    max_files: int = Field(default=2, ge=1, le=10)
    max_diff_characters: int = Field(default=5000, ge=100, le=30000)

    @classmethod
    def from_environment(cls) -> 'ClaudeSettings':
        return cls(
            enabled=os.getenv('ANTHROPIC_ANALYSIS_ENABLED', 'false'),
            api_key=os.getenv('ANTHROPIC_API_KEY', ''),
            model=os.getenv('ANTHROPIC_MODEL', 'claude-haiku-5-5'),
            timeout_seconds=os.getenv('ANTHROPIC_TIMEOUT_SECONDS', '30'),
            max_output_tokens=os.getenv('ANTHROPIC_MAX_OUTPUT_TOKENS', '1500'),
            max_retries=os.getenv('ANTHROPIC_MAX_RETRIES', '0'),
            max_files=os.getenv('ANTHROPIC_MAX_FILES', '2'),
            max_diff_characters=os.getenv('ANTHROPIC_MAX_DIFF_CHARACTERS', '5000'),
        )

    def require_enabled(self) -> None:
        if not self.enabled:
            raise AnalysisError(503, 'Claude analysis is disabled. Explicit approval and server-side enabling are required before a live test.')
        if not self.api_key.get_secret_value().strip():
            raise AnalysisError(503, 'Claude analysis is not configured on the backend.')


class ClaudeReviewService:
    def __init__(self, settings: ClaudeSettings, transport: httpx2.AsyncBaseTransport | None = None):
        self.settings = settings
        self.transport = transport

    async def analyze(self, pr: PullRequestResponse) -> AnalysisResponse:
        self.settings.require_enabled()
        selected, coverage = prepare_input(pr, self.settings)
        payload = json.dumps({'repository': pr.repository, 'number': pr.number, 'files': selected}, ensure_ascii=False)
        if len(payload) > 100000:
            raise AnalysisError(422, 'The serialized analysis input exceeds the MVP limit. No Claude request was made.')
        try:
            async with asyncio.timeout(self.settings.timeout_seconds):
                async with AsyncAnthropic(
                    api_key=self.settings.api_key.get_secret_value(), base_url='https://api.anthropic.com',
                    max_retries=0, timeout=self.settings.timeout_seconds,
                    http_client=httpx2.AsyncClient(transport=self.transport, trust_env=False, follow_redirects=False,
                                                   timeout=self.settings.timeout_seconds),
                ) as client:
                    response = await client.messages.parse(
                        model=self.settings.model, max_tokens=self.settings.max_output_tokens,
                        system=INSTRUCTIONS, messages=[{'role': 'user', 'content': payload}],
                        output_format=ModelReview,
                        thinking={'type': 'disabled'},
                    )
            if response.stop_reason != 'end_turn' or response.parsed_output is None:
                raise AnalysisError(502, 'Claude did not return a complete structured review. No automatic retry was made.')
            review = ModelReview.model_validate(response.parsed_output.model_dump())
            rendered = review.model_dump_json()
            if SENSITIVE_CONTENT.search(rendered) or self.settings.api_key.get_secret_value() in rendered:
                raise AnalysisError(502, 'The review output was withheld because it may contain credential content.')
            known = {file['file_path']: changed_line_positions(file['patch']) for file in selected}
            findings = []
            for finding in review.findings:
                if finding.file_path not in known:
                    coverage.warnings.append('A finding outside the analyzed files was discarded.')
                    continue
                if finding.diff_line is not None and finding.diff_line not in known[finding.file_path]:
                    finding = finding.model_copy(update={'diff_line': None})
                    coverage.warnings.append('An unreliable diff line reference was removed.')
                findings.append(finding)
            coverage.partial = coverage.partial or bool(coverage.warnings)
            usage = None
            if response.usage is not None:
                # Anthropic separates uncached, cache-write, and cache-read input.
                input_parts = [response.usage.input_tokens, response.usage.cache_creation_input_tokens or 0, response.usage.cache_read_input_tokens or 0]
                output_tokens = response.usage.output_tokens
                if any(type(value) is not int or value < 0 for value in [*input_parts, output_tokens]):
                    raise AnalysisError(502, 'Claude returned invalid token usage.')
                input_tokens = sum(input_parts)
                usage = TokenUsage(input_tokens=input_tokens, output_tokens=output_tokens, total_tokens=input_tokens + output_tokens)
            return AnalysisResponse(repository=pr.repository, number=pr.number, summary=review.summary,
                                    findings=findings, model=response.model, usage=usage, coverage=coverage)
        except AnalysisError:
            raise
        except (AuthenticationError, PermissionDeniedError):
            raise AnalysisError(503, 'Claude rejected the backend credentials or model permissions. Check server configuration.') from None
        except RateLimitError:
            raise AnalysisError(429, 'Claude rate limit reached. Wait before trying again.') from None
        except (APITimeoutError, TimeoutError):
            raise AnalysisError(504, 'Claude analysis timed out. No automatic retry was made.') from None
        except APIConnectionError:
            raise AnalysisError(502, 'Claude is unreachable. PR exploration remains available.') from None
        except APIStatusError as error:
            if error.status_code == 400:
                raise AnalysisError(503, 'Claude could not process the request. Check model access, configuration, and API credits before another attempt.') from None
            raise AnalysisError(502, 'Claude could not process the configured model or request. No automatic retry was made.') from None
        except (APIError, ValidationError, ValueError, TypeError, AttributeError):
            raise AnalysisError(502, 'Claude returned an invalid structured review. No automatic retry was made.') from None
