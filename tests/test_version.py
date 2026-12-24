from importlib.metadata import version as installed_version

from conduit.api import version
from conduit.main import app


def test_version_router_exposes_get_version(record_property):
    record_property("wi", "add-app-version#1.1")
    paths = {(route.path, tuple(sorted(route.methods))) for route in version.router.routes}
    assert ("/version", ("GET",)) in paths


def test_version_router_returns_installed_package_version(record_property):
    record_property("wi", "add-app-version#1.1")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    isolated = FastAPI()
    isolated.include_router(version.router)
    response = TestClient(isolated).get("/version")
    assert response.status_code == 200
    assert response.json() == {"version": installed_version("conduit-api")}


def test_version_router_is_mounted_under_api_prefix(record_property):
    record_property("wi", "add-app-version#1.2")
    paths = {route.path for route in app.routes}
    assert "/api/version" in paths
    assert "/api/health" in paths


def test_get_api_version_returns_200_and_version(client, record_property):
    record_property("wi", "add-app-version#1.3")
    response = client.get("/api/version")
    assert response.status_code == 200
    assert response.json() == {"version": "0.1.0"}


def test_health_still_works_alongside_version(client, monkeypatch, record_property):
    record_property("wi", "add-app-version#1.3")
    monkeypatch.setenv("APP_COMMIT", "abc123")
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "commit": "abc123"}
