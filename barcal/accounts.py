import asyncio
import hashlib
import secrets
import time
from typing import Annotated

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr, field_validator

router = APIRouter(prefix="/api/auth")
COOKIE = "barcal_session"
LIFETIME = 30 * 24 * 3600
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    salt BLOB NOT NULL,
    password_hash BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    digest TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS login_attempts (
    host TEXT NOT NULL,
    created INTEGER NOT NULL
);
"""


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9._-]{3,32}$")
    password: SecretStr = Field(min_length=10, max_length=128)

    @field_validator("username")
    @classmethod
    def normalize(cls, value: str) -> str:
        return value.lower()


class User(BaseModel):
    id: int
    username: str


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password: SecretStr, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.get_secret_value().encode(), salt=salt,
        n=2**15, r=8, p=3, maxmem=64 * 1024**2, dklen=32,
    )


def session_info(username: str, token: str) -> dict:
    return {"username": username, "csrf": digest("csrf:" + token)}


async def current_user(request: Request) -> User:
    token = request.cookies.get(COOKIE, "")
    if not token:
        raise HTTPException(401, "Войдите в дневник.")
    async with aiosqlite.connect(request.app.state.database) as db:
        async with db.execute("""
            SELECT users.id, username FROM sessions JOIN users ON users.id = user_id
            WHERE digest = ? AND expires > ?
        """, (digest(token), int(time.time()))) as cursor:
            row = await cursor.fetchone()
    if not row:
        raise HTTPException(401, "Сеанс истёк. Войдите снова.")

    if request.method != "GET" or "X-BarCal" in request.headers:
        supplied = request.headers.get("X-BarCal", "").encode()
        if not secrets.compare_digest(supplied, digest("csrf:" + token).encode()):
            raise HTTPException(403, "Сеанс изменился. Обновите страницу.")
    return User(id=row[0], username=row[1])


Account = Annotated[User, Depends(current_user)]


async def limit_attempts(request: Request) -> None:
    if request.headers.get("X-BarCal") != "login":
        raise HTTPException(403, "Откройте форму входа в BarCal.")
    host = request.client.host if request.client else "local"
    now = int(time.time())
    async with aiosqlite.connect(request.app.state.database) as db:
        await db.execute("DELETE FROM login_attempts WHERE created <= ?", (now - 60,))
        async with db.execute("SELECT COUNT(*) FROM login_attempts WHERE host = ?", (host,)) as cursor:
            if (await cursor.fetchone())[0] >= 12:
                raise HTTPException(429, "Слишком много попыток. Подождите минуту.")
        await db.execute("INSERT INTO login_attempts VALUES (?, ?)", (host, now))
        await db.commit()


async def sign_in(request: Request, response: Response, credentials: Credentials, register: bool) -> dict:
    await limit_attempts(request)
    username = credentials.username
    async with aiosqlite.connect(request.app.state.database) as db:
        async with db.execute(
            "SELECT id, salt, password_hash FROM users WHERE username = ?", (username,)
        ) as cursor:
            row = await cursor.fetchone()

        salt = row[1] if row and not register else secrets.token_bytes(16)
        async with request.app.state.hash_slots:
            hashed = await asyncio.to_thread(password_hash, credentials.password, salt)

        if register:
            try:
                result = await db.execute(
                    "INSERT INTO users (username, salt, password_hash) VALUES (?, ?, ?)",
                    (username, salt, hashed),
                )
            except aiosqlite.IntegrityError as exc:
                raise HTTPException(409, "Этот логин уже занят.") from exc
            user_id = result.lastrowid
        else:
            if not row or not secrets.compare_digest(row[2], hashed):
                raise HTTPException(401, "Неверный логин или пароль.")
            user_id = row[0]

        now = int(time.time())
        previous = request.cookies.get(COOKIE, "")
        await db.execute("DELETE FROM sessions WHERE expires <= ? OR digest = ?", (now, digest(previous)))
        token = secrets.token_urlsafe(32)
        await db.execute(
            "INSERT INTO sessions (digest, user_id, expires) VALUES (?, ?, ?)",
            (digest(token), user_id, now + LIFETIME),
        )
        await db.commit()

    response.set_cookie(COOKIE, token, max_age=LIFETIME, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https" or request.app.state.secure)
    return session_info(username, token)


@router.post("/register", status_code=201)
async def register(request: Request, response: Response, credentials: Credentials) -> dict:
    return await sign_in(request, response, credentials, register=True)


@router.post("/login")
async def login(request: Request, response: Response, credentials: Credentials) -> dict:
    return await sign_in(request, response, credentials, register=False)


@router.get("/session")
async def session(request: Request, user: Account) -> dict:
    return session_info(user.username, request.cookies[COOKIE])


@router.post("/logout")
async def logout(request: Request, response: Response, user: Account) -> dict:
    async with aiosqlite.connect(request.app.state.database) as db:
        await db.execute("DELETE FROM sessions WHERE digest = ?", (digest(request.cookies[COOKIE]),))
        await db.commit()
    response.delete_cookie(COOKIE, httponly=True, samesite="strict")
    return {"ok": True}
