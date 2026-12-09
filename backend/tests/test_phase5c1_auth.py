"""Phase 5C.1 tests for scrypt password login, HttpOnly cookie + CSRF sessions, RBAC, and facility isolation."""

import logging
from fastapi.testclient import TestClient
import pytest

from app.core.auth import UserRole, create_signed_token
from app.core.config import get_settings
from app.models.user import UserCreate
from app.services.auth_service import AuthService
from app.services.assistant_service import _RATE_LIMITER
from tests.conftest import FakeDatabase
from tests.test_phase5a_assistant import TEST_AUTH_SECRET, _seed_ai_test_data


@pytest.fixture(autouse=True)
def reset_5c1_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MONGODB_URI", "mongodb://localhost:27017")
    monkeypatch.setenv("AUTH_SECRET_KEY", TEST_AUTH_SECRET)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()
    _RATE_LIMITER.clear()
    yield
    get_settings.cache_clear()
    _RATE_LIMITER.clear()


def _provision_users(db: FakeDatabase, fac1: str, fac2: str) -> None:
    svc = AuthService(db)
    svc.create_user(
        UserCreate(
            username="admin_op",
            email="admin@medsupply.local",
            full_name="Admin Operator",
            role=UserRole.ADMIN,
            allowed_facility_ids=[],
            password="StrongAdminPassword!123",
        )
    )
    svc.create_user(
        UserCreate(
            username="mgr_fac1",
            email="mgr1@medsupply.local",
            full_name="Facility 1 Manager",
            role=UserRole.FACILITY_MANAGER,
            allowed_facility_ids=[fac1],
            password="StrongMgrPassword!123",
        )
    )
    svc.create_user(
        UserCreate(
            username="inv_fac1",
            email="inv1@medsupply.local",
            full_name="Inventory Operator",
            role=UserRole.INVENTORY_OPERATOR,
            allowed_facility_ids=[fac1],
            password="StrongInvPassword!123",
        )
    )
    svc.create_user(
        UserCreate(
            username="viewer_fac1",
            email="viewer1@medsupply.local",
            full_name="Viewer User",
            role=UserRole.VIEWER,
            allowed_facility_ids=[fac1],
            password="StrongViewerPassword!123",
        )
    )


def test_login_cookie_csrf_logout_and_invalid_credential_uniformity(
    api_client: TestClient,
    fake_db: FakeDatabase,
    caplog: pytest.LogCaptureFixture,
) -> None:
    ids = _seed_ai_test_data(fake_db)
    _provision_users(fake_db, ids["fac_1"], ids["fac_2"])

    # 1. Missing auth on /auth/me -> 401
    assert api_client.get("/api/v1/auth/me").status_code == 401

    # 2. Unknown user vs invalid password return identical 401 message (no user enumeration)
    unknown_resp = api_client.post(
        "/api/v1/auth/login",
        json={"identifier": "nobody@medsupply.local", "password": "StrongAdminPassword!123"},
    )
    bad_pw_resp = api_client.post(
        "/api/v1/auth/login",
        json={"identifier": "admin_op", "password": "WrongPassword!999"},
    )
    assert unknown_resp.status_code == 401
    assert bad_pw_resp.status_code == 401
    assert unknown_resp.json()["error"]["message"] == bad_pw_resp.json()["error"]["message"]

    # 3. Valid login sets HttpOnly session cookie + CSRF cookie and never exposes password_hash/secret
    with caplog.at_level(logging.DEBUG):
        login_resp = api_client.post(
            "/api/v1/auth/login",
            json={"identifier": "admin@medsupply.local", "password": "StrongAdminPassword!123"},
        )
    assert login_resp.status_code == 200
    body = login_resp.json()
    assert body["username"] == "admin_op"
    assert body["role"] == "admin"
    assert "password_hash" not in str(body)
    assert "StrongAdminPassword!123" not in caplog.text
    assert TEST_AUTH_SECRET not in caplog.text

    session_cookie = api_client.cookies.get("medsupply_session")
    csrf_cookie = api_client.cookies.get("medsupply_csrf")
    assert session_cookie
    assert csrf_cookie
    assert "httponly" in login_resp.headers.get("set-cookie", "").lower()

    # 4. Session restoration via /auth/me using cookie
    me_resp = api_client.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["username"] == "admin_op"

    # 5. Mutating cookie request WITHOUT X-CSRF-Token rejected -> 403
    no_csrf = api_client.post("/api/v1/assistant/chat", json={"question": "Critical stock?"})
    assert no_csrf.status_code == 403

    # 6. Mutating cookie request WITH matching X-CSRF-Token succeeds -> 200
    with_csrf = api_client.post(
        "/api/v1/assistant/chat",
        json={"question": "Critical stock?"},
        headers={"X-CSRF-Token": csrf_cookie},
    )
    assert with_csrf.status_code == 200

    # 7. Logout enforces CSRF and clears cookies -> subsequent /auth/me returns 401
    assert api_client.post("/api/v1/auth/logout").status_code == 403
    out_resp = api_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_cookie})
    assert out_resp.status_code == 200
    assert out_resp.json()["status"] == "logged_out"
    assert api_client.get("/api/v1/auth/me").status_code == 401


def test_expired_and_invalid_signature_tokens_rejected(api_client: TestClient) -> None:
    expired = create_signed_token("expired-user", UserRole.ADMIN, [], secret_key=TEST_AUTH_SECRET, ttl_seconds=-10)
    assert api_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

    bad_sig = create_signed_token("user-1", UserRole.ADMIN, [], secret_key="wrong-signing-secret")
    assert api_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {bad_sig}"}).status_code == 401


def test_cookie_sessions_enforce_four_roles_and_facility_isolation(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    ids = _seed_ai_test_data(fake_db)
    _provision_users(fake_db, ids["fac_1"], ids["fac_2"])

    for username, pw, expected_role in [
        ("mgr_fac1", "StrongMgrPassword!123", "facility_manager"),
        ("inv_fac1", "StrongInvPassword!123", "inventory_operator"),
        ("viewer_fac1", "StrongViewerPassword!123", "viewer"),
    ]:
        api_client.cookies.clear()
        l_resp = api_client.post("/api/v1/auth/login", json={"identifier": username, "password": pw})
        assert l_resp.status_code == 200
        assert l_resp.json()["role"] == expected_role
        csrf = api_client.cookies.get("medsupply_csrf")

        # Authorized facility succeeds via cookie + CSRF
        ok_chat = api_client.post(
            "/api/v1/assistant/chat",
            json={"question": "Show stock status", "facility_id": ids["fac_1"]},
            headers={"X-CSRF-Token": csrf},
        )
        assert ok_chat.status_code == 200
        assert ok_chat.json()["authorized_facility_ids"] == [ids["fac_1"]]

        # Unauthorized facility blocked -> 403
        forbid_chat = api_client.post(
            "/api/v1/assistant/chat",
            json={"question": "Show stock status", "facility_id": ids["fac_2"]},
            headers={"X-CSRF-Token": csrf},
        )
        assert forbid_chat.status_code == 403
