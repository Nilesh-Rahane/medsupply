"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE_PATH = BACKEND_DIR / ".env"


class Settings(BaseSettings):
    """Centralized settings for MedSupply modular monolith."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE_PATH),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development")
    app_name: str = Field(default="MedSupply")
    api_v1_prefix: str = Field(default="/api/v1")
    log_level: str = Field(default="INFO")
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173")

    mongodb_uri: str = Field(default="mongodb://localhost:27017")
    mongodb_db_name: str = Field(default="medsupply")

    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-3.5-flash-lite")
    gemini_timeout_seconds: int = Field(default=20, ge=1, le=120)
    gemini_max_output_tokens: int = Field(default=800, ge=64, le=4096)
    gemini_max_retries: int = Field(default=2, ge=0, le=5)
    gemini_embedding_model: str = Field(default="gemini-embedding-001")
    gemini_embedding_dimensionality: int = Field(default=768, ge=64, le=3072)
    rag_chunk_size_chars: int = Field(default=900, ge=200, le=4000)
    rag_chunk_overlap_chars: int = Field(default=150, ge=0, le=1000)
    rag_top_k: int = Field(default=5, ge=1, le=20)
    rag_similarity_threshold: float = Field(default=0.45, ge=0.0, le=1.0)
    rag_vector_backend: str = Field(default="auto")
    rag_atlas_vector_index: str = Field(default="autoembed_index")
    assistant_rate_limit_requests: int = Field(default=30, ge=1, le=1000)
    assistant_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    assistant_max_question_chars: int = Field(default=1000, ge=50, le=5000)
    assistant_max_history_turns: int = Field(default=6, ge=1, le=20)

    # Authentication / RBAC configuration (must be configured explicitly; no hardcoded secret)
    auth_secret_key: str = Field(default="")
    auth_token_ttl_seconds: int = Field(default=3600, ge=60)
    auth_cookie_name: str = Field(default="medsupply_session")
    auth_csrf_cookie_name: str = Field(default="medsupply_csrf")
    auth_cookie_samesite: str = Field(default="lax")
    revocation_backend: str = Field(default="mongo")

    # Rate Limiting configuration
    rate_limit_backend: str = Field(default="memory")
    redis_url: str = Field(default="")
    auth_login_rate_limit: int = Field(default=5, ge=1)
    auth_login_rate_window_seconds: int = Field(default=60, ge=1)
    auth_signup_rate_limit: int = Field(default=5, ge=1)
    auth_signup_rate_window_seconds: int = Field(default=60, ge=1)
    ai_rate_limit_requests: int = Field(default=20, ge=1)
    ai_rate_limit_window_seconds: int = Field(default=60, ge=1)
    procurement_plan_rate_limit: int = Field(default=10, ge=1)
    prediction_run_rate_limit: int = Field(default=10, ge=1)
    redistribution_optimize_rate_limit: int = Field(default=10, ge=1)
    generation_rate_limit_window_seconds: int = Field(default=60, ge=1)

    # Configurable Inventory & Risk Classification Thresholds (in days)
    stock_critical_days: float = Field(default=3.0, gt=0.0)
    stock_high_days: float = Field(default=7.0, gt=0.0)
    stock_watch_days: float = Field(default=14.0, gt=0.0)
    consumption_lookback_days: int = Field(default=30, ge=1, le=365)

    # Configurable Expiry Intelligence Windows (in days)
    expiry_critical_days: int = Field(default=7, ge=1)
    expiry_warning_days: int = Field(default=30, ge=1)
    expiry_upcoming_days: int = Field(default=90, ge=1)

    # Configurable Surplus Planning Horizon (in days)
    surplus_planning_horizon_days: int = Field(default=14, ge=1, le=180)

    @property
    def is_production(self) -> bool:
        """Return True when running in production environment."""
        return (self.app_env or "").strip().lower() == "production"

    def validate_production_settings(self) -> None:
        """Fail fast on insecure or missing production configuration."""
        if not self.is_production:
            return
        secret = (self.auth_secret_key or "").strip()
        if len(secret) < 16:
            raise ValueError(
                "AUTH_SECRET_KEY must be configured with at least 16 characters in production."
            )

    @property
    def cors_origin_list(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list (rejects wildcard with credentials)."""
        return [
            origin.strip()
            for origin in self.cors_origins.split(",")
            if origin.strip() and origin.strip() != "*"
        ]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
