"""Save a verified snapshot without stopping BarCal."""

import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic


def backup(source: Path, destination: Path) -> None:
    if destination.exists():
        raise FileExistsError(f"Файл уже существует: {destination}")

    deadline = monotonic() + 60

    def check_timeout(status, remaining, total):
        if monotonic() >= deadline:
            raise TimeoutError("Не удалось сделать копию базы за минуту.")

    uri = source.resolve().as_uri() + "?mode=ro"
    with TemporaryDirectory(dir=destination.parent) as folder:
        snapshot = Path(folder) / "snapshot.sqlite3"
        with closing(sqlite3.connect(uri, uri=True)) as db, closing(sqlite3.connect(snapshot)) as copy:
            db.backup(copy, pages=256, progress=check_timeout)
            copy.execute("SELECT day, grams FROM entries LIMIT 1")
            if copy.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise sqlite3.DatabaseError("Копия не прошла проверку SQLite.")
        snapshot.chmod(0o600)
        # Publish only a complete file and never replace an existing backup.
        os.link(snapshot, destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    source = Path(os.getenv("BARCAL_DB_PATH", "data/barcal.sqlite3"))
    try:
        backup(source, args.destination)
    except (OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(args.destination)


if __name__ == "__main__":
    main()
