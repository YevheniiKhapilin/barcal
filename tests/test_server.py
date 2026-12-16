import pytest
from fastapi.testclient import TestClient

from barcal.main import create_app


def test_local_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("BARCAL_PUBLIC_URL", raising=False)
    with TestClient(create_app(tmp_path / "test.db")) as client:
        assert client.get("/api/server").json() == {"mode": "local", "public_url": None}


def test_public_origin(tmp_path, monkeypatch):
    monkeypatch.setenv("BARCAL_PUBLIC_URL", "https://example.org/")
    with TestClient(create_app(tmp_path / "test.db")) as client:
        assert client.get("/api/server").json() == {
            "mode": "configured", "public_url": "https://example.org"
        }


@pytest.mark.parametrize("value", ["http://example.org", "https://a:b@example.org", "https://example.org/app"])
def test_invalid_origin(monkeypatch, value):
    monkeypatch.setenv("BARCAL_PUBLIC_URL", value)
    with pytest.raises(ValueError):
        create_app()


def test_health_detects_missing_database_and_recovers(tmp_path):
    db = tmp_path / "test.db"
    with TestClient(create_app(db)) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        moved = db.rename(tmp_path / "moved.db")
        unavailable = client.get("/healthz")
        assert unavailable.status_code == 503
        assert unavailable.json() == {"status": "unavailable"}
        assert unavailable.headers["cache-control"] == "no-store"
        result = client.post("/api/auth/login", headers={"X-BarCal": "login"},
                             json={"username": "tester", "password": "test-password"})
        assert result.status_code == 503
        assert str(db) not in result.text
        assert not db.exists()
        moved.rename(db)
        assert client.get("/healthz").status_code == 200


def test_public_cookie_is_secure(tmp_path, monkeypatch):
    monkeypatch.setenv("BARCAL_PUBLIC_URL", "https://barcal.example.org")
    with TestClient(create_app(tmp_path / "test.db")) as client:
        result = client.post("/api/auth/register", headers={"X-BarCal": "login"},
                             json={"username": "tester", "password": "test-password"})
        assert result.status_code == 201
        assert "secure" in result.headers["set-cookie"].lower()
        assert client.get("/api/today").status_code == 401
