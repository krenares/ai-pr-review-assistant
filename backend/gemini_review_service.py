"""Opt-in Gemini Developer API review with bounded, validated JSON output."""

import asyncio
import json
import logging
import os

from google import genai
from google.genai import errors, types
import httpx2
from pydantic import BaseModel, Field, SecretStr, ValidationError

from review_common import AnalysisError, INSTRUCTIONS, SENSITIVE_CONTENT, changed_line_positions, prepare_input
from review_schemas import AnalysisResponse, ModelReview, TokenUsage
from schemas import PullRequestResponse

for name in ('google.genai', 'google_genai', 'httpx2', 'httpcore2'):
    logger = logging.getLogger(name)
    logger.setLevel(logging.CRITICAL + 1)
    logger.disabled = True


class GeminiSettings(BaseModel):
    enabled: bool = False
    api_key: SecretStr = Field(default=SecretStr(''), exclude=True, repr=False)
    model: str = Field(default='gemini-3.6-flash', min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9._-]+$')
    timeout_seconds: float = Field(default=30, gt=0, le=60, allow_inf_nan=False)
    max_output_tokens: int = Field(default=3000, ge=256, le=4000)
    max_retries: int = Field(default=0, ge=0, le=0)
    max_files: int = Field(default=2, ge=1, le=10)
    max_diff_characters: int = Field(default=5000, ge=100, le=30000)

    @classmethod
    def from_environment(cls) -> 'GeminiSettings':
        return cls(
            enabled=os.getenv('GEMINI_ANALYSIS_ENABLED', 'false'), api_key=os.getenv('GEMINI_API_KEY', ''),
            model=os.getenv('GEMINI_MODEL', 'gemini-3.6-flash'),
            timeout_seconds=os.getenv('GEMINI_TIMEOUT_SECONDS', '30'),
            max_output_tokens=os.getenv('GEMINI_MAX_OUTPUT_TOKENS', '3000'),
            max_retries=os.getenv('GEMINI_MAX_RETRIES', '0'),
            max_files=os.getenv('GEMINI_MAX_FILES', '2'),
            max_diff_characters=os.getenv('GEMINI_MAX_DIFF_CHARACTERS', '5000'),
        )

    def require_enabled(self) -> None:
        if not self.enabled:
            raise AnalysisError(503, 'Gemini analysis is disabled. Explicit approval and server-side enabling are required before a live test.')
        if not self.api_key.get_secret_value().strip():
            raise AnalysisError(503, 'Gemini analysis is not configured on the backend.')


def token_usage(value: types.GenerateContentResponseUsageMetadata | None) -> TokenUsage | None:
    if value is None:
        return None
    values = [value.prompt_token_count, value.candidates_token_count, value.thoughts_token_count,
              value.total_token_count, value.cached_content_token_count]
    if any(item is not None and (type(item) is not int or item < 0) for item in values):
        raise AnalysisError(502, 'Gemini returned invalid token usage.')
    if value.prompt_token_count is None or value.candidates_token_count is None:
        return None
    # Cached tokens are already included in prompt_token_count. Reasoning is output.
    output = value.candidates_token_count + (value.thoughts_token_count or 0)
    total = value.total_token_count
    return TokenUsage(input_tokens=value.prompt_token_count, output_tokens=output,
                      total_tokens=total if total is not None else value.prompt_token_count + output)


