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
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, FiniteFloat
from starlette.concurrency import run_in_threadpool

from . import __version__
from .barcodes import MAX_UPLOAD_BYTES, PhotoError, decode_barcode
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


class EntryInput(BaseModel):
    product: Product
    grams: Annotated[FiniteFloat, Field(ge=0.1, le=10000)]


class DailyEntry(BaseModel):
    name: str
    grams: float
    portion: Nutrition


class DailyLog(BaseModel):
    day: date
    totals: Nutrition
    entries: list[DailyEntry]


def create_app(
    db_path: str | Path | None = None,
    *,
    timezone: str | None = None,
    off_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    database = Path(db_path or os.getenv("BARCAL_DB_PATH", "data/barcal.sqlite3"))
    local_zone = ZoneInfo(timezone or os.getenv("BARCAL_TIMEZONE", "Europe/Berlin"))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(database) as db:
            await db.executescript(SCHEMA)
        async with httpx.AsyncClient(
            base_url=OFF_BASE_URL,
            headers={"User-Agent": os.getenv("BARCAL_USER_AGENT", OFF_USER_AGENT)},
            timeout=8.0,
            transport=off_transport,
        ) as client:
            app.state.off_client = client
            yield

    app = FastAPI(title="BarCal", version=__version__, lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.post("/api/scan")
    async def scan(request: Request) -> Product:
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

    async def daily_log(db: aiosqlite.Connection, day: date) -> DailyLog:
        async with db.execute(
            """
            SELECT name, grams, kcal, protein, fat, carbs
            FROM entries WHERE day = ? ORDER BY id DESC
            """,
            (day.isoformat(),),
        ) as cursor:
            rows = await cursor.fetchall()
        entries = [
            DailyEntry(
                name=name,
                grams=grams,
                portion=Nutrition(kcal=kcal, protein=protein, fat=fat, carbs=carbs),
            )
            for name, grams, kcal, protein, fat, carbs in rows
        ]
        totals = Nutrition(**{
            key: fsum(getattr(entry.portion, key) for entry in entries)
            for key in Nutrition.model_fields
        })
        return DailyLog(day=day, totals=totals, entries=entries)

    @app.get("/api/today")
    async def today() -> DailyLog:
        day = datetime.now(local_zone).date()
        async with aiosqlite.connect(database) as db:
            return await daily_log(db, day)

    @app.post("/api/entries", status_code=201)
    async def add_entry(entry: EntryInput) -> DailyLog:
        day = datetime.now(local_zone).date()
        product = entry.product
        portion = product.per_100g.for_portion(entry.grams)
        async with aiosqlite.connect(database) as db:
            await db.execute(
                """
                INSERT INTO entries (day, barcode, name, grams, kcal, protein, fat, carbs)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    day.isoformat(), product.barcode, product.name, entry.grams,
                    portion.kcal, portion.protein, portion.fat, portion.carbs,
                ),
            )
            log = await daily_log(db, day)
            await db.commit()
        return log

    return app


app = create_app()
