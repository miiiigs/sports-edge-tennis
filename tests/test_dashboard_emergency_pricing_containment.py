"""Emergency guard tests: no database, provider calls, or deployment."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sports_edge_tennis.dashboard import basic_access, pricing_containment as gate


def test_halt_gate_after_auth_preserves_history(monkeypatch):
    monkeypatch.setenv("TENNIS_DASHBOARD_BASIC_AUTH_ENABLED", "1")
    monkeypatch.setenv("TENNIS_DASHBOARD_BASIC_AUTH_USERNAME", "test")
    monkeypatch.setenv("TENNIS_DASHBOARD_BASIC_AUTH_PASSWORD", "local-test-password")
    monkeypatch.setattr(basic_access, "_is_railway", lambda: True)
    monkeypatch.setattr(gate, "_publication_enabled", lambda: False)
    app = FastAPI()
    for path in gate.OFFER_ROUTES | {"/bet-history", "/model-pick-results", "/healthz"}:
        app.add_api_route(path, lambda: {"historical": True}, methods=["GET"])
    basic_access.install_production_basic_auth(app)
    client = TestClient(app)
    assert client.get("/today").status_code == 401
    auth = ("test", "local-test-password")
    for path in gate.OFFER_ROUTES:
        response = client.get(path, auth=auth)
        assert response.status_code == 503
        assert "no-store" in response.headers["cache-control"]
        assert response.headers.get("location") is None
        if path.startswith("/api/"):
            assert response.json()["actionable"] is False
        else:
            assert "historical record" in response.text
    assert client.get("/today/", auth=auth).status_code == 503
    for path in ("/bet-history", "/model-pick-results", "/healthz"):
        assert client.get(path, auth=auth).status_code == 200
    monkeypatch.setattr(gate, "_publication_enabled", lambda: True)
    assert client.get("/today", auth=auth).status_code == 200


def test_missing_database_fails_closed(monkeypatch):
    monkeypatch.delenv("TENNIS_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert gate.offer_routes_allowed("/today") is False
    assert gate.offer_routes_allowed("/bet-history") is True


def test_halt_or_unavailable_state_during_route_discards_constructed_response(monkeypatch):
    """Exercise the real production middleware with deterministic route timing."""
    monkeypatch.setenv("TENNIS_DASHBOARD_BASIC_AUTH_ENABLED", "1")
    monkeypatch.setenv("TENNIS_DASHBOARD_BASIC_AUTH_USERNAME", "test")
    monkeypatch.setenv("TENNIS_DASHBOARD_BASIC_AUTH_PASSWORD", "local-test-password")
    monkeypatch.setattr(basic_access, "_is_railway", lambda: True)
    state = {"enabled": True, "checks": 0}
    def enabled():
        state["checks"] += 1
        return state["enabled"]
    monkeypatch.setattr(gate, "_publication_enabled", enabled)
    app = FastAPI()
    def constructed():
        state["enabled"] = False
        return {"synthetic_actionable_marker": True}
    for path in gate.OFFER_ROUTES:
        app.add_api_route(path, constructed, methods=["GET"])
    app.add_api_route("/bet-history", lambda: {"history": True}, methods=["GET"])
    basic_access.install_production_basic_auth(app)
    client = TestClient(app)
    auth = ("test", "local-test-password")
    for path in sorted(gate.OFFER_ROUTES):
        state.update(enabled=True, checks=0)
        response = client.get(path, auth=auth)
        assert state["checks"] == 2
        assert response.status_code == 503
        assert "synthetic_actionable_marker" not in response.text
        assert "no-store" in response.headers["cache-control"]
        if path.startswith("/api/"):
            assert response.json()["actionable"] is False
    assert client.get("/bet-history", auth=auth).json() == {"history": True}
    assert state["checks"] == 2
