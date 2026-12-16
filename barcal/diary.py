from dataclasses import dataclass
from datetime import date
from math import fsum
from pathlib import Path

import aiosqlite
from pydantic import BaseModel

from .database import transaction
from .goals import Goal
from .products import Nutrition, Product


class DailyEntry(BaseModel):
    revision: str
    name: str
    grams: float
    portion: Nutrition


class DailyLog(BaseModel):
    day: date
    totals: Nutrition
    goal: Goal | None
    entries: list[DailyEntry]


class EntryConflict(Exception):
    pass


def totals(entries: list[DailyEntry]) -> Nutrition:
    return Nutrition(**{
        key: fsum(getattr(entry.portion, key) for entry in entries)
        for key in Nutrition.model_fields
    })


@dataclass(frozen=True)
class DiaryDay:
    path: Path
    user_id: int
    day: date

    async def _goal(self, db: aiosqlite.Connection) -> Goal | None:
        async with db.execute("""
            SELECT mode, objective, kcal, protein, fat, carbs FROM goals
            WHERE user_id = ? AND start_day <= ? ORDER BY start_day DESC LIMIT 1
        """, (self.user_id, self.day.isoformat())) as cursor:
            row = await cursor.fetchone()
        if not row or row[0] == "off":
            return None
        mode, objective, kcal, protein, fat, carbs = row
        return Goal(mode=mode, objective=objective, kcal=kcal, protein=protein, fat=fat, carbs=carbs)

    async def _snapshot(self, db: aiosqlite.Connection) -> DailyLog:
        async with db.execute("""
            SELECT revision, name, grams, kcal, protein, fat, carbs
            FROM entries WHERE user_id = ? AND day = ? ORDER BY id DESC
        """, (self.user_id, self.day.isoformat())) as cursor:
            rows = await cursor.fetchall()
        entries = [
            DailyEntry(
                revision=revision, name=name, grams=grams,
                portion=Nutrition(kcal=kcal, protein=protein, fat=fat, carbs=carbs),
            )
            for revision, name, grams, kcal, protein, fat, carbs in rows
        ]
        return DailyLog(day=self.day, totals=totals(entries), goal=await self._goal(db), entries=entries)

    async def read(self) -> DailyLog:
        async with transaction(self.path) as db:
            return await self._snapshot(db)

    async def set_goal(self, goal: Goal | None) -> DailyLog:
        # Keep the off marker so earlier goals stay in the past.
        values = (goal.mode, goal.objective, goal.kcal, goal.protein, goal.fat, goal.carbs) if goal else (
            "off", None, None, None, None, None
        )
        async with transaction(self.path, write=True) as db:
            await db.execute("""
                INSERT INTO goals (user_id, start_day, mode, objective, kcal, protein, fat, carbs)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, start_day) DO UPDATE SET
                    mode=excluded.mode, objective=excluded.objective, kcal=excluded.kcal,
                    protein=excluded.protein, fat=excluded.fat, carbs=excluded.carbs
            """, (self.user_id, self.day.isoformat(), *values))
            return await self._snapshot(db)

    async def add(self, product: Product, grams: float) -> DailyLog:
        portion = product.per_100g.for_portion(grams)
        async with transaction(self.path, write=True) as db:
            await db.execute("""
                INSERT INTO entries (user_id, day, barcode, name, grams, kcal, protein, fat, carbs)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                self.user_id, self.day.isoformat(), product.barcode, product.name, grams,
                portion.kcal, portion.protein, portion.fat, portion.carbs,
            ))
            return await self._snapshot(db)

    async def change(self, revision: str, grams: float | None) -> DailyLog:
        params = {"revision": revision, "day": self.day.isoformat(), "user_id": self.user_id}
        async with transaction(self.path, write=True) as db:
            if grams is None:
                cursor = await db.execute("""
                    DELETE FROM entries WHERE revision = :revision AND day = :day AND user_id = :user_id
                """, params)
            else:
                # SQLite evaluates every expression using the original row.
                cursor = await db.execute("""
                    UPDATE entries SET
                        kcal = kcal * :weight / grams,
                        protein = protein * :weight / grams,
                        fat = fat * :weight / grams,
                        carbs = carbs * :weight / grams,
                        grams = :weight, revision = hex(randomblob(16))
                    WHERE revision = :revision AND day = :day AND user_id = :user_id
                """, {**params, "weight": grams})
            if cursor.rowcount != 1:
                raise EntryConflict
            return await self._snapshot(db)
