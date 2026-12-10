"""Reusable Groq LLM client wrapper with structured JSON validation and error handling."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Generic, Optional, Type, TypeVar

import groq
from groq import Groq
from pydantic import BaseModel, ValidationError

from src.config import (
    DEFAULT_GROQ_MODEL,
    DEFAULT_GROQ_TIMEOUT_SECONDS,
    get_groq_api_key,
)

SchemaT = TypeVar("SchemaT", bound=BaseModel)


class LLMServiceError(Exception):
    """Base exception for all LLM client and response errors."""


class LLMNotConfiguredError(LLMServiceError):
    """Raised when GROQ_API_KEY is missing or unset."""


class LLMRateLimitError(LLMServiceError):
    """Raised when Groq rejects a request due to rate limiting."""


class LLMTimeoutError(LLMServiceError):
    """Raised when a Groq API call exceeds the configured timeout."""


class LLMAPIError(LLMServiceError):
    """Raised when Groq returns an authentication, connection, or API error."""


class LLMInvalidResponseError(LLMServiceError):
    """Raised when the LLM response is empty, non-JSON, or fails schema validation."""


@dataclass
class StructuredLLMResponse(Generic[SchemaT]):
    """Validated structured response alongside execution telemetry."""

    data: SchemaT
    model_name: str
    latency_ms: int
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None


class GroqLLMService:
    """Reusable Groq API service for structured JSON generation."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        default_model: str = DEFAULT_GROQ_MODEL,
        timeout_seconds: float = DEFAULT_GROQ_TIMEOUT_SECONDS,
        client: Optional[Any] = None,
    ) -> None:
        self._explicit_api_key = api_key
        self.default_model = default_model or DEFAULT_GROQ_MODEL
        self.timeout_seconds = max(1.0, float(timeout_seconds))
        self._injected_client = client

    def _resolve_api_key(self) -> Optional[str]:
        if self._explicit_api_key is not None:
            cleaned = self._explicit_api_key.strip()
            return cleaned or None
        return get_groq_api_key()

    def is_configured(self) -> bool:
        """Return True if a usable API key or injected client is present."""
        return self._injected_client is not None or self._resolve_api_key() is not None

    def _get_client(self) -> Any:
        if self._injected_client is not None:
            return self._injected_client
        api_key = self._resolve_api_key()
        if not api_key:
            raise LLMNotConfiguredError(
                "GROQ_API_KEY is not configured. Set GROQ_API_KEY in your environment "
                "or .env file to enable GenAI incident analysis."
            )
        return Groq(
            api_key=api_key,
            timeout=self.timeout_seconds,
            max_retries=1,
        )

    @staticmethod
    def _extract_json_text(raw_text: str) -> str:
        """Strip optional markdown code fences around JSON output."""
        text = raw_text.strip()
        fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, flags=re.DOTALL | re.IGNORECASE)
        if fenced:
            return fenced.group(1).strip()
        return text

    @staticmethod
    def _extract_token_usage(completion: Any) -> tuple:
        usage = getattr(completion, "usage", None)
        if usage is None:
            return None, None, None
        prompt_tokens = getattr(usage, "prompt_tokens", None)
        completion_tokens = getattr(usage, "completion_tokens", None)
        total_tokens = getattr(usage, "total_tokens", None)
        return (
            int(prompt_tokens) if prompt_tokens is not None else None,
            int(completion_tokens) if completion_tokens is not None else None,
            int(total_tokens) if total_tokens is not None else None,
        )

    def generate_structured_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_model: Type[SchemaT],
        model: Optional[str] = None,
        temperature: float = 0.1,
    ) -> StructuredLLMResponse[SchemaT]:
        """Call Groq chat completions with JSON mode and validate with Pydantic."""
        client = self._get_client()
        model_name = (model or self.default_model).strip() or self.default_model

        start = time.perf_counter()
        try:
            completion = client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=temperature,
                response_format={"type": "json_object"},
                timeout=self.timeout_seconds,
            )
        except groq.RateLimitError as exc:
            raise LLMRateLimitError(
                f"Groq API rate limit exceeded for model '{model_name}': {exc}"
            ) from exc
        except (groq.APITimeoutError, TimeoutError) as exc:
            raise LLMTimeoutError(
                f"Groq API request timed out after {self.timeout_seconds:.0f}s: {exc}"
            ) from exc
        except groq.AuthenticationError as exc:
            raise LLMAPIError(
                "Groq API authentication failed. Verify that GROQ_API_KEY is valid."
            ) from exc
        except (groq.APIConnectionError, groq.APIStatusError, groq.APIError) as exc:
            raise LLMAPIError(f"Groq API error: {exc}") from exc
        except Exception as exc:
            raise LLMAPIError(f"Unexpected error calling Groq API: {exc}") from exc

        latency_ms = max(1, int((time.perf_counter() - start) * 1000))
        prompt_tokens, completion_tokens, total_tokens = self._extract_token_usage(
            completion
        )

        choices = getattr(completion, "choices", None)
        if not choices:
            raise LLMInvalidResponseError("Groq API returned no completion choices.")

        message = getattr(choices[0], "message", None)
        raw_content = getattr(message, "content", None)
        if not raw_content or not str(raw_content).strip():
            raise LLMInvalidResponseError("Groq API returned an empty response body.")

        json_text = self._extract_json_text(str(raw_content))
        try:
            parsed = json.loads(json_text)
        except json.JSONDecodeError as exc:
            raise LLMInvalidResponseError(
                f"Groq API returned invalid JSON: {exc}"
            ) from exc

        if not isinstance(parsed, dict):
            raise LLMInvalidResponseError(
                "Groq API JSON response must be a JSON object."
            )

        try:
            validated = schema_model.model_validate(parsed)
        except ValidationError as exc:
            raise LLMInvalidResponseError(
                f"Groq API JSON response failed schema validation: {exc}"
            ) from exc

        resolved_model = str(getattr(completion, "model", None) or model_name)

        return StructuredLLMResponse(
            data=validated,
            model_name=resolved_model,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )
