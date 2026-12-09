"""Phase 5C.3.2 security hardening tests: procurement auth/idempotency, read RBAC, login throttling, jti revocation, rate limiter, and prod config."""

from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
import pytest

from app.core.auth import UserRole, create_signed_token, verify_signed_token
from app.core.config import get_settings
from app.core.exceptions import RateLimitError, ServiceUnavailableError, TransactionUnsupportedError
from app.core.rate_limiter import MemoryRateLimiter, RedisRateLimiter
from app.main import create_app
from app.models.user import UserCreate
from app.services.auth_service import AuthService
from app.services.seed_service import SeedService
from tests.conftest import FakeDatabase


def _set_secret(monkeypatch: pytest.MonkeyPatch, secret: str = "phase5c32-strong-test-secret-key") -> str:
    monkeypatch.setenv("AUTH_SECRET_KEY", secret)
    get_settings.cache_clear()
    return secret


def _auth_header(
    role: UserRole,
    secret: str,
    actor_id: str = "test-actor",
    facilities: list[str] | None = None,
) -> dict[str, str]:
    token = create_signed_token(
        actor_id=actor_id,
        role=role,
        allowed_facility_ids=facilities or [],
        secret_key=secret,
    )
    return {"Authorization": f"Bearer {token}"}


def test_procurement_plan_rbac_idempotency_and_transaction_fail_closed(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = _set_secret(monkeypatch)
    SeedService(fake_db).seed_all()
    fac = fake_db.facilities.find_one({"code": "FAC-001"})
    assert fac is not None
    fac_id = str(fac["_id"])

    # Unauthenticated -> 401
    assert api_client.post("/api/v1/procurement/plan", json={}).status_code == 401

    # Non-admin roles -> 403
    for role in (UserRole.FACILITY_MANAGER, UserRole.INVENTORY_OPERATOR, UserRole.VIEWER):
        resp = api_client.post(
            "/api/v1/procurement/plan",
            json={},
            headers={**_auth_header(role, secret, facilities=[fac_id]), "Idempotency-Key": "proc-key-role-1"},
        )
        assert resp.status_code == 403

    admin_headers = _auth_header(UserRole.ADMIN, secret, actor_id="admin-nilesh")

    # Missing Idempotency-Key -> 422
    assert api_client.post("/api/v1/procurement/plan", json={}, headers=admin_headers).status_code == 422

    # Invalid Idempotency-Key -> 422
    assert (
        api_client.post(
            "/api/v1/procurement/plan",
            json={},
            headers={**admin_headers, "Idempotency-Key": "bad"},
        ).status_code
        == 422
    )

    # Authorized ADMIN call succeeds and records audit + idempotency
    first = api_client.post(
        "/api/v1/procurement/plan",
        json={"planning_horizon_days": 14},
        headers={**admin_headers, "Idempotency-Key": "proc-idem-key-001"},
    )
    assert first.status_code == 200
    body = first.json()
    assert body["data_label"] == "SIMULATED"
    audit_count_after_first = fake_db.audit_logs.count_documents({"entity_type": "procurement_plan"})
    assert audit_count_after_first == 1
    audit_doc = fake_db.audit_logs.find_one({"entity_type": "procurement_plan"})
    assert audit_doc["actor"] == "admin-nilesh"

    # Same key + same payload replays cached response without duplicate audit log
    replay = api_client.post(
        "/api/v1/procurement/plan",
        json={"planning_horizon_days": 14},
        headers={**admin_headers, "Idempotency-Key": "proc-idem-key-001"},
    )
    assert replay.status_code == 200
    assert replay.json()["run_id"] == body["run_id"]
    assert fake_db.audit_logs.count_documents({"entity_type": "procurement_plan"}) == 1

    # Same key + different payload -> 409 Conflict
    conflict = api_client.post(
        "/api/v1/procurement/plan",
        json={"planning_horizon_days": 30},
        headers={**admin_headers, "Idempotency-Key": "proc-idem-key-001"},
    )
    assert conflict.status_code == 409

    # Fail closed 503 if transactions unsupported
    def _fail_tx(*_args, **_kwargs):
        raise TransactionUnsupportedError("No replica set")

    monkeypatch.setattr("app.services.procurement_service.run_in_transaction", _fail_tx)
    tx_fail = api_client.post(
        "/api/v1/procurement/plan",
        json={"planning_horizon_days": 14},
        headers={**admin_headers, "Idempotency-Key": "proc-idem-key-002"},
    )
    assert tx_fail.status_code == 503


def test_operational_read_routers_enforce_auth_and_facility_isolation(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = _set_secret(monkeypatch)
    SeedService(fake_db).seed_all()
    fac1 = str(fake_db.facilities.find_one({"code": "FAC-001"})["_id"])
    fac2 = str(fake_db.facilities.find_one({"code": "FAC-002"})["_id"])
    med1 = str(fake_db.medicines.find_one({"sku": "MED-001"})["_id"])

    # Public health checks stay accessible
    assert api_client.get("/api/v1/health").status_code == 200
    assert api_client.get("/api/v1/assistant/health").status_code == 200

    # Unauthenticated operational reads -> 401
    for path in (
        "/api/v1/analytics/overview",
        "/api/v1/analytics/inventory",
        f"/api/v1/analytics/inventory/{fac1}",
        f"/api/v1/analytics/medicine/{med1}",
        "/api/v1/analytics/consumption",
        "/api/v1/expiry/overview",
        "/api/v1/expiry/batches",
        "/api/v1/expiry/critical",
        "/api/v1/facilities",
        "/api/v1/inventory",
        f"/api/v1/inventory/{fac1}",
        "/api/v1/medicines",
        "/api/v1/procurement/summary",
        "/api/v1/procurement/recommendations",
        "/api/v1/surplus/overview",
        "/api/v1/surplus/facilities",
    ):
        assert api_client.get(path).status_code == 401, f"Expected 401 for {path}"

    # Empty facility scope for non-admin fails closed with 403
    empty_mgr = _auth_header(UserRole.FACILITY_MANAGER, secret, actor_id="empty-mgr", facilities=[])
    assert api_client.get("/api/v1/facilities", headers=empty_mgr).status_code == 403
    assert api_client.get("/api/v1/analytics/overview", headers=empty_mgr).status_code == 403

    # Non-admin scoped to fac1 sees only fac1 data across all routers
    for role in (UserRole.FACILITY_MANAGER, UserRole.INVENTORY_OPERATOR, UserRole.VIEWER):
        scoped = _auth_header(role, secret, actor_id=f"user-{role.value}", facilities=[fac1])
        fac_list = api_client.get("/api/v1/facilities", headers=scoped)
        assert fac_list.status_code == 200
        assert fac_list.json()["total"] == 1
        assert fac_list.json()["items"][0]["id"] == fac1

        ov = api_client.get("/api/v1/analytics/overview", headers=scoped)
        assert ov.status_code == 200
        assert ov.json()["total_facilities"] == 1

        inv_list = api_client.get("/api/v1/inventory", headers=scoped)
        assert inv_list.status_code == 200
        assert all(i["facility_id"] == fac1 for i in inv_list.json()["items"])

        exp_list = api_client.get("/api/v1/expiry/batches", headers=scoped)
        assert exp_list.status_code == 200
        assert all(b["facility_id"] == fac1 for b in exp_list.json()["items"])

        sur_list = api_client.get("/api/v1/surplus/facilities?only_surplus=false", headers=scoped)
        assert sur_list.status_code == 200
        assert all(s["facility_id"] == fac1 for s in sur_list.json()["items"])

        proc_list = api_client.get("/api/v1/procurement/recommendations", headers=scoped)
        assert proc_list.status_code == 200
        assert all(p["facility_id"] == fac1 for p in proc_list.json()["items"])

        # Cross-facility requests -> 403
        assert api_client.get(f"/api/v1/inventory/{fac2}", headers=scoped).status_code == 403
        assert api_client.get(f"/api/v1/analytics/inventory/{fac2}", headers=scoped).status_code == 403
        assert api_client.get(f"/api/v1/expiry/batches?facility_id={fac2}", headers=scoped).status_code == 403
        assert api_client.get(f"/api/v1/surplus/facilities?facility_id={fac2}", headers=scoped).status_code == 403
        assert api_client.get(f"/api/v1/procurement/recommendations?facility_id={fac2}", headers=scoped).status_code == 403


def test_login_brute_force_protection_and_jti_logout_revocation(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = _set_secret(monkeypatch)
    monkeypatch.setenv("AUTH_LOGIN_RATE_LIMIT", "3")
    monkeypatch.setenv("AUTH_LOGIN_RATE_WINDOW_SECONDS", "60")
    get_settings.cache_clear()

    AuthService(fake_db).create_user(
        UserCreate(
            username="sec_admin",
            email="sec_admin@medsupply.local",
            full_name="Security Admin",
            role=UserRole.ADMIN,
            password="StrongPassword!123",
        )
    )

    # 3 failed login attempts return uniform 401; 4th returns 429 with Retry-After
    for _ in range(3):
        r = api_client.post("/api/v1/auth/login", json={"identifier": "sec_admin", "password": "WrongPassword!123"})
        assert r.status_code == 401
    throttled = api_client.post("/api/v1/auth/login", json={"identifier": "sec_admin", "password": "WrongPassword!123"})
    assert throttled.status_code == 429
    assert "Retry-After" in throttled.headers

    # Different username succeeds and issues token with jti
    AuthService(fake_db).create_user(
        UserCreate(
            username="sec_viewer",
            email="sec_viewer@medsupply.local",
            full_name="Security Viewer",
            role=UserRole.VIEWER,
            allowed_facility_ids=["FAC-001"],
            password="StrongPassword!456",
        )
    )
    login_resp = api_client.post("/api/v1/auth/login", json={"identifier": "sec_viewer", "password": "StrongPassword!456"})
    assert login_resp.status_code == 200
    session_cookie = login_resp.cookies.get("medsupply_session")
    csrf_cookie = login_resp.cookies.get("medsupply_csrf")
    assert session_cookie and csrf_cookie

    principal = verify_signed_token(session_cookie, secret_key=secret)
    assert principal.jti is not None

    # Session works before logout
    assert api_client.get("/api/v1/auth/me").status_code == 200

    # Logout revokes jti in shared Mongo store
    logout_resp = api_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_cookie})
    assert logout_resp.status_code == 200
    assert fake_db.revoked_tokens.find_one({"jti": principal.jti}) is not None

    # Replaying the captured session cookie or Bearer token after logout -> 401
    replay_bearer = api_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {session_cookie}"})
    assert replay_bearer.status_code == 401
    replay_cookie = api_client.get("/api/v1/facilities", cookies={"medsupply_session": session_cookie})
    assert replay_cookie.status_code == 401


def test_rate_limiter_memory_and_mocked_redis_fail_closed() -> None:
    mem = MemoryRateLimiter()
    mem.check("auth_login", "127.0.0.1:alice", max_requests=2, window_seconds=60)
    mem.check("auth_login", "127.0.0.1:alice", max_requests=2, window_seconds=60)
    with pytest.raises(RateLimitError):
        mem.check("auth_login", "127.0.0.1:alice", max_requests=2, window_seconds=60)

    class _FakeRedisClient:
        def __init__(self) -> None:
            self.counts: dict[str, int] = {}

        def eval(self, _script: str, _numkeys: int, key: str, max_req: int, window: int):
            self.counts[key] = self.counts.get(key, 0) + 1
            allowed = 1 if self.counts[key] <= int(max_req) else 0
            return [allowed, int(window)]

    redis_ok = RedisRateLimiter("redis://localhost:6379/0", fail_closed=True, client=_FakeRedisClient())
    redis_ok.check("ai_assistant", "actor-1", max_requests=1, window_seconds=60)
    with pytest.raises(RateLimitError):
        redis_ok.check("ai_assistant", "actor-1", max_requests=1, window_seconds=60)

    class _DownRedisClient:
        def eval(self, *_args, **_kwargs):
            raise ConnectionError("Redis unreachable")

    redis_down_prod = RedisRateLimiter("redis://localhost:6379/0", fail_closed=True, client=_DownRedisClient())
    with pytest.raises(ServiceUnavailableError):
        redis_down_prod.check("ai_assistant", "actor-1", max_requests=5, window_seconds=60)


def test_production_config_hardening_validates_secret_and_disables_docs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("AUTH_SECRET_KEY", "short")
    get_settings.cache_clear()
    with pytest.raises(ValueError):
        create_app()

    monkeypatch.setenv("AUTH_SECRET_KEY", "a-very-strong-production-secret-key-32chars")
    get_settings.cache_clear()
    prod_app = create_app()
    assert prod_app.docs_url is None
    assert prod_app.redoc_url is None
    assert prod_app.openapi_url is None
    with TestClient(prod_app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404

    # Restore dev settings cache
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
