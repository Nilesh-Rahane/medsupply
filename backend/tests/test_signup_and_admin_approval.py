"""Tests for public signup, server-enforced defaults, admin approval workflow, status enforcement, and audit logging."""

import logging
from fastapi.testclient import TestClient
import pytest

from app.core.auth import UserRole
from app.core.config import get_settings
from app.core.rate_limiter import reset_rate_limiter_cache
from app.models.user import AccountStatus, UserCreate
from app.services.assistant_service import _RATE_LIMITER
from app.services.auth_service import AuthService
from tests.conftest import FakeDatabase
from tests.test_phase5a_assistant import TEST_AUTH_SECRET, _seed_ai_test_data


@pytest.fixture(autouse=True)
def reset_signup_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MONGODB_URI", "mongodb://localhost:27017")
    monkeypatch.setenv("AUTH_SECRET_KEY", TEST_AUTH_SECRET)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("AUTH_SIGNUP_RATE_LIMIT", "10")
    get_settings.cache_clear()
    reset_rate_limiter_cache()
    _RATE_LIMITER.clear()
    yield
    get_settings.cache_clear()
    reset_rate_limiter_cache()
    _RATE_LIMITER.clear()


def _create_admin(db: FakeDatabase) -> dict:
    svc = AuthService(db)
    admin = svc.create_user(
        UserCreate(
            username="admin_op",
            email="admin@medsupply.local",
            full_name="Admin Operator",
            role=UserRole.ADMIN,
            allowed_facility_ids=[],
            password="StrongAdminPassword!123",
        )
    )
    return {"actor_id": admin.actor_id, "username": admin.username}


def _login_as(client: TestClient, identifier: str, password: str) -> str:
    resp = client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
    )
    assert resp.status_code == 200, resp.text
    csrf = client.cookies.get("medsupply_csrf")
    assert csrf
    return csrf


