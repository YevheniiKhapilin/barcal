import asyncio
import logging
import os
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, accounts, diary_api, scan_api
from .database import check_database, initialize
from .products import OFF_BASE_URL, OFF_USER_AGENT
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
        app.state.photo_lock = asyncio.Lock()
        app.state.lookup_limit = scan_api.LookupLimit()
        await initialize(database)
        async with httpx.AsyncClient(
            base_url=OFF_BASE_URL,
            headers={"User-Agent": os.getenv("BARCAL_USER_AGENT") or OFF_USER_AGENT},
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
    app.include_router(scan_api.router)

    @app.middleware("http")
    async def privacy(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/") or request.url.path in {"/", "/healthz"}:
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(sqlite3.OperationalError)
    async def database_error(request: Request, exc: sqlite3.OperationalError):
        logging.getLogger(__name__).error("SQLite unavailable: %s", getattr(exc, "sqlite_errorname", "unknown"))
        return JSONResponse({"detail": "Дневник временно недоступен. Попробуйте позже."}, status_code=503)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if request.url.path.startswith("/api/auth/"):
            return JSONResponse({"detail": "Проверьте логин и длину пароля."}, status_code=422)
        if request.url.path.startswith("/api/goals"):
            return JSONResponse({"detail": "Проверьте значения и заполните все поля цели."}, status_code=422)
        return JSONResponse({"detail": "Проверьте продукт и вес порции."}, status_code=422)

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

    @app.get("/healthz", include_in_schema=False)
    async def health() -> JSONResponse:
        try:
            await check_database(database)
        except sqlite3.Error:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ok"})

    return app


app = create_app()
