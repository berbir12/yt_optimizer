import sqlite3
from concurrent.futures import ThreadPoolExecutor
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


def test_parallel_first_use_upgrades_once(tmp_path):
    for attempt in range(10):
        path = tmp_path / f"{attempt}.db"
        with ThreadPoolExecutor(8) as pool:
            stores = list(pool.map(lambda _, path=path: SqliteStorage(path), range(8)))
        assert stores[0].experiments("UC1") == []
