import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import __version__, accounts, diary_api
from .accounts import Account
from .barcodes import MAX_UPLOAD_BYTES, PhotoError, decode_barcode
from .database import initialize
from .products import (
    OFF_BASE_URL,
    OFF_USER_AGENT,
    IncompleteNutrition,
    Product,
    SourceUnavailable,
    UnknownProduct,
    find_product,
)
from .server import public_url

STATIC = Path(__file__).with_name("static")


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
        await initialize(database)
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
    app.state.timezone = local_zone
    app.include_router(accounts.router)
    app.include_router(diary_api.router)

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

    return app


app = create_app()
