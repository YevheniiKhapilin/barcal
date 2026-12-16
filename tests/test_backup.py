import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from barcal.backup import backup
from barcal.main import create_app


def test_backup_during_write_and_reopen(tmp_path):
    source = tmp_path / "live.db"
    snapshot = tmp_path / "copy.db"
    with TestClient(create_app(source)), closing(sqlite3.connect(source)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("INSERT INTO users VALUES (1, 'tester', X'01', X'02')")
        db.commit()
        db.execute("UPDATE users SET username = 'pending'")
        backup(source, snapshot)
        db.commit()
        with pytest.raises(FileExistsError):
            backup(source, snapshot)

    assert snapshot.stat().st_mode & 0o777 == 0o600
    with TestClient(create_app(snapshot)) as client, closing(sqlite3.connect(snapshot)) as copy:
        assert client.get("/healthz").status_code == 200
        assert copy.execute("SELECT username FROM users").fetchall() == [("tester",)]


def test_backup_never_creates_source_or_publishes_invalid_copy(tmp_path):
    source = tmp_path / "live.db"
    snapshot = tmp_path / "copy.db"
    with pytest.raises(sqlite3.Error):
        backup(source, snapshot)
    assert not list(tmp_path.iterdir())
    source.write_bytes(b"invalid")
    with pytest.raises(sqlite3.Error):
        backup(source, snapshot)
    assert list(tmp_path.iterdir()) == [source]
