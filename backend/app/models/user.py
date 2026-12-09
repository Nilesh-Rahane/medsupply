"""User, login, and session Pydantic v2 schemas for Phase 5C.1 authentication."""

from datetime import datetime, timezone
from typing import Optional
from pydantic import BaseModel, Field, field_validator

from app.core.auth import UserRole


class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    email: str = Field(..., min_length=5, max_length=160)
    full_name: str = Field(default="", max_length=120)
    role: UserRole = UserRole.VIEWER
    allowed_facility_ids: list[str] = Field(default_factory=list)
    password: str = Field(..., min_length=10, max_length=128)
    is_active: bool = True

    @field_validator("username")
    @classmethod
    def normalize_username(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Invalid email address format.")
        return cleaned


class LoginRequest(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=160, description="Username or email")
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("identifier")
    @classmethod
    def normalize_identifier(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not cleaned:
            raise ValueError("Username or email is required.")
        return cleaned


class SessionUserResponse(BaseModel):
    actor_id: str
    username: Optional[str] = None
    email: Optional[str] = None
    full_name: Optional[str] = None
    role: UserRole
    allowed_facility_ids: list[str] = Field(default_factory=list)
    expires_at: Optional[datetime] = None
    authenticated_via: str = "cookie"


class LogoutResponse(BaseModel):
    status: str = "logged_out"
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
