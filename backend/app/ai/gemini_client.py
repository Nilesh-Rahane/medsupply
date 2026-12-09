"""Asynchronous Gemini API client using google-genai Interactions API with bounded retries."""

import asyncio
from dataclasses import dataclass
import logging
import time
from typing import Any, Optional
from google import genai
from google.genai import errors as genai_errors

from app.ai.config import AIConfig
from app.ai.prompts import SYSTEM_INSTRUCTION

logger = logging.getLogger(__name__)


@dataclass
class GeminiResult:
    ok: bool
    text: str
    model: str
    latency_ms: float
    token_usage: Optional[dict[str, int]] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    attempts: int = 0


def _is_transient_api_error(exc: Exception) -> tuple[bool, str]:
    """Classify Gemini SDK errors into (is_retryable, safe_error_code)."""
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return True, "timeout"
    if isinstance(exc, (ConnectionError, OSError)):
        return True, "service_unavailable"
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None)
        if code in (401, 403):
            return False, "auth_invalid"
        if code in (400, 404, 422):
            return False, "invalid_request"
        if code == 429:
            return True, "quota_exceeded"
        if code is not None and code >= 500:
            return True, "service_unavailable"
        return False, "provider_client_error"
    return False, "unexpected_error"


def _extract_usage(interaction: Any) -> Optional[dict[str, int]]:
    usage = getattr(interaction, "usage", None)
    if usage is None:
        return None
    if isinstance(usage, dict):
        return {
            "input_tokens": int(usage.get("input_tokens") or usage.get("total_input_tokens") or 0),
            "output_tokens": int(usage.get("output_tokens") or usage.get("total_output_tokens") or 0),
            "total_tokens": int(usage.get("total_tokens") or 0),
        }
    return {
        "input_tokens": int(getattr(usage, "input_tokens", 0) or getattr(usage, "total_input_tokens", 0) or 0),
        "output_tokens": int(getattr(usage, "output_tokens", 0) or getattr(usage, "total_output_tokens", 0) or 0),
        "total_tokens": int(getattr(usage, "total_tokens", 0) or 0),
    }


class GeminiClient:
    """Async wrapper around google.genai.Client with timeouts, bounded retries, and safe errors."""

    def __init__(self, config: Optional[AIConfig] = None) -> None:
        self.config = config or AIConfig.from_settings()

    def _create_sdk_client(self) -> genai.Client:
        return genai.Client(api_key=self.config.api_key)

    async def generate_grounded_response(
        self,
        prompt: str,
        request_id: str,
    ) -> GeminiResult:
        if not self.config.is_configured:
            return GeminiResult(
                ok=False,
                text="",
                model=self.config.model,
                latency_ms=0.0,
                error_code="missing_api_key",
                error_message="Gemini API key is not configured; returning deterministic summary.",
                attempts=0,
            )

        client = self._create_sdk_client()
        max_attempts = 1 + max(0, self.config.max_retries)
        last_code = "service_unavailable"
        start = time.perf_counter()

        for attempt in range(1, max_attempts + 1):
            try:
                interaction = await asyncio.wait_for(
                    client.aio.interactions.create(
                        model=self.config.model,
                        input=prompt,
                        system_instruction=SYSTEM_INSTRUCTION,
                        generation_config={
                            "max_output_tokens": self.config.max_output_tokens,
                            "temperature": 0.2,
                        },
                        store=False,
                        timeout=float(self.config.timeout_seconds),
                    ),
                    timeout=float(self.config.timeout_seconds) + 1.0,
                )
                output_text = getattr(interaction, "output_text", None)
                if not isinstance(output_text, str) or not output_text.strip():
                    return GeminiResult(
                        ok=False,
                        text="",
                        model=self.config.model,
                        latency_ms=round((time.perf_counter() - start) * 1000.0, 2),
                        error_code="malformed_response",
                        error_message="AI provider returned an empty or malformed response.",
                        attempts=attempt,
                    )

                latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
                logger.info(
                    "Gemini request succeeded",
                    extra={
                        "extra_data": {
                            "request_id": request_id,
                            "model": self.config.model,
                            "latency_ms": latency_ms,
                            "attempts": attempt,
                        }
                    },
                )
                return GeminiResult(
                    ok=True,
                    text=output_text.strip(),
                    model=self.config.model,
                    latency_ms=latency_ms,
                    token_usage=_extract_usage(interaction),
                    attempts=attempt,
                )
            except Exception as exc:
                retryable, err_code = _is_transient_api_error(exc)
                last_code = err_code
                logger.warning(
                    "Gemini call failed (request_id=%s attempt=%d/%d code=%s retryable=%s)",
                    request_id,
                    attempt,
                    max_attempts,
                    err_code,
                    retryable,
                )
                if not retryable or attempt >= max_attempts:
                    break
                await asyncio.sleep(min(0.4 * attempt, 1.0))

        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        safe_messages = {
            "timeout": "AI provider request timed out; showing verified deterministic summary.",
            "quota_exceeded": "AI provider rate limit or quota reached; showing verified deterministic summary.",
            "auth_invalid": "AI provider credentials are invalid or unauthorized; showing verified deterministic summary.",
            "invalid_request": "AI provider rejected the formatted request; showing verified deterministic summary.",
            "service_unavailable": "AI provider is temporarily unavailable; showing verified deterministic summary.",
        }
        return GeminiResult(
            ok=False,
            text="",
            model=self.config.model,
            latency_ms=latency_ms,
            error_code=last_code,
            error_message=safe_messages.get(last_code, "AI provider unavailable; showing verified deterministic summary."),
            attempts=attempt,
        )
