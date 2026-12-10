"""Authentication and HttpOnly cookie session endpoints."""

from fastapi import APIRouter, Depends, Request, Response

from app.core.auth import AuthenticatedPrincipal, get_current_principal
from app.core.config import get_settings
from app.core.database import db_manager
from app.core.rate_limiter import check_rate_limit, extract_client_ip
from app.core.revocation import get_revocation_store
from app.models.user import LoginRequest, LogoutResponse, SessionUserResponse, SignupRequest, SignupResponse
from app.services.auth_service import AuthService

router = APIRouter()


@router.post("/signup", response_model=SignupResponse, status_code=201)
def signup(payload: SignupRequest, request: Request) -> SignupResponse:
    """Register a new user in PENDING state (server-enforced VIEWER role, requires Admin approval)."""
    client_ip = extract_client_ip(request)
    check_rate_limit("auth_signup", f"{client_ip}:{payload.email}")
    db = db_manager.get_db()
    return AuthService(db).signup(payload)


@router.post("/login", response_model=SessionUserResponse)
def login(payload: LoginRequest, request: Request, response: Response) -> SessionUserResponse:
    """Authenticate user credentials and set HttpOnly session + CSRF cookies."""
    client_ip = extract_client_ip(request)
    normalized_identifier = (payload.identifier or "").strip().lower()
    check_rate_limit("auth_login", f"{client_ip}:{normalized_identifier}")

    settings = get_settings()
    db = db_manager.get_db()
    session_user, signed_token, csrf_token = AuthService(db).login(payload)

    is_prod = settings.app_env.lower() == "production"
    samesite = settings.auth_cookie_samesite.lower() if settings.auth_cookie_samesite.lower() in ("lax", "strict", "none") else "lax"

    response.set_cookie(
        key=settings.auth_cookie_name,
        value=signed_token,
        max_age=settings.auth_token_ttl_seconds,
        httponly=True,
        secure=is_prod,
        samesite=samesite,
        path="/",
    )
    response.set_cookie(
        key=settings.auth_csrf_cookie_name,
        value=csrf_token,
        max_age=settings.auth_token_ttl_seconds,
        httponly=False,
        secure=is_prod,
        samesite=samesite,
        path="/",
    )
    return session_user


@router.get("/me", response_model=SessionUserResponse)
def get_me(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> SessionUserResponse:
    """Return the currently authenticated principal from HttpOnly session cookie or Bearer header."""
    return AuthService.to_session_response(principal)


@router.post("/logout", response_model=LogoutResponse)
def logout(
    response: Response,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> LogoutResponse:
    """Revoke active session JTI and clear HttpOnly session and CSRF cookies."""
    if principal.jti:
        get_revocation_store().revoke(principal.jti, expires_at=principal.expires_at)
    settings = get_settings()
    response.delete_cookie(key=settings.auth_cookie_name, path="/")
    response.delete_cookie(key=settings.auth_csrf_cookie_name, path="/")
    return LogoutResponse()
