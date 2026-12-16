from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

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
CREATE TABLE IF NOT EXISTS goals (
    user_id INTEGER NOT NULL REFERENCES users(id),
    start_day TEXT NOT NULL,
    mode TEXT NOT NULL,
    objective TEXT,
    kcal INTEGER, protein REAL, fat REAL, carbs REAL,
    PRIMARY KEY (user_id, start_day)
);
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


@asynccontextmanager
async def connect(path: Path, *, create: bool = False) -> AsyncIterator[aiosqlite.Connection]:
    mode = "rwc" if create else "rw"
    uri = path.resolve().as_uri() + "?mode=" + mode
    async with aiosqlite.connect(uri, uri=True) as db:
        await db.execute("PRAGMA foreign_keys = ON")
        yield db


@asynccontextmanager
async def transaction(path: Path, *, write: bool = False) -> AsyncIterator[aiosqlite.Connection]:
    async with connect(path) as db:
        await db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield db
            await db.commit()
        except BaseException:
            await db.rollback()
            raise


async def check_database(path: Path) -> None:
    uri = path.resolve().as_uri() + "?mode=ro"
    async with aiosqlite.connect(uri, uri=True, timeout=1) as db:
        await db.execute("SELECT revision, user_id FROM entries LIMIT 1")
        await db.execute("SELECT id FROM users LIMIT 1")
        await db.execute("SELECT digest FROM sessions LIMIT 1")
        await db.execute("SELECT start_day FROM goals LIMIT 1")
        await db.execute("SELECT host FROM login_attempts LIMIT 1")


async def initialize(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    async with connect(path, create=True) as db:
        # Keep schema creation and legacy migrations atomic.
        await db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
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
