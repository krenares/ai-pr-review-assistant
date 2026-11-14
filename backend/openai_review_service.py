"""Bounded, opt-in analysis of GitHub diffs through the OpenAI Responses API."""

import asyncio
import json
import logging
import os

import httpx2
from openai import (
    APIConnectionError, APIError, APIStatusError, APITimeoutError,
    AsyncOpenAI, AuthenticationError, RateLimitError,
)
from pydantic import BaseModel, Field, SecretStr, ValidationError

from review_schemas import AnalysisResponse, ModelReview, TokenUsage
from schemas import PullRequestResponse
from review_common import (AnalysisError, AnalysisGuard, INSTRUCTIONS, SENSITIVE_CONTENT, changed_line_positions, prepare_input)

# Do not allow SDK debug output to expose submitted code, credentials, or bodies.
for logger_name in ("openai", "httpx2", "httpcore2"):
    logger = logging.getLogger(logger_name)
    logger.setLevel(logging.CRITICAL + 1)
    logger.disabled = True


class ReviewSettings(BaseModel):
    enabled: bool = False
    api_key: SecretStr = Field(default=SecretStr(""), exclude=True, repr=False)
    model: str = Field(default="gpt-6-luna", min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9._:-]+$")
    timeout_seconds: float = Field(default=30, gt=0, le=60, allow_inf_nan=False)
    max_output_tokens: int = Field(default=3000, ge=256, le=4000)
    max_retries: int = Field(default=0, ge=0, le=0)
    max_files: int = Field(default=10, ge=1, le=10)
    max_diff_characters: int = Field(default=30000, ge=100, le=30000)

    @classmethod
    def from_environment(cls) -> "ReviewSettings":
        return cls(
            enabled=os.getenv("OPENAI_ANALYSIS_ENABLED", "false"),
            api_key=os.getenv("OPENAI_API_KEY", ""),
            model=os.getenv("OPENAI_MODEL", "gpt-6-luna"),
            timeout_seconds=os.getenv("OPENAI_TIMEOUT_SECONDS", "30"),
            max_output_tokens=os.getenv("OPENAI_MAX_OUTPUT_TOKENS", "3000"),
            max_retries=os.getenv("OPENAI_MAX_RETRIES", "0"),
            max_files=os.getenv("OPENAI_MAX_FILES", "10"),
            max_diff_characters=os.getenv("OPENAI_MAX_DIFF_CHARACTERS", "30000"),
        )

    def require_enabled(self) -> None:
        if not self.enabled:
            raise AnalysisError(503, "OpenAI analysis is disabled. Explicit approval and server-side enabling are required before a live test.")
        if not self.api_key.get_secret_value().strip():
            raise AnalysisError(503, "OpenAI analysis is not configured on the backend.")


class OpenAIReviewService:
    def __init__(self, settings: ReviewSettings, transport: httpx2.AsyncBaseTransport | None = None):
        self.settings = settings
        self.transport = transport

    async def analyze(self, pr: PullRequestResponse) -> AnalysisResponse:
        self.settings.require_enabled()
        selected, coverage = prepare_input(pr, self.settings)
        # PR descriptions, author details, and unrelated files are not sent.
        payload = json.dumps({"repository": pr.repository, "number": pr.number, "files": selected}, ensure_ascii=False)
        if len(payload) > 100000:
            raise AnalysisError(422, "The serialized analysis input exceeds the MVP limit. No OpenAI request was made.")
        try:
            async with asyncio.timeout(self.settings.timeout_seconds):
                async with AsyncOpenAI(
                    api_key=self.settings.api_key.get_secret_value(),
                    base_url="https://api.openai.com/v1", max_retries=self.settings.max_retries,
                    timeout=self.settings.timeout_seconds,
                    http_client=httpx2.AsyncClient(
                        transport=self.transport, trust_env=False, follow_redirects=False,
                        timeout=self.settings.timeout_seconds,
                    ),
                ) as client:
                    response = await client.responses.parse(
                        model=self.settings.model, instructions=INSTRUCTIONS,
                        input=[{"role": "user", "content": payload}],
                        text_format=ModelReview, max_output_tokens=self.settings.max_output_tokens,
                        store=False,
                        **({"reasoning": {"effort": "low"}} if self.settings.model == "gpt-6-luna" else {}),
                    )
            if response.status != "completed" or response.output_parsed is None:
                raise AnalysisError(502, "OpenAI did not return a complete structured review (refusal or output limit). No automatic retry was made.")
            review = ModelReview.model_validate(response.output_parsed.model_dump())
            rendered = review.model_dump_json()
            if SENSITIVE_CONTENT.search(rendered) or self.settings.api_key.get_secret_value() in rendered:
                raise AnalysisError(502, "The review output was withheld because it may contain credential content.")
            known_files = {file["file_path"]: changed_line_positions(file["patch"]) for file in selected}
            findings = []
            for finding in review.findings:
                if finding.file_path not in known_files:
                    coverage.warnings.append("A finding outside the analyzed files was discarded.")
                    continue
                if finding.diff_line is not None and finding.diff_line not in known_files[finding.file_path]:
                    finding = finding.model_copy(update={"diff_line": None})
                    coverage.warnings.append("An unreliable diff line reference was removed.")
                findings.append(finding)
            coverage.partial = coverage.partial or bool(coverage.warnings)
            usage = TokenUsage(
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
                total_tokens=response.usage.total_tokens,
            ) if response.usage else None
            return AnalysisResponse(
                repository=pr.repository, number=pr.number,
                summary=review.summary, findings=findings, model=response.model,
                usage=usage, coverage=coverage,
            )
        except AnalysisError:
            raise
        except AuthenticationError:
            raise AnalysisError(503, "OpenAI rejected the backend credentials. Check the server configuration.") from None
        except RateLimitError as error:
            if error.code == "insufficient_quota":
                raise AnalysisError(503, "OpenAI API credits or quota are unavailable. Check API billing before trying again.") from None
            raise AnalysisError(429, "OpenAI rate limit reached. Wait before trying again.") from None
        except (APITimeoutError, TimeoutError):
            raise AnalysisError(504, "OpenAI analysis timed out. No automatic application retry was made.") from None
        except APIConnectionError:
            raise AnalysisError(502, "OpenAI is unreachable. PR exploration remains available.") from None
        except APIStatusError:
            raise AnalysisError(502, "OpenAI could not process the configured model or request. Check model access and try later.") from None
        except (APIError, ValidationError, ValueError, TypeError, AttributeError):
            raise AnalysisError(502, "OpenAI returned an invalid structured review. No automatic retry was made.") from None
