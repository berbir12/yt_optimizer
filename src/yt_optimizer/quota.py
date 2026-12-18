"""Local estimate of Data API quota use: only this tool's own calls are counted."""

from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from .storage import Storage

DAILY_UNITS = 10_000
READ_COST = 1  # channels.list, playlistItems.list, videos.list (checked 2026-12-18)
PACIFIC = ZoneInfo("America/Los_Angeles")


class QuotaTracker:
    def __init__(self, storage: Storage, now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self._storage = storage
        self._now = now

    def _today(self) -> str:
        return self._now().astimezone(PACIFIC).date().isoformat()

    def charge(self, units: int) -> None:
        self._storage.add_quota_units(self._today(), units)

    def summary(self) -> dict:
        used = self._storage.quota_units_used(self._today())
        return {
            "estimated_units_used_today": used,
            "estimated_units_remaining": max(0, DAILY_UNITS - used),
            "resets": "midnight Pacific time",
        }
