import sqlite3
from datetime import UTC, datetime

from yt_optimizer.quota import QuotaTracker
from yt_optimizer.storage import MIGRATIONS, SqliteStorage


def test_quota_day_rolls_over_at_midnight_pacific(storage):
    now = datetime(2026, 12, 18, 7, 59, tzinfo=UTC)  # 23:59 PST the day before
    tracker = QuotaTracker(storage, lambda: now)
    tracker.charge(50)
    tracker.charge(1)
    assert tracker.summary()["estimated_units_remaining"] == 9949
    now = datetime(2026, 12, 18, 8, 0, tzinfo=UTC)
    assert tracker.summary()["estimated_units_remaining"] == 10_000


def test_reopening_keeps_data(tmp_path):
    path = tmp_path / "a.db"
    SqliteStorage(path).add_quota_units("2026-12-18", 5)
    assert SqliteStorage(path).quota_units_used("2026-12-18") == 5


def test_upgrades_a_phase_1_database(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.executescript(MIGRATIONS[0] + "PRAGMA user_version = 1; INSERT INTO quota_usage VALUES ('2026-12-18', 7);")
    db.close()
    storage = SqliteStorage(path)
    assert storage.quota_units_used("2026-12-18") == 7
    assert storage.reach_rows("UC1") == []
