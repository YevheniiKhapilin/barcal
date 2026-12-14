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
