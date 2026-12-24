from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from conduit.core.database import get_session
from conduit.main import app


def test_health_reports_running_commit(client, monkeypatch):
    monkeypatch.setenv("APP_COMMIT", "abc123")
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "commit": "abc123"}


def test_health_is_unavailable_without_database(client):
    unreachable = create_engine("postgresql+psycopg://conduit:conduit@127.0.0.1:1/conduit", connect_args={"connect_timeout": 2})
    app.dependency_overrides[get_session] = lambda: Session(unreachable)
    response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"