def test_public_signup_defaults_and_escalation_prevention(
    api_client: TestClient,
    fake_db: FakeDatabase,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _seed_ai_test_data(fake_db)

    with caplog.at_level(logging.DEBUG):
        resp = api_client.post(
            "/api/v1/auth/signup",
            json={
                "full_name": "Dr. Priya Nair",
                "organization": "Metro General Hospital",
                "email": "  Priya.Nair@Hospital.ORG ",
                "password": "StrongSignupPassword!123",
                "confirm_password": "StrongSignupPassword!123",
                # Attempt privilege and status escalation
                "role": "admin",
                "status": "approved",
                "is_active": True,
                "allowed_facility_ids": ["fac-1", "fac-2"],
                "is_admin": True,
            },
        )

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["email"] == "priya.nair@hospital.org"
    assert body["role"] == "viewer"
    assert body["account_status"] == "pending"
    assert "pending administrator approval" in body["message"].lower()
    assert "password_hash" not in str(body)
    assert "StrongSignupPassword!123" not in caplog.text
    assert not api_client.cookies.get("medsupply_session")

    stored = fake_db.users.find_one({"email": "priya.nair@hospital.org"})
    assert stored is not None
    assert stored["role"] == "viewer"
    assert stored["status"] == "pending"
    assert stored["is_active"] is False
    assert stored["allowed_facility_ids"] == []
    assert stored["organization"] == "Metro General Hospital"
    assert stored["password_hash"].startswith("scrypt$")

    # Audit log created
    audit = fake_db.audit_logs.find_one({"action": "USER_REGISTERED"})
    assert audit is not None
    assert audit["after_state"]["role"] == "viewer"
    assert audit["after_state"]["status"] == "pending"


def test_duplicate_email_and_invalid_signup_input(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    _seed_ai_test_data(fake_db)

    valid_payload = {
        "full_name": "Dr. Asha Rao",
        "organization": "City Care Clinic",
        "email": "asha.rao@citycare.org",
        "password": "StrongSignupPassword!123",
        "confirm_password": "StrongSignupPassword!123",
    }
    first = api_client.post("/api/v1/auth/signup", json=valid_payload)
    assert first.status_code == 201

    dup = api_client.post(
        "/api/v1/auth/signup",
        json={**valid_payload, "email": "ASHA.RAO@CITYCARE.ORG"},
    )
    assert dup.status_code == 409

    # Mismatched passwords
    mismatch = api_client.post(
        "/api/v1/auth/signup",
        json={
            **valid_payload,
            "email": "other@citycare.org",
            "confirm_password": "DifferentPassword!123",
        },
    )
    assert mismatch.status_code == 422

    # Short password
    short_pw = api_client.post(
        "/api/v1/auth/signup",
        json={
            **valid_payload,
            "email": "short@citycare.org",
            "password": "short",
            "confirm_password": "short",
        },
    )
    assert short_pw.status_code == 422

    # Invalid email
    bad_email = api_client.post(
        "/api/v1/auth/signup",
        json={**valid_payload, "email": "not-an-email"},
    )
    assert bad_email.status_code == 422


def test_pending_account_login_blocked_until_admin_approves_with_facility_scope(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    ids = _seed_ai_test_data(fake_db)
    admin = _create_admin(fake_db)

    signup_resp = api_client.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "Kiran Mehta",
            "organization": "District Hospital",
            "email": "kiran@district.org",
            "password": "StrongSignupPassword!123",
            "confirm_password": "StrongSignupPassword!123",
        },
    )
    assert signup_resp.status_code == 201

    # Pending user cannot log in even with correct password
    pending_login = api_client.post(
        "/api/v1/auth/login",
        json={"identifier": "kiran@district.org", "password": "StrongSignupPassword!123"},
    )
    assert pending_login.status_code == 403
    assert "pending administrator approval" in pending_login.json()["error"]["message"].lower()
    assert not api_client.cookies.get("medsupply_session")

    # Admin logs in and lists pending users
    csrf = _login_as(api_client, "admin_op", "StrongAdminPassword!123")
    list_resp = api_client.get("/api/v1/admin/users?status=pending")
    assert list_resp.status_code == 200
    items = list_resp.json()["items"]
    assert len(items) == 1
    pending_id = items[0]["id"]
    assert items[0]["organization"] == "District Hospital"
    assert "password_hash" not in str(items[0])

    # Unknown facility ID must be rejected
    bad_fac = api_client.post(
        f"/api/v1/admin/users/{pending_id}/approve",
        headers={"X-CSRF-Token": csrf},
        json={"role": "facility_manager", "allowed_facility_ids": ["nonexistent-fac"]},
    )
    assert bad_fac.status_code == 422

    # Admin cannot approve self
    self_approve = api_client.post(
        f"/api/v1/admin/users/{admin['actor_id']}/approve",
        headers={"X-CSRF-Token": csrf},
        json={"role": "admin", "allowed_facility_ids": []},
    )
    assert self_approve.status_code == 403

    # Admin approves user with facility_manager role and fac_1 only
    approve_resp = api_client.post(
        f"/api/v1/admin/users/{pending_id}/approve",
        headers={"X-CSRF-Token": csrf},
        json={
            "role": "facility_manager",
            "allowed_facility_ids": [ids["fac_1"]],
            "notes": "Verified hospital credentials",
        },
    )
    assert approve_resp.status_code == 200, approve_resp.text
    approved_user = approve_resp.json()["user"]
    assert approved_user["status"] == "approved"
    assert approved_user["role"] == "facility_manager"
    assert approved_user["allowed_facility_ids"] == [ids["fac_1"]]

    # Audit log recorded for approval
    assert fake_db.audit_logs.find_one({"action": "USER_APPROVED", "entity_id": pending_id}) is not None

    # Logout admin, then approved user logs in and verifies facility scope
    api_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    user_csrf = _login_as(api_client, "kiran@district.org", "StrongSignupPassword!123")

    # Non-admin cannot access admin user management
    non_admin_list = api_client.get("/api/v1/admin/users")
    assert non_admin_list.status_code == 403
    non_admin_approve = api_client.post(
        f"/api/v1/admin/users/{pending_id}/approve",
        headers={"X-CSRF-Token": user_csrf},
        json={"role": "admin", "allowed_facility_ids": []},
    )
    assert non_admin_approve.status_code == 403

    # Facility isolation: fac_1 allowed, fac_2 forbidden
    assert api_client.get(f"/api/v1/inventory/{ids['fac_1']}").status_code == 200
    assert api_client.get(f"/api/v1/inventory/{ids['fac_2']}").status_code == 403


def test_admin_rejection_and_disabled_session_invalidation(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    ids = _seed_ai_test_data(fake_db)
    _create_admin(fake_db)

    # Create two signups: one to reject, one to approve then disable
    api_client.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "Rejected User",
            "organization": "Unknown Clinic",
            "email": "reject.me@clinic.org",
            "password": "StrongSignupPassword!123",
            "confirm_password": "StrongSignupPassword!123",
        },
    )
    api_client.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "Active Then Disabled",
            "organization": "Regional Hub",
            "email": "disable.me@hub.org",
            "password": "StrongSignupPassword!123",
            "confirm_password": "StrongSignupPassword!123",
        },
    )

    admin_csrf = _login_as(api_client, "admin_op", "StrongAdminPassword!123")
    users = api_client.get("/api/v1/admin/users?status=pending").json()["items"]
    by_email = {u["email"]: u["id"] for u in users}

    # Reject first user
    rej_resp = api_client.post(
        f"/api/v1/admin/users/{by_email['reject.me@clinic.org']}/reject",
        headers={"X-CSRF-Token": admin_csrf},
        json={"reason": "Unable to verify organization"},
    )
    assert rej_resp.status_code == 200
    assert rej_resp.json()["user"]["status"] == "rejected"
    assert fake_db.audit_logs.find_one({"action": "USER_REJECTED", "entity_id": by_email["reject.me@clinic.org"]}) is not None

    # Approve second user
    app_resp = api_client.post(
        f"/api/v1/admin/users/{by_email['disable.me@hub.org']}/approve",
        headers={"X-CSRF-Token": admin_csrf},
        json={"role": "viewer", "allowed_facility_ids": [ids["fac_1"]]},
    )
    assert app_resp.status_code == 200

    # Rejected user cannot log in
    api_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": admin_csrf})
    rej_login = api_client.post(
        "/api/v1/auth/login",
        json={"identifier": "reject.me@clinic.org", "password": "StrongSignupPassword!123"},
    )
    assert rej_login.status_code == 403
    assert "not approved" in rej_login.json()["error"]["message"].lower()

    # Approved user logs in and captures active session cookie
    _login_as(api_client, "disable.me@hub.org", "StrongSignupPassword!123")
    active_session_cookie = api_client.cookies.get("medsupply_session")
    assert active_session_cookie
    assert api_client.get("/api/v1/auth/me").status_code == 200

    # Admin disables the user using a separate client cookie jar
    admin_client = TestClient(api_client.app)
    admin_csrf_2 = _login_as(admin_client, "admin_op", "StrongAdminPassword!123")
    dis_resp = admin_client.post(
        f"/api/v1/admin/users/{by_email['disable.me@hub.org']}/disable",
        headers={"X-CSRF-Token": admin_csrf_2},
        json={"reason": "Account deactivated"},
    )
    assert dis_resp.status_code == 200
    assert dis_resp.json()["user"]["status"] == "disabled"
    assert fake_db.audit_logs.find_one({"action": "USER_DISABLED", "entity_id": by_email["disable.me@hub.org"]}) is not None

    # Existing active session cookie of disabled user is immediately rejected!
    assert api_client.get("/api/v1/auth/me").status_code == 401

    # Disabled user cannot log in again
    dis_login = api_client.post(
        "/api/v1/auth/login",
        json={"identifier": "disable.me@hub.org", "password": "StrongSignupPassword!123"},
    )
    assert dis_login.status_code == 403
    assert "disabled" in dis_login.json()["error"]["message"].lower()