class GeminiReviewService:
    def __init__(self, settings: GeminiSettings, transport: httpx2.AsyncBaseTransport | None = None):
        self.settings = settings
        self.transport = transport

    async def analyze(self, pr: PullRequestResponse) -> AnalysisResponse:
        self.settings.require_enabled()
        selected, coverage = prepare_input(pr, self.settings)
        payload = json.dumps({'repository': pr.repository, 'number': pr.number, 'files': selected}, ensure_ascii=False)
        if len(payload) > 100000:
            raise AnalysisError(422, 'The serialized analysis input exceeds the MVP limit. No Gemini request was made.')
        try:
            async with asyncio.timeout(self.settings.timeout_seconds):
                with httpx2.Client(trust_env=False, follow_redirects=False) as sync_http:
                    async with httpx2.AsyncClient(transport=self.transport, trust_env=False, follow_redirects=False,
                                                   timeout=self.settings.timeout_seconds) as async_http:
                        client = genai.Client(
                            api_key=self.settings.api_key.get_secret_value(), vertexai=False, enterprise=False,
                            http_options=types.HttpOptions(
                                base_url='https://generativelanguage.googleapis.com', api_version='v1beta',
                                timeout=int(self.settings.timeout_seconds * 1000),
                                retry_options=types.HttpRetryOptions(attempts=1),
                                httpx_client=sync_http, httpx_async_client=async_http,
                            ),
                        )
                        try:
                            async with client.aio as provider:
                                response = await provider.models.generate_content(
                                    model=self.settings.model, contents=payload,
                                    config=types.GenerateContentConfig(
                                        system_instruction=INSTRUCTIONS,
                                        response_mime_type='application/json',
                                        # Preserve JSON Schema ($defs, additionalProperties, anyOf)
                                        # instead of converting it through the legacy OpenAPI Schema.
                                        response_json_schema=ModelReview.model_json_schema(),
                                        # Gemini 3.6 Flash cannot fully disable thinking.
                                        # LOW reduces reasoning; the cap includes reasoning + JSON.
                                        thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW),
                                        max_output_tokens=self.settings.max_output_tokens, candidate_count=1,
                                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                                        automatic_continuation=False,
                                    ),
                                )
                        finally:
                            client.close()
            candidates = response.candidates or []
            if (len(candidates) != 1 or candidates[0].finish_reason != types.FinishReason.STOP
                    or (response.prompt_feedback and response.prompt_feedback.block_reason not in {None, types.BlockedReason.BLOCKED_REASON_UNSPECIFIED})):
                raise AnalysisError(502, 'Gemini did not return a complete review (blocked or output limit). No automatic retry was made.')
            parts = candidates[0].content.parts if candidates[0].content else []
            if not parts or any(part.function_call or part.executable_code or part.code_execution_result for part in parts):
                raise AnalysisError(502, 'Gemini returned an unexpected response. No automatic retry was made.')
            content = ''.join(part.text or '' for part in parts if not part.thought)
            review = ModelReview.model_validate_json(content)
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
            if not response.model_version:
                raise AnalysisError(502, 'Gemini did not identify the model used. No automatic retry was made.')
            return AnalysisResponse(repository=pr.repository, number=pr.number, summary=review.summary,
                                    findings=findings, model=response.model_version,
                                    usage=token_usage(response.usage_metadata), coverage=coverage)
        except AnalysisError:
            raise
        except (TimeoutError, httpx2.TimeoutException):
            raise AnalysisError(504, 'Gemini analysis timed out. No automatic retry was made.') from None
        except errors.APIError as error:
            if error.code in {408, 504}:
                raise AnalysisError(504, 'Gemini analysis timed out. No automatic retry was made.') from None
            if error.code == 429:
                raise AnalysisError(429, 'Gemini rate limit or API quota exhausted. Check quota and billing before another attempt.') from None
            if error.code in {400, 401, 403}:
                raise AnalysisError(503, 'Gemini rejected the backend configuration, credentials, or model access. Check the server settings.') from None
            raise AnalysisError(502, 'Gemini is unavailable or could not process the configured model. No automatic retry was made.') from None
        except (httpx2.HTTPError, OSError):
            raise AnalysisError(502, 'Gemini is unreachable. PR exploration remains available.') from None
        except (ValidationError, ValueError, TypeError, AttributeError, KeyError):
            raise AnalysisError(502, 'Gemini returned an invalid structured review. No automatic retry was made.') from None
