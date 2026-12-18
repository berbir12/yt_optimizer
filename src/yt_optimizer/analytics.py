"""YouTube Analytics API v2 queries. Metric names checked against the docs on 2026-12-18."""

from dataclasses import dataclass
from datetime import date
from typing import Any

from googleapiclient.discovery import build

from .google_http import execute

API_NAME = "YouTube Analytics API"
WATCH_METRICS = ["views", "engagedViews", "averageViewDuration", "averageViewPercentage"]


@dataclass(frozen=True)
class WatchStats:
    views: int
    engaged_views: int
    average_view_seconds: float
    average_view_percentage: float


# (position in the video from 0 to 1, share of viewers watching). Rewatching can exceed 1.
RetentionCurve = list[tuple[float, float]]


class AnalyticsClient:
    def __init__(self, http: Any):
        self._api = build("youtubeAnalytics", "v2", http=http, cache_discovery=False)

    def _query(self, start: date, end: date, **arguments: Any) -> list[list]:
        request = self._api.reports().query(
            ids="channel==MINE", startDate=start.isoformat(), endDate=end.isoformat(), **arguments
        )
        return execute(request, API_NAME).get("rows", [])

    def check(self, start: date, end: date) -> None:
        self._query(start, end, metrics="views")

    def watch_stats(self, video_id: str, start: date, end: date) -> WatchStats | None:
        rows = self._query(start, end, metrics=",".join(WATCH_METRICS), filters=f"video=={video_id}")
        if not rows or not rows[0][0]:
            return None
        views, engaged, seconds, percentage = rows[0]
        return WatchStats(int(views), int(engaged or 0), float(seconds), float(percentage))

    def retention(self, video_id: str, start: date, end: date) -> RetentionCurve:
        rows = self._query(
            start,
            end,
            metrics="audienceWatchRatio",
            dimensions="elapsedVideoTimeRatio",
            filters=f"video=={video_id}",
        )
        return sorted((float(position), float(watching)) for position, watching in rows)