def test_legacy_user_without_status_field_remains_compatible(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    _seed_ai_test_data(fake_db)
    _create_admin(fake_db)
    # Simulate legacy user document created before status field existed
    for doc in fake_db.users._docs:
        if doc.get("username") == "admin_op":
            doc.pop("status", None)

    resp = api_client.post(
        "/api/v1/auth/login",
        json={"identifier": "admin_op", "password": "StrongAdminPassword!123"},
    )
    assert resp.status_code == 200
    assert resp.json()["role"] == "admin"


def test_signup_rate_limiting_enforced(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_ai_test_data(fake_db)
    monkeypatch.setenv("AUTH_SIGNUP_RATE_LIMIT", "2")
    get_settings.cache_clear()
    reset_rate_limiter_cache()

    payload = {
        "full_name": "Rate Test",
        "organization": "Test Org",
        "email": "ratelimit@test.org",
        "password": "StrongSignupPassword!123",
        "confirm_password": "StrongSignupPassword!123",
    }
    # 1st succeeds, 2nd hits duplicate email (409), 3rd hits rate limit (429)
    assert api_client.post("/api/v1/auth/signup", json=payload).status_code == 201
    assert api_client.post("/api/v1/auth/signup", json=payload).status_code == 409
    third = api_client.post("/api/v1/auth/signup", json=payload)
    assert third.status_code == 429
