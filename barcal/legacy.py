"""Transfer unassigned entries from a pre-account database."""

import argparse
import os
import sqlite3
from pathlib import Path


def transfer(path: Path, username: str, apply: bool = False) -> int:
    if not path.is_file():
        raise ValueError("База не найдена. Проверьте BARCAL_DB_PATH.")
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True)
    try:
        with db:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
            row = db.execute("SELECT id FROM users WHERE username = ?", (username.lower(),)).fetchone()
            if not row:
                raise ValueError("Нет такого пользователя. Проверьте логин.")
            count = db.execute("SELECT COUNT(*) FROM entries WHERE user_id IS NULL").fetchone()[0]
            if apply:
                db.execute("""
                    UPDATE entries SET user_id = ?, revision = hex(randomblob(16))
                    WHERE user_id IS NULL
                """, (row[0],))
            return count
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--to", required=True, help="Existing username")
    parser.add_argument("--apply", action="store_true", help="Assign all unclaimed entries")
    args = parser.parse_args()
    path = Path(os.getenv("BARCAL_DB_PATH", "data/barcal.sqlite3"))
    try:
        count = transfer(path, args.to, args.apply)
    except (ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(f"Логин: {args.to.lower()}. Записей: {count}.")
    print("Перенос выполнен." if args.apply else "Предпросмотр. Для переноса добавьте --apply.")


if __name__ == "__main__":
    main()
