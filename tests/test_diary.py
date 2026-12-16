import asyncio
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date, timedelta

import pytest

from barcal.database import initialize, transaction
from barcal.diary import DailyLog, DiaryDay, EntryConflict
from barcal.goals import Goal
from barcal.products import NutritionPer100g, Product

PRODUCT = Product(
    barcode="3017620422003", name="Паста",
    per_100g=NutritionPer100g(kcal=400, protein=10, fat=20, carbs=45),
)
GOAL = Goal(mode="manual", kcal=2000, protein=100, fat=60, carbs=240)


@pytest.fixture
def diary(tmp_path):
    path = tmp_path / "diary.db"
    asyncio.run(initialize(path))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO users (username, salt, password_hash) VALUES ('owner', x'00', x'01')")
    return DiaryDay(path, 1, date(2026, 6, 1))


def test_consistent_read_during_update(diary, monkeypatch):
    with closing(sqlite3.connect(diary.path)) as db:
        db.execute("PRAGMA journal_mode=WAL").fetchone()
    asyncio.run(diary.set_goal(GOAL))
    before = asyncio.run(diary.add(PRODUCT, 100))
    read_goal = DiaryDay._goal

    async def update_between_queries(self, db):
        async with transaction(self.path, write=True) as other:
            await other.execute("UPDATE goals SET kcal = 2200")
            await other.execute("UPDATE entries SET kcal = 450")
        return await read_goal(self, db)

    with monkeypatch.context() as patch:
        patch.setattr(DiaryDay, "_goal", update_between_queries)
        assert asyncio.run(diary.read()) == before
    after = asyncio.run(diary.read())
    assert after.goal.kcal == 2200
    assert after.totals.kcal == 450


def test_failed_snapshot_rolls_back_entry(diary, monkeypatch):
    async def fail(self, db):
        raise RuntimeError("Cannot load goal")

    with monkeypatch.context() as patch:
        patch.setattr(DiaryDay, "_goal", fail)
        with pytest.raises(RuntimeError, match="Cannot load goal"):
            asyncio.run(diary.add(PRODUCT, 100))
    assert asyncio.run(diary.read()).entries == []


def test_concurrent_edits_only_accept_one_revision(diary):
    async def edit():
        first = await diary.add(PRODUCT, 100)
        revision = first.entries[0].revision
        return await asyncio.gather(
            diary.change(revision, 50), diary.change(revision, 150), return_exceptions=True,
        )

    results = asyncio.run(edit())
    assert sum(isinstance(result, EntryConflict) for result in results) == 1
    winner, = (result for result in results if isinstance(result, DailyLog))
    assert winner == asyncio.run(diary.read())
    assert winner.entries[0].grams in (50, 150)
    assert winner.totals.kcal == winner.entries[0].grams * 4


def test_goal_history_and_days_without_entries(diary):
    tuesday = replace(diary, day=diary.day + timedelta(days=1))
    wednesday = replace(diary, day=diary.day + timedelta(days=2))
    thursday = replace(diary, day=diary.day + timedelta(days=3))
    asyncio.run(diary.set_goal(GOAL))
    asyncio.run(wednesday.set_goal(None))
    asyncio.run(thursday.set_goal(GOAL.model_copy(update={"kcal": 2200})))

    water = Product(
        barcode="12345670", name="Вода",
        per_100g=NutritionPer100g(kcal=0, protein=0, fat=0, carbs=0),
    )
    logged = asyncio.run(diary.add(water, 250))
    missing = asyncio.run(tuesday.read())
    assert logged.totals.kcal == missing.totals.kcal == 0
    assert len(logged.entries) == 1 and not missing.entries
    assert logged.goal == missing.goal == GOAL
    assert asyncio.run(wednesday.read()).goal is None
    assert asyncio.run(thursday.read()).goal.kcal == 2200


def test_failed_migration_leaves_original_database_intact(tmp_path):
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE entries (id INTEGER PRIMARY KEY, day TEXT, revision TEXT)")
        db.execute("INSERT INTO entries (revision) VALUES ('duplicate'), ('duplicate')")

    with pytest.raises(sqlite3.IntegrityError):
        asyncio.run(initialize(path))

    with closing(sqlite3.connect(path)) as db, db:
        assert [row[1] for row in db.execute("PRAGMA table_info(entries)")] == ["id", "day", "revision"]
        assert db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall() == [("entries",)]
        assert db.execute("SELECT COUNT(*) FROM entries").fetchone() == (2,)
        db.execute("UPDATE entries SET revision = NULL WHERE id = 2")

    asyncio.run(initialize(path))
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT COUNT(DISTINCT revision), COUNT(user_id) FROM entries").fetchone() == (2, 0)
