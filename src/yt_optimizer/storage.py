"""Persistence interface and its SQLite implementation."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

# Append-only: each entry upgrades the database by one version.
MIGRATIONS = [
    """
    CREATE TABLE channels (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        connected_at TEXT NOT NULL
    );
    CREATE TABLE quota_usage (
        pacific_date TEXT PRIMARY KEY,
        units INTEGER NOT NULL
    );
    """,
]


class Storage(Protocol):
    def save_channel(self, channel_id: str, title: str) -> None: ...

    def add_quota_units(self, pacific_date: str, units: int) -> None: ...

    def quota_units_used(self, pacific_date: str) -> int: ...


class SqliteStorage:
    """Opens a connection per operation, so it is safe to call from any thread."""

    def __init__(self, path: Path):
        self._path = path
        self._migrate()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._path)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _migrate(self) -> None:
        with self._connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
                db.executescript(f"BEGIN IMMEDIATE; {script} PRAGMA user_version = {number}; COMMIT;")

    def save_channel(self, channel_id: str, title: str) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO channels VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET title = excluded.title",
                (channel_id, title, datetime.now(UTC).isoformat()),
            )

    def add_quota_units(self, pacific_date: str, units: int) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO quota_usage VALUES (?, ?) "
                "ON CONFLICT(pacific_date) DO UPDATE SET units = units + excluded.units",
                (pacific_date, units),
            )

    def quota_units_used(self, pacific_date: str) -> int:
        with self._connect() as db:
            row = db.execute("SELECT units FROM quota_usage WHERE pacific_date = ?", (pacific_date,)).fetchone()
        return row[0] if row else 0
