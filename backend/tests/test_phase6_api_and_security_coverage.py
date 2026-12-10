"""Phase 6 meaningful backend tests for medicines, audit RBAC, facility isolation, and admin user edge cases."""

from fastapi.testclient import TestClient
import pytest

from app.core.auth import UserRole
from app.core.config import get_settings
from app.core.rate_limiter import reset_rate_limiter_cache
from app.models.user import UserCreate
from app.services.auth_service import AuthService
from tests.conftest import FakeDatabase
from tests.test_phase5a_assistant import TEST_AUTH_SECRET, _seed_ai_test_data


@pytest.fixture(autouse=True)
def reset_phase6_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MONGODB_URI", "mongodb://localhost:27017")
    monkeypatch.setenv("AUTH_SECRET_KEY", TEST_AUTH_SECRET)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()
    reset_rate_limiter_cache()
    yield
    get_settings.cache_clear()
    reset_rate_limiter_cache()


def _login(client: TestClient, identifier: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"identifier": identifier, "password": password})
    assert resp.status_code == 200, resp.text
    csrf = client.cookies.get("medsupply_csrf")
    assert csrf
    return csrf


def test_medicines_facilities_and_admin_rbac_boundaries(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    ids = _seed_ai_test_data(fake_db)
    svc = AuthService(fake_db)
    svc.create_user(
        UserCreate(
            username="admin_p6",
            email="admin_p6@medsupply.local",
            role=UserRole.ADMIN,
            password="StrongAdminPassword!123",
        )
    )
    svc.create_user(
        UserCreate(
            username="viewer_p6",
            email="viewer_p6@medsupply.local",
            role=UserRole.VIEWER,
            allowed_facility_ids=[ids["fac_1"]],
            password="StrongViewerPassword!123",
        )
    )

    # Unauthenticated access rejected
    assert api_client.get("/api/v1/medicines").status_code == 401
    assert api_client.get("/api/v1/facilities").status_code == 401
    assert api_client.get("/api/v1/admin/users").status_code == 401

    # Viewer can read medicines and own facility only; blocked from admin users & fac_2
    v_csrf = _login(api_client, "viewer_p6", "StrongViewerPassword!123")
    meds_resp = api_client.get("/api/v1/medicines")
    assert meds_resp.status_code == 200
    assert meds_resp.json()["total"] >= 1

    fac_resp = api_client.get("/api/v1/facilities")
    assert fac_resp.status_code == 200
    assert [f["id"] for f in fac_resp.json()["items"]] == [ids["fac_1"]]

    assert api_client.get("/api/v1/admin/users").status_code == 403
    assert api_client.get(f"/api/v1/inventory/{ids['fac_1']}").status_code == 200
    assert api_client.get(f"/api/v1/inventory/{ids['fac_2']}").status_code == 403

    # Admin can read admin users and all facilities
    api_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": v_csrf})
    _login(api_client, "admin_p6", "StrongAdminPassword!123")
    admin_users = api_client.get("/api/v1/admin/users")
    assert admin_users.status_code == 200
    assert admin_users.json()["total"] >= 2
    assert api_client.get("/api/v1/facilities").json()["total"] >= 2
    assert api_client.get(f"/api/v1/inventory/{ids['fac_2']}").status_code == 200


def test_admin_self_disable_and_unknown_user_edge_cases(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    _seed_ai_test_data(fake_db)
    svc = AuthService(fake_db)
    admin = svc.create_user(
        UserCreate(
            username="admin_edge",
            email="admin_edge@medsupply.local",
            role=UserRole.ADMIN,
            password="StrongAdminPassword!123",
        )
    )
    csrf = _login(api_client, "admin_edge", "StrongAdminPassword!123")

    # Admin cannot disable or reject self
    self_dis = api_client.post(
        f"/api/v1/admin/users/{admin.actor_id}/disable",
        headers={"X-CSRF-Token": csrf},
        json={"reason": "Self disable test"},
    )
    assert self_dis.status_code == 403

    self_rej = api_client.post(
        f"/api/v1/admin/users/{admin.actor_id}/reject",
        headers={"X-CSRF-Token": csrf},
        json={"reason": "Self reject test"},
    )
    assert self_rej.status_code == 403

    # Unknown user returns 404
    missing = api_client.post(
        "/api/v1/admin/users/000000000000000000000000/approve",
        headers={"X-CSRF-Token": csrf},
        json={"role": "viewer", "allowed_facility_ids": []},
    )
    assert missing.status_code == 404
