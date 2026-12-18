"""Confirms that each Google API the project relies on accepts the saved login."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from .errors import YtOptimizerError
from .services import Services


def _check_data_api(services: Services) -> str:
    channel = services.youtube.my_channel()
    services.storage.save_channel(channel["id"], channel["snippet"]["title"])
    return f"connected to {channel['snippet']['title']} ({channel['id']})"


def _check_analytics(services: Services) -> str:
    today = datetime.now(UTC).date()
    services.analytics.check(today - timedelta(days=30), today)
    return "ok"


def _check_reach_job(services: Services, create: bool) -> str:
    if create:
        job, created = services.reporting.ensure_reach_job()
        if created:
            return "impressions report job created. The first data arrives in 1 to 2 days."
    else:
        job = services.reporting.reach_job()
        if not job:
            raise YtOptimizerError("No impressions report job yet. Run `yt-optimizer auth` to create it.")
    return f"impressions report job active since {job['createTime'][:10]}"


def run_checks(services: Services, create_reach_job: bool) -> bool:
    checks: list[tuple[str, Callable[[], str]]] = [
        ("YouTube Data API v3", lambda: _check_data_api(services)),
        ("YouTube Analytics API", lambda: _check_analytics(services)),
        ("YouTube Reporting API", lambda: _check_reach_job(services, create_reach_job)),
    ]
    all_passed = True
    for name, check in checks:
        try:
            print(f"[ok]   {name}: {check()}")
        except YtOptimizerError as error:
            all_passed = False
            print(f"[fail] {name}: {error}")
    return all_passed
