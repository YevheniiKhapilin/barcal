import sqlite3

import pytest
from fastapi.testclient import TestClient

from barcal.accounts import COOKIE
from barcal.legacy import transfer
from barcal.main import create_app

PASSWORD = "example-test-password"
ENTRY = {
    "grams": 25,
    "product": {
        "barcode": "3017620422003", "name": "Паста",
        "per_100g": {"kcal": 500, "protein": 8, "fat": 30, "carbs": 52},
    },
}


def auth(client, username, password=PASSWORD, route="register"):
    return client.post("/api/auth/" + route, json={"username": username, "password": password},
                       headers={"X-BarCal": "login"})


def register(client, name):
    result = auth(client, name)
    assert result.status_code == 201
    client.headers["X-BarCal"] = result.json()["csrf"]
    return result


def test_private_diary(tmp_path):
    path = tmp_path / "test.db"
    with TestClient(create_app(path)) as client:
        assert client.get("/api/today").status_code == 401
        assert client.post("/api/scan", content=b"").status_code == 401
        assert client.post("/api/entries", json=ENTRY).status_code == 401
        assert client.delete("/api/entries/x").status_code == 401
        assert client.patch("/api/entries/x", json={"grams": 12}).status_code == 401

        first = register(client, "User1")
        assert "httponly" in first.headers["set-cookie"].lower()
        assert "samesite=strict" in first.headers["set-cookie"].lower()
        assert first.headers["cache-control"] == "no-store"
        assert client.get("/api/auth/session").json()["username"] == "user1"
        assert auth(client, "USER1").status_code == 409
        assert auth(client, "user1", "wrong-password", "login").status_code == 401
        saved = client.post("/api/entries", json=ENTRY).json()
        url = "/api/entries/" + saved["entries"][0]["revision"]
        register(client, "user2")
        assert client.get("/api/today").json()["entries"] == []
        assert client.delete(url).status_code == 409
        assert client.patch(url, json={"grams": 80}).status_code == 409
        stale = {"X-BarCal": first.json()["csrf"]}
        assert client.get("/api/today", headers=stale).status_code == 403
        assert client.post("/api/entries", headers=stale, json=ENTRY).status_code == 403
        assert client.post("/api/entries", json={**ENTRY, "user_id": 1}).status_code == 201
        token = client.cookies[COOKIE]
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT COUNT(DISTINCT password_hash) FROM users").fetchone()[0] == 2
            assert db.execute("SELECT digest FROM sessions").fetchone()[0] != token

        assert client.post("/api/auth/logout").status_code == 200
        assert COOKIE not in client.cookies
        assert client.get("/api/today", headers={"Cookie": f"{COOKIE}={token}"}).status_code == 401
        login = auth(client, "user1", route="login")
        assert login.status_code == 200
        client.headers["X-BarCal"] = login.json()["csrf"]
        assert client.get("/api/today").json() == saved
        with sqlite3.connect(path) as db:
            db.execute("UPDATE sessions SET expires = 1")
        assert client.get("/api/today").status_code == 401


def test_validation_and_throttling(tmp_path):
    with TestClient(create_app(tmp_path / "test.db")) as client:
        response = auth(client, "hi", "secret")
        assert response.status_code == 422
        assert "secret" not in response.text
        assert client.post("/api/auth/login", json={"username": "tester", "password": PASSWORD}).status_code == 403
        with sqlite3.connect(tmp_path / "test.db") as db:
            db.executemany("INSERT INTO login_attempts VALUES (?, unixepoch())", [("testclient",)] * 12)
        assert auth(client, "tester").status_code == 429


def test_legacy_requires_local_transfer(tmp_path):
    path = tmp_path / "test.db"
    with TestClient(create_app(path)) as client:
        register(client, "first")
        day = client.get("/api/today").json()["day"]
        client.post("/api/entries", json=ENTRY).raise_for_status()
        with sqlite3.connect(path) as db:
            db.execute("""
                INSERT INTO entries(day,barcode,name,grams,kcal,protein,fat,carbs)
                VALUES (?, '3017620422003', 'Старая запись', 10, 10, 0, 0, 0)
            """, (day,))
        assert len(client.get("/api/today").json()["entries"]) == 1
        register(client, "owner")
        assert transfer(path, "owner") == 1
        with pytest.raises(ValueError):
            transfer(path, "typo", apply=True)
        assert client.get("/api/today").json()["entries"] == []
        assert transfer(path, "Owner", apply=True) == 1
        assert transfer(path, "first", apply=True) == 0
        assert [x["name"] for x in client.get("/api/today").json()["entries"]] == ["Старая запись"]


def test_midnight_in_diary_timezone(tmp_path, monkeypatch):
    from datetime import datetime, timezone

    class Clock:
        instant = datetime(2026, 6, 1, 21, 59, tzinfo=timezone.utc)

        @classmethod
        def now(cls, zone):
            return cls.instant.astimezone(zone)

    monkeypatch.setattr("barcal.diary_api.datetime", Clock)
    with TestClient(create_app(tmp_path / "test.db", timezone="Europe/Berlin")) as client:
        register(client, "tester")
        first = client.post("/api/entries", json=ENTRY).json()
        assert first["day"] == "2026-06-01"
        revision = first["entries"][0]["revision"]

        Clock.instant = Clock.instant.replace(hour=22, minute=0)
        today = client.get("/api/today").json()
        assert today["day"] == "2026-06-02"
        assert today["entries"] == []
        assert client.patch(f"/api/entries/{revision}", json={"grams": 50}).status_code == 409
        assert client.delete(f"/api/entries/{revision}").status_code == 409
