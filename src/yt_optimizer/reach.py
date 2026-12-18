"""Thumbnail impressions and CTR, from the bulk YouTube Reporting API.

The Analytics query API does not offer these metrics. A report job must exist first; YouTube then
publishes one CSV file per day, which is copied into local storage before it expires.
"""

import csv
import io
from datetime import date, datetime
from typing import Any
from urllib.parse import urlparse

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from .errors import YtOptimizerError
from .google_http import execute, readable_errors
from .quota import PACIFIC
from .storage import ReachRow, Storage

REPORT_TYPE = "channel_reach_basic_a1"
API_NAME = "YouTube Reporting API"


class ReportingClient:
    def __init__(self, http: Any):
        self._http = http
        self._api = build("youtubereporting", "v1", http=http, cache_discovery=False)

    def _list_all(self, collection: Any, key: str, **arguments: Any) -> list[dict]:
        items: list[dict] = []
        page_token = None
        while True:
            page = execute(collection.list(pageToken=page_token, **arguments), API_NAME)
            items += page.get(key, [])
            page_token = page.get("nextPageToken")
            if not page_token:
                return items

    def reach_job(self) -> dict | None:
        jobs = self._list_all(self._api.jobs(), "jobs", includeSystemManaged=True)
        return next((job for job in jobs if job["reportTypeId"] == REPORT_TYPE), None)

    def ensure_reach_job(self) -> tuple[dict, bool]:
        """Return the job and whether it was created just now."""
        job = self.reach_job()
        if job:
            return job, False
        types = self._list_all(self._api.reportTypes(), "reportTypes", includeSystemManaged=True)
        if not any(report_type["id"] == REPORT_TYPE for report_type in types):
            raise YtOptimizerError(
                f"YouTube does not offer the {REPORT_TYPE} report to this channel, so impressions "
                "and CTR are unavailable."
            )
        body = {"reportTypeId": REPORT_TYPE, "name": "yt-optimizer reach"}
        return execute(self._api.jobs().create(body=body), API_NAME), True

    def reports(self, job_id: str) -> list[dict]:
        return self._list_all(self._api.jobs().reports(), "reports", jobId=job_id)

    def download(self, url: str) -> str:
        host = urlparse(url).hostname or ""
        if not host.endswith(".googleapis.com"):  # the request carries the access token
            raise YtOptimizerError(f"Refusing to download a report from unexpected host {host!r}.")
        with readable_errors(API_NAME):
            response, content = self._http.request(url, method="GET")
            if response.status != 200:
                raise HttpError(response, content, uri=url)
        return content.decode("utf-8")


def _parse_date(text: str) -> date:
    # The docs do not give the format. fromisoformat reads both 20261218 and 2026-12-18.
    return date.fromisoformat(text)


def parse_report(text: str) -> list[ReachRow]:
    return [
        ReachRow(
            video_id=row["video_id"],
            day=_parse_date(row["date"]),
            impressions=int(float(row["video_thumbnail_impressions"] or 0)),
            raw_ctr=float(row["video_thumbnail_impressions_ctr"] or 0),
        )
        for row in csv.DictReader(io.StringIO(text))
    ]


def sync_reach(reporting: ReportingClient, storage: Storage, channel_id: str) -> str | None:
    """Download new daily reports. Returns a caveat if no reach data can be expected yet."""
    job = reporting.reach_job()
    if not job:
        return "There is no impressions report job yet. Run `yt-optimizer auth` to create it."

    # A correction arrives as a second report for the same day: keep only the newest.
    newest: dict[date, dict] = {}
    for report in sorted(reporting.reports(job["id"]), key=lambda r: datetime.fromisoformat(r["createTime"])):
        newest[datetime.fromisoformat(report["startTime"]).astimezone(PACIFIC).date()] = report

    stored = storage.reach_reports(channel_id)
    for day, report in newest.items():
        if stored.get(day) != report["id"]:
            rows = parse_report(reporting.download(report["downloadUrl"]))
            storage.replace_reach_day(channel_id, day, report["id"], rows)
    if not stored and not newest:
        return "YouTube has not published the first impressions report yet. It takes 1 to 2 days after `auth`."
    return None
