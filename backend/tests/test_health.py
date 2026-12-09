"""Tests for the /api/v1/health endpoint including MongoDB unavailable scenarios."""

from fastapi.testclient import TestClient
import pytest

from app.core.database import db_manager
from app.main import create_app


def test_health_ok_when_database_connected(api_client: TestClient) -> None:
    response = api_client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["app_name"] == "MedSupply"
    assert body["database_connected"] is True


def test_health_degraded_when_database_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db_manager, "ping", lambda: False)
    monkeypatch.setattr(db_manager, "ensure_indexes", lambda: (_ for _ in ()).throw(RuntimeError("DB down")))
    monkeypatch.setattr(db_manager, "close", lambda: None)

    app = create_app()
    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["database_connected"] is False
