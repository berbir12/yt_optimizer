"""Persistence interface and its SQLite implementation."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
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
    """
    CREATE TABLE reach_reports (
        channel_id TEXT NOT NULL,
        pacific_date TEXT NOT NULL,
        report_id TEXT NOT NULL,
        PRIMARY KEY (channel_id, pacific_date)
    );
    CREATE TABLE reach_daily (
        channel_id TEXT NOT NULL,
        video_id TEXT NOT NULL,
        pacific_date TEXT NOT NULL,
        impressions INTEGER NOT NULL,
        raw_ctr REAL NOT NULL,
        PRIMARY KEY (channel_id, video_id, pacific_date)
    );
    CREATE TABLE snapshots (
        id INTEGER PRIMARY KEY,
        channel_id TEXT NOT NULL REFERENCES channels(id),
        video_id TEXT NOT NULL,
        taken_at TEXT NOT NULL,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        tags_json TEXT NOT NULL,
        thumbnail_url TEXT,
        thumbnail_local_path TEXT
    );
    CREATE TABLE experiments (
        id INTEGER PRIMARY KEY,
        channel_id TEXT NOT NULL REFERENCES channels(id),
        video_id TEXT NOT NULL,
        change_type TEXT NOT NULL,
        hypothesis TEXT NOT NULL,
        old_snapshot_id INTEGER NOT NULL REFERENCES snapshots(id),
        new_value TEXT NOT NULL,
        applied_at TEXT,
        baseline_metrics_json TEXT,
        status TEXT NOT NULL CHECK (status IN ('planned', 'applied', 'measured', 'rolled_back'))
    );
    CREATE INDEX experiments_by_channel ON experiments (channel_id, change_type);
    """,
    """
    ALTER TABLE experiments ADD COLUMN rolled_back_at TEXT;
    CREATE TABLE thumbnail_writes (
        video_id TEXT PRIMARY KEY,
        local_path TEXT NOT NULL,
        written_at TEXT NOT NULL
    );
    """,
]


@dataclass(frozen=True)
class ReachRow:
    """One video on one Pacific day. raw_ctr is a fraction from 0 to 1, as YouTube reports it."""

    video_id: str
    day: date
    impressions: int
    raw_ctr: float


@dataclass(frozen=True)
class Snapshot:
    id: int
    video_id: str
    taken_at: str
    title: str
    description: str
    tags: list[str]
    thumbnail_url: str
    thumbnail_local_path: str


@dataclass(frozen=True)
class Experiment:
    id: int
    video_id: str
    change_type: str
    hypothesis: str
    old_snapshot_id: int
    new_value: str
    applied_at: str | None
    baseline_metrics: dict
    status: str  # planned | applied | measured | rolled_back
    rolled_back_at: str | None


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Storage(Protocol):
    def save_channel(self, channel_id: str, title: str) -> None: ...

    def add_quota_units(self, pacific_date: str, units: int) -> None: ...

    def quota_units_used(self, pacific_date: str) -> int: ...

    def reach_reports(self, channel_id: str) -> dict[date, str]:
        """Days with a stored reach report, and the id of that report."""
        ...

    def replace_reach_day(self, channel_id: str, day: date, report_id: str, rows: list[ReachRow]) -> None: ...

    def reach_rows(self, channel_id: str) -> list[ReachRow]: ...

    def add_snapshot(
        self,
        *,
        channel_id: str,
        video_id: str,
        title: str,
        description: str,
        tags: list[str],
        thumbnail_url: str,
        thumbnail_local_path: str,
    ) -> int: ...

    def snapshot(self, snapshot_id: int) -> Snapshot: ...

    def add_experiment(
        self,
        *,
        channel_id: str,
        video_id: str,
        change_type: str,
        hypothesis: str,
        old_snapshot_id: int,
        new_value: str,
        baseline_metrics: dict,
    ) -> int:
        """Record an experiment as planned."""
        ...

    def experiment(self, channel_id: str, experiment_id: int) -> Experiment | None: ...

    def experiments(self, channel_id: str) -> list[Experiment]: ...

    def mark_applied(self, experiment_id: int) -> None: ...

    def mark_rolled_back(self, experiment_id: int) -> None: ...

    def record_thumbnail_write(self, video_id: str, local_path: str) -> None: ...

    def last_thumbnail_write(self, video_id: str) -> tuple[str, datetime] | None:
        """Local path and time of the last thumbnail this tool uploaded."""
        ...


class SqliteStorage:
    """Opens a connection per operation, so it is safe to call from any thread."""

    def __init__(self, path: Path):
        self._path = path
        self._migrate()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._path)
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _migrate(self) -> None:
        with self._connect() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS):
                return
            # Parallel tool calls can get here together, so read the version again under the lock.
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            for script in MIGRATIONS[version:]:
                for statement in script.split(";"):  # executescript would commit and drop the lock
                    db.execute(statement)
            db.execute(f"PRAGMA user_version = {len(MIGRATIONS)}")

    def save_channel(self, channel_id: str, title: str) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO channels VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET title = excluded.title",
                (channel_id, title, _now()),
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

    def reach_reports(self, channel_id: str) -> dict[date, str]:
        with self._connect() as db:
            rows = db.execute("SELECT pacific_date, report_id FROM reach_reports WHERE channel_id = ?", (channel_id,))
            return {date.fromisoformat(day): report_id for day, report_id in rows}

    def replace_reach_day(self, channel_id: str, day: date, report_id: str, rows: list[ReachRow]) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM reach_daily WHERE channel_id = ? AND pacific_date = ?", (channel_id, day.isoformat()))
            db.executemany(
                "INSERT OR REPLACE INTO reach_daily VALUES (?, ?, ?, ?, ?)",
                [(channel_id, row.video_id, row.day.isoformat(), row.impressions, row.raw_ctr) for row in rows],
            )
            db.execute(
                "INSERT OR REPLACE INTO reach_reports VALUES (?, ?, ?)", (channel_id, day.isoformat(), report_id)
            )

    def reach_rows(self, channel_id: str) -> list[ReachRow]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT video_id, pacific_date, impressions, raw_ctr FROM reach_daily WHERE channel_id = ?",
                (channel_id,),
            )
            return [ReachRow(video, date.fromisoformat(day), count, ctr) for video, day, count, ctr in rows]

    def add_snapshot(
        self,
        *,
        channel_id: str,
        video_id: str,
        title: str,
        description: str,
        tags: list[str],
        thumbnail_url: str,
        thumbnail_local_path: str,
    ) -> int:
        tags_json = json.dumps(tags, ensure_ascii=False)
        with self._connect() as db:
            return db.execute(
                "INSERT INTO snapshots (channel_id, video_id, taken_at, title, description, tags_json, "
                "thumbnail_url, thumbnail_local_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (channel_id, video_id, _now(), title, description, tags_json, thumbnail_url, thumbnail_local_path),
            ).lastrowid

    def snapshot(self, snapshot_id: int) -> Snapshot:
        with self._connect() as db:
            row = db.execute(
                "SELECT id, video_id, taken_at, title, description, tags_json, thumbnail_url, "
                "thumbnail_local_path FROM snapshots WHERE id = ?",
                (snapshot_id,),
            ).fetchone()
        return Snapshot(*row[:5], json.loads(row[5]), *row[6:])

    def add_experiment(
        self,
        *,
        channel_id: str,
        video_id: str,
        change_type: str,
        hypothesis: str,
        old_snapshot_id: int,
        new_value: str,
        baseline_metrics: dict,
    ) -> int:
        baseline = json.dumps(baseline_metrics)
        with self._connect() as db:
            return db.execute(
                "INSERT INTO experiments (channel_id, video_id, change_type, hypothesis, old_snapshot_id, "
                "new_value, baseline_metrics_json, status) VALUES (?, ?, ?, ?, ?, ?, ?, 'planned')",
                (channel_id, video_id, change_type, hypothesis, old_snapshot_id, new_value, baseline),
            ).lastrowid

    def experiment(self, channel_id: str, experiment_id: int) -> Experiment | None:
        return next((e for e in self.experiments(channel_id) if e.id == experiment_id), None)

    def experiments(self, channel_id: str) -> list[Experiment]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT id, video_id, change_type, hypothesis, old_snapshot_id, new_value, applied_at, "
                "baseline_metrics_json, status, rolled_back_at FROM experiments WHERE channel_id = ? ORDER BY id",
                (channel_id,),
            ).fetchall()
        return [Experiment(*row[:7], json.loads(row[7] or "{}"), *row[8:]) for row in rows]

    def mark_applied(self, experiment_id: int) -> None:
        with self._connect() as db:
            db.execute("UPDATE experiments SET status = 'applied', applied_at = ? WHERE id = ?", (_now(), experiment_id))

    def mark_rolled_back(self, experiment_id: int) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE experiments SET status = 'rolled_back', rolled_back_at = ? WHERE id = ?",
                (_now(), experiment_id),
            )

    def record_thumbnail_write(self, video_id: str, local_path: str) -> None:
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO thumbnail_writes VALUES (?, ?, ?)", (video_id, local_path, _now()))

    def last_thumbnail_write(self, video_id: str) -> tuple[str, datetime] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT local_path, written_at FROM thumbnail_writes WHERE video_id = ?", (video_id,)
            ).fetchone()
        return (row[0], datetime.fromisoformat(row[1])) if row else None
