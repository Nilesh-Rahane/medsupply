"""Read-only, data-grounded Gemini AI integration package."""

from app.ai.config import AIConfig
from app.ai.context_builder import BuiltContext, ContextBuilder
from app.ai.gemini_client import GeminiClient, GeminiResult
from app.ai.intent_classifier import AssistantIntent, IntentResult, classify_question
from app.ai.response_validator import ValidatedResponse, validate_gemini_response

__all__ = [
    "AIConfig",
    "AssistantIntent",
    "BuiltContext",
    "ContextBuilder",
    "GeminiClient",
    "GeminiResult",
    "IntentResult",
    "ValidatedResponse",
    "classify_question",
    "validate_gemini_response",
]
