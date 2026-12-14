import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime
from math import fsum
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

import aiosqlite
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, FiniteFloat
from starlette.concurrency import run_in_threadpool

from . import __version__, accounts, goals
from .accounts import Account
from .barcodes import MAX_UPLOAD_BYTES, PhotoError, decode_barcode
from .goals import Goal, GoalInput
from .products import (
    OFF_BASE_URL,
    OFF_USER_AGENT,
    IncompleteNutrition,
    Nutrition,
    Product,
    SourceUnavailable,
    UnknownProduct,
    find_product,
)
from .server import public_url

STATIC = Path(__file__).with_name("static")
SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    barcode TEXT NOT NULL,
    name TEXT NOT NULL,
    grams REAL NOT NULL,
    kcal REAL NOT NULL,
    protein REAL NOT NULL,
    fat REAL NOT NULL,
    carbs REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS entries_day ON entries (day);
"""


class PortionInput(BaseModel):
    grams: Annotated[FiniteFloat, Field(ge=0.1, le=10000)]


class EntryInput(PortionInput):
    product: Product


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


def create_app(
    db_path: str | Path | None = None,
    *,
    timezone: str | None = None,
    off_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    database = Path(db_path or os.getenv("BARCAL_DB_PATH", "data/barcal.sqlite3"))
    origin = public_url()
    local_zone = ZoneInfo(timezone or os.getenv("BARCAL_TIMEZONE", "Europe/Berlin"))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.hash_slots = asyncio.Semaphore(2)
        database.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(database) as db:
            await db.executescript(accounts.SCHEMA + goals.SCHEMA + SCHEMA)
            await db.execute("BEGIN IMMEDIATE")
            async with db.execute("PRAGMA table_info(entries)") as cursor:
                columns = {row[1] for row in await cursor.fetchall()}
            if "user_id" not in columns:
                await db.execute("ALTER TABLE entries ADD COLUMN user_id INTEGER REFERENCES users(id)")
            await db.execute("CREATE INDEX IF NOT EXISTS entries_user_day ON entries(user_id, day)")
            if "revision" not in columns:
                await db.execute("ALTER TABLE entries ADD COLUMN revision TEXT")
            await db.execute("UPDATE entries SET revision = hex(randomblob(16)) WHERE revision IS NULL")
            await db.execute("CREATE UNIQUE INDEX IF NOT EXISTS entries_revision ON entries(revision)")
            await db.execute("""
                CREATE TRIGGER IF NOT EXISTS assign_revision AFTER INSERT ON entries
                WHEN NEW.revision IS NULL
                BEGIN
                    UPDATE entries SET revision = hex(randomblob(16)) WHERE id = NEW.id;
                END;
            """)
            await db.commit()
        async with httpx.AsyncClient(
            base_url=OFF_BASE_URL,
            headers={"User-Agent": os.getenv("BARCAL_USER_AGENT", OFF_USER_AGENT)},
            timeout=8.0,
            transport=off_transport,
        ) as client:
            app.state.off_client = client
            yield

    app = FastAPI(title="BarCal", version=__version__, lifespan=lifespan)
    app.state.database = database
    app.state.secure = bool(origin)
    app.include_router(accounts.router)

    @app.middleware("http")
    async def privacy(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/") or request.url.path == "/":
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if request.url.path.startswith("/api/auth/"):
            return JSONResponse({"detail": "Проверьте логин и длину пароля."}, status_code=422)
        if request.url.path.startswith("/api/goals"):
            return JSONResponse({"detail": "Проверьте значения и заполните все поля цели."}, status_code=422)
        return await request_validation_exception_handler(request, exc)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/manifest.webmanifest", include_in_schema=False)
    async def manifest() -> FileResponse:
        return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/sw.js", include_in_schema=False)
    async def service_worker() -> FileResponse:
        return FileResponse(STATIC / "sw.js", media_type="text/javascript",
                            headers={"Cache-Control": "no-cache"})

    @app.get("/api/server")
    async def server() -> dict:
        return {"public_url": origin, "mode": "configured" if origin else "local"}

    @app.post("/api/scan")
    async def scan(request: Request, user: Account) -> Product:
        photo = bytearray()
        async for chunk in request.stream():
            if len(photo) + len(chunk) > MAX_UPLOAD_BYTES:
                raise HTTPException(413, "Фото больше 16 МБ. Выберите файл меньшего размера.")
            photo.extend(chunk)

        try:
            barcode = await run_in_threadpool(decode_barcode, photo)
        except PhotoError as exc:
            raise HTTPException(422, str(exc)) from exc

        try:
            return await find_product(request.app.state.off_client, barcode)
        except UnknownProduct as exc:
            raise HTTPException(404, f"Продукт {barcode} не найден в Open Food Facts.") from exc
        except IncompleteNutrition as exc:
            raise HTTPException(422, "В Open Food Facts нет полного набора калорий и БЖУ на 100 г.") from exc
        except SourceUnavailable as exc:
            raise HTTPException(503, "Open Food Facts сейчас недоступен. Попробуйте позже.") from exc

    async def daily_log(db: aiosqlite.Connection, day: date, user_id: int) -> DailyLog:
        async with db.execute(
            """
            SELECT revision, name, grams, kcal, protein, fat, carbs
            FROM entries WHERE day = ? AND user_id = ? ORDER BY id DESC
            """,
            (day.isoformat(), user_id),
        ) as cursor:
            rows = await cursor.fetchall()
        entries = [
            DailyEntry(
                revision=revision,
                name=name,
                grams=grams,
                portion=Nutrition(kcal=kcal, protein=protein, fat=fat, carbs=carbs),
            )
            for revision, name, grams, kcal, protein, fat, carbs in rows
        ]
        totals = Nutrition(**{
            key: fsum(getattr(entry.portion, key) for entry in entries)
            for key in Nutrition.model_fields
        })
        goal = await goals.read_goal(db, user_id, day)
        return DailyLog(day=day, totals=totals, entries=entries, goal=goal)

    @app.post("/api/goals/preview")
    async def preview_goal(data: GoalInput, user: Account) -> Goal:
        return goals.calculate(data)

    async def save_goal(user_id: int, goal: Goal | None) -> DailyLog:
        day = datetime.now(local_zone).date()
        async with aiosqlite.connect(database) as db:
            await goals.write_goal(db, user_id, day, goal)
            log = await daily_log(db, day, user_id)
            await db.commit()
            return log

    @app.put("/api/goals")
    async def set_goal(data: GoalInput, user: Account) -> DailyLog:
        return await save_goal(user.id, goals.calculate(data))

    @app.delete("/api/goals")
    async def disable_goal(user: Account) -> DailyLog:
        return await save_goal(user.id, None)

    @app.get("/api/today")
    async def today(user: Account) -> DailyLog:
        day = datetime.now(local_zone).date()
        async with aiosqlite.connect(database) as db:
            return await daily_log(db, day, user.id)

    @app.post("/api/entries", status_code=201)
    async def add_entry(entry: EntryInput, user: Account) -> DailyLog:
        day = datetime.now(local_zone).date()
        product = entry.product
        portion = product.per_100g.for_portion(entry.grams)
        async with aiosqlite.connect(database) as db:
            await db.execute(
                """
                INSERT INTO entries (day, barcode, name, grams, kcal, protein, fat, carbs, user_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    day.isoformat(), product.barcode, product.name, entry.grams,
                    portion.kcal, portion.protein, portion.fat, portion.carbs, user.id,
                ),
            )
            log = await daily_log(db, day, user.id)
            await db.commit()
        return log

    async def change_entry(revision: str, grams: float | None, user_id: int) -> DailyLog:
        day = datetime.now(local_zone).date()
        async with aiosqlite.connect(database) as db:
            if grams is None:
                cursor = await db.execute(
                    "DELETE FROM entries WHERE revision = ? AND day = ? AND user_id = ?",
                    (revision, day.isoformat(), user_id),
                )
            else:
                # SQLite evaluates every expression using the original row.
                cursor = await db.execute(
                    """
                    UPDATE entries SET
                        kcal = kcal * :weight / grams,
                        protein = protein * :weight / grams,
                        fat = fat * :weight / grams,
                        carbs = carbs * :weight / grams,
                        grams = :weight, revision = hex(randomblob(16))
                    WHERE revision = :revision AND day = :day AND user_id = :user_id
                    """,
                    {"weight": grams, "revision": revision, "day": day.isoformat(), "user_id": user_id},
                )
            if cursor.rowcount != 1:
                raise HTTPException(409, "Запись изменилась или уже недоступна. Обновите дневник.")
            log = await daily_log(db, day, user_id)
            await db.commit()
            return log

    @app.patch("/api/entries/{revision}")
    async def edit_entry(revision: str, portion: PortionInput, user: Account) -> DailyLog:
        return await change_entry(revision, portion.grams, user.id)

    @app.delete("/api/entries/{revision}")
    async def delete_entry(revision: str, user: Account) -> DailyLog:
        return await change_entry(revision, None, user.id)

    return app


app = create_app()
