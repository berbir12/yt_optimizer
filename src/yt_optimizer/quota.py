"""Local estimate of Data API quota use: only this tool's own calls are counted."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from .errors import YtOptimizerError
from .storage import Storage

DAILY_UNITS = 10_000
READ_COST = 1  # channels.list, playlistItems.list, videos.list (checked 2026-12-18)
WRITE_COST = 50  # videos.update, thumbnails.set
PACIFIC = ZoneInfo("America/Los_Angeles")


def pacific_day(timestamp: str) -> date:
    return datetime.fromisoformat(timestamp).astimezone(PACIFIC).date()


class QuotaTracker:
    def __init__(self, storage: Storage, now: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self._storage = storage
        self._now = now

    def _today(self) -> str:
        return self._now().astimezone(PACIFIC).date().isoformat()

    def charge(self, units: int) -> None:
        self._storage.add_quota_units(self._today(), units)

    def require(self, units: int) -> None:
        """Refuse work that would go over the daily budget."""
        remaining = self.summary()["estimated_units_remaining"]
        if units > remaining:
            raise YtOptimizerError(
                f"This needs {units} quota units and about {remaining} are left today, so nothing was changed. "
                "Quota resets at midnight Pacific time."
            )

    def summary(self) -> dict:
        used = self._storage.quota_units_used(self._today())
        return {
            "estimated_units_used_today": used,
            "estimated_units_remaining": max(0, DAILY_UNITS - used),
            "resets": "midnight Pacific time",
        }
