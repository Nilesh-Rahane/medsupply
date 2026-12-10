"""User, signup, login, admin approval, and session Pydantic v2 schemas."""

from datetime import datetime, timezone
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.auth import UserRole


class AccountStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    ACTIVE = "active"
    REJECTED = "rejected"
    DISABLED = "disabled"


def _normalize_email_value(v: str) -> str:
    cleaned = v.strip().lower()
    if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
        raise ValueError("Invalid email address format.")
    local, domain = cleaned.split("@", 1)
    if not local or not domain or domain.startswith(".") or domain.endswith("."):
        raise ValueError("Invalid email address format.")
    return cleaned


class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    email: str = Field(..., min_length=5, max_length=160)
    full_name: str = Field(default="", max_length=120)
    organization: str = Field(default="", max_length=160)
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
        return _normalize_email_value(v)


class SignupRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    organization: str = Field(..., min_length=2, max_length=160)
    email: str = Field(..., min_length=5, max_length=160)
    password: str = Field(..., min_length=10, max_length=128)
    confirm_password: str = Field(..., min_length=10, max_length=128)

    @field_validator("full_name", "organization")
    @classmethod
    def strip_text(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Must be at least 2 characters.")
        return cleaned

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return _normalize_email_value(v)

    @model_validator(mode="after")
    def validate_passwords_match(self) -> "SignupRequest":
        if self.password != self.confirm_password:
            raise ValueError("Password and confirm password do not match.")
        return self


class SignupResponse(BaseModel):
    status: str = "pending_approval"
    message: str = "Your registration has been submitted successfully. Your account is pending administrator approval."
    email: str
    role: UserRole = UserRole.VIEWER
    account_status: AccountStatus = AccountStatus.PENDING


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


class AdminUserResponse(BaseModel):
    id: str
    username: Optional[str] = None
    email: Optional[str] = None
    full_name: str = ""
    organization: str = ""
    role: UserRole
    status: AccountStatus
    allowed_facility_ids: list[str] = Field(default_factory=list)
    is_active: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    review_notes: Optional[str] = None


class AdminUserListResponse(BaseModel):
    items: list[AdminUserResponse]
    total: int = Field(..., ge=0)


class UserApprovalRequest(BaseModel):
    role: UserRole = UserRole.VIEWER
    allowed_facility_ids: list[str] = Field(default_factory=list)
    notes: Optional[str] = Field(default=None, max_length=500)


class UserRejectionRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=500)


class UserStatusActionResponse(BaseModel):
    user: AdminUserResponse
    message: str
