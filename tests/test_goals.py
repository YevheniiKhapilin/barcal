import sqlite3

import pytest
from fastapi.testclient import TestClient

from barcal.goals import AutoGoal, calculate
from barcal.main import create_app

MANUAL = {"mode": "manual", "kcal": 2200, "protein": 120.5, "fat": 80, "carbs": 250}
AUTO = {
    "mode": "auto", "sex": "female", "age": 30, "height_cm": 175, "weight_kg": 70,
    "activity": "low", "objective": "maintain",
}
ENTRY = {
    "grams": 100,
    "product": {"name": "Паста", "barcode": "3017620422003",
                "per_100g": {"kcal": 400, "protein": 10, "fat": 20, "carbs": 45}},
}


def sign_in(client, name, action="register"):
    response = client.post(
        "/api/auth/" + action, json={"username": name, "password": "test-password"},
        headers={"X-BarCal": "login"},
    )
    response.raise_for_status()
    client.headers["X-BarCal"] = response.json()["csrf"]


@pytest.mark.parametrize(("sex", "activity", "expected"), [
    ("male", "inactive", 2553), ("male", "low", 2755),
    ("male", "active", 2935), ("male", "very_active", 3227),
    ("female", "inactive", 2195), ("female", "low", 2370),
    ("female", "active", 2508), ("female", "very_active", 2768),
])
def test_energy_equations(sex, activity, expected):
    goal = calculate(AutoGoal(**{**AUTO, "sex": sex, "activity": activity}))
    assert goal.kcal == expected
    assert goal.protein * 4 + goal.fat * 9 + goal.carbs * 4 == pytest.approx(expected, abs=1)


def test_weight_adjustments():
    assert calculate(AutoGoal(**{**AUTO, "objective": "lose"})).kcal == 2133
    assert calculate(AutoGoal(**{**AUTO, "objective": "gain"})).kcal == 2607
    active = {**AUTO, "sex": "male", "activity": "very_active"}
    assert calculate(AutoGoal(**{**active, "objective": "gain"})).kcal == 3527
    assert calculate(AutoGoal(**{**active, "objective": "lose"})).kcal == 2927


def test_preview_and_isolation(tmp_path):
    path = tmp_path / "goals.db"
    with TestClient(create_app(path)) as client:
        assert client.put("/api/goals", json=MANUAL).status_code == 401
        assert client.post("/api/goals/preview", json=AUTO).status_code == 401
        assert client.delete("/api/goals").status_code == 401
        sign_in(client, "anna")
        preview = client.post("/api/goals/preview", json=AUTO)
        assert preview.headers["cache-control"] == "no-store"
        assert preview.json() == {
            "mode": "auto", "objective": "maintain", "kcal": 2370,
            "protein": 118.5, "fat": 79, "carbs": 296.2,
        }
        assert client.get("/api/today").json()["goal"] is None
        assert client.put("/api/goals", json=AUTO).json()["goal"] == preview.json()
        with sqlite3.connect(path) as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(goals)")}
            assert not columns.intersection({"weight_kg", "height_cm", "sex", "age", "activity"})

        previous = client.headers["X-BarCal"]
        sign_in(client, "alex")
        assert client.get("/api/today").json()["goal"] is None
        assert client.delete("/api/goals", headers={"X-BarCal": previous}).status_code == 403
        assert client.put("/api/goals", json={**MANUAL, "user_id": 1}).status_code == 422
        assert client.put("/api/goals", json=MANUAL).json()["goal"]["kcal"] == 2200

    with TestClient(create_app(path)) as client:
        sign_in(client, "anna", "login")
        assert client.get("/api/today").json()["goal"] == preview.json()


def test_goal_changes_and_entry_totals(tmp_path):
    path = tmp_path / "test.db"
    with TestClient(create_app(path)) as client:
        sign_in(client, "tester")
        first = client.put("/api/goals", json=MANUAL).json()
        assert first["goal"] == {**MANUAL, "objective": None}
        with sqlite3.connect(path) as db:
            db.execute("UPDATE goals SET start_day = date(start_day, '-1 day')")
        saved = client.post("/api/entries", json=ENTRY).json()
        assert saved["goal"] == first["goal"]
        assert saved["totals"]["kcal"] == 400
        updated = client.put("/api/goals", json=AUTO).json()
        assert updated["entries"] == saved["entries"]
        assert updated["goal"]["mode"] == "auto"
        url = "/api/entries/" + saved["entries"][0]["revision"]
        edited = client.patch(url, json={"grams": 600}).json()
        assert edited["totals"]["kcal"] == 2400
        assert edited["goal"] == updated["goal"]
        disabled = client.delete("/api/goals").json()
        assert disabled["goal"] is None
        assert disabled["entries"] == edited["entries"]
        assert client.get("/api/today").json() == disabled
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT mode FROM goals ORDER BY start_day").fetchall() == [
                ("manual",), ("off",)
            ]


def test_reject_invalid_goals_without_overwriting(tmp_path):
    with TestClient(create_app(tmp_path / "test.db")) as client:
        sign_in(client, "tester")
        saved = client.put("/api/goals", json=MANUAL).json()
        for bad in [{"age": 18}, {"weight_kg": -1}, {"sex": "unknown"}, {"activity": "bad"},
                    {"objective": "lose", "weight_kg": 45}, {"age": 99, "weight_kg": 30, "height_cm": 120}]:
            assert client.post("/api/goals/preview", json={**AUTO, **bad}).status_code == 422
            assert client.put("/api/goals", json={**AUTO, **bad}).status_code == 422
        for bad in [{"kcal": 0}, {"protein": False}, {"fat": -1}, {"carbs": 0.01}]:
            assert client.put("/api/goals", json={**MANUAL, **bad}).status_code == 422
        assert client.get("/api/today").json() == saved
