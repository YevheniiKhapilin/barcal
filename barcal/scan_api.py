import asyncio
import math
from collections import deque
from time import monotonic

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from .accounts import Account
from .barcodes import MAX_UPLOAD_BYTES, PhotoError, decode_barcode
from .products import (
    IncompleteNutrition,
    Product,
    SourceUnavailable,
    UnknownProduct,
    find_product,
)

router = APIRouter()
TOO_LARGE = "Фото больше 16 МБ. Выберите файл меньшего размера."


class LookupLimit:
    """One rolling window for all users of the single worker."""

    def __init__(self):
        self.requests = deque()
        self.blocked_until = 0.0

    def check(self) -> None:
        now = monotonic()
        while self.requests and self.requests[0] <= now - 60:
            self.requests.popleft()
        retry_at = self.blocked_until
        if len(self.requests) >= 15:
            retry_at = max(retry_at, self.requests[0] + 60)
        if retry_at > now:
            seconds = math.ceil(retry_at - now)
            raise HTTPException(
                429, f"Достигнут лимит поиска. Повторите через {seconds} с.",
                headers={"Retry-After": str(seconds)},
            )

    def reserve(self) -> None:
        self.check()
        self.requests.append(monotonic())

    def pause(self, seconds: int) -> None:
        self.blocked_until = max(self.blocked_until, monotonic() + seconds)


async def read_barcode(request: Request) -> str:
    length = request.headers.get("content-length")
    if length is not None:
        if not length.isascii() or not length.isdecimal() or len(length) > 20:
            raise HTTPException(400, "Некорректный размер файла.")
        if int(length) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, TOO_LARGE)

    lock = request.app.state.photo_lock
    if lock.locked():
        raise HTTPException(429, "Обрабатываем другое фото. Повторите через пару секунд.",
                            headers={"Retry-After": "2"})
    async with lock:
        photo = bytearray()
        try:
            async with asyncio.timeout(25):
                async for chunk in request.stream():
                    if len(photo) + len(chunk) > MAX_UPLOAD_BYTES:
                        raise HTTPException(413, TOO_LARGE)
                    photo.extend(chunk)
        except (ClientDisconnect, TimeoutError) as exc:
            raise HTTPException(408, "Загрузка прервалась. Отправьте фото ещё раз.") from exc

        try:
            return await run_in_threadpool(decode_barcode, photo)
        except PhotoError as exc:
            raise HTTPException(422, str(exc)) from exc


@router.post("/api/scan")
async def scan(request: Request, user: Account) -> Product:
    state = request.app.state
    state.lookup_limit.check()
    barcode = await read_barcode(request)
    state.lookup_limit.reserve()
    try:
        return await find_product(state.off_client, barcode)
    except UnknownProduct as exc:
        raise HTTPException(404, f"Продукт {barcode} не найден в Open Food Facts.") from exc
    except IncompleteNutrition as exc:
        raise HTTPException(422, "В Open Food Facts нет полного набора калорий и БЖУ на 100 г.") from exc
    except SourceUnavailable as exc:
        message = "Open Food Facts сейчас недоступен."
        if exc.retry_after:
            state.lookup_limit.pause(exc.retry_after)
            raise HTTPException(
                503, f"{message} Повторите через {exc.retry_after} с.",
                headers={"Retry-After": str(exc.retry_after)},
            ) from exc
        raise HTTPException(503, f"{message} Попробуйте позже.") from exc
