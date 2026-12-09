"""Configuration for the MedSupply Gemini AI integration."""

from dataclasses import dataclass

from app.core.config import get_settings
from app.core.exceptions import ValidationDomainError


@dataclass(frozen=True)
class AIConfig:
    """Validated Gemini integration settings loaded strictly from environment variables."""

    api_key: str
    model: str
    timeout_seconds: int
    max_output_tokens: int
    max_retries: int
    max_question_chars: int
    max_history_turns: int
    rate_limit_requests: int
    rate_limit_window_seconds: int

    @property
    def is_configured(self) -> bool:
        key = self.api_key.strip()
        return bool(key and "your_gemini" not in key.lower() and not key.startswith("<"))

    @classmethod
    def from_settings(cls) -> "AIConfig":
        s = get_settings()
        if s.gemini_timeout_seconds < 1 or s.gemini_timeout_seconds > 120:
            raise ValidationDomainError("GEMINI_TIMEOUT_SECONDS must be between 1 and 120.")
        if not s.gemini_model.strip():
            raise ValidationDomainError("GEMINI_MODEL must not be empty.")
        return cls(
            api_key=s.gemini_api_key,
            model=s.gemini_model.strip(),
            timeout_seconds=s.gemini_timeout_seconds,
            max_output_tokens=s.gemini_max_output_tokens,
            max_retries=s.gemini_max_retries,
            max_question_chars=s.assistant_max_question_chars,
            max_history_turns=s.assistant_max_history_turns,
            rate_limit_requests=s.assistant_rate_limit_requests,
            rate_limit_window_seconds=s.assistant_rate_limit_window_seconds,
        )
