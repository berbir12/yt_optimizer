"""Confirms that each Google API the project relies on accepts the saved login."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from .errors import YtOptimizerError
from .storage import Storage
from .youtube import YouTubeClient, execute


def _check_data_api(client: YouTubeClient, storage: Storage) -> str:
    channel = client.my_channel()
    storage.save_channel(channel["id"], channel["snippet"]["title"])
    return f"connected to {channel['snippet']['title']} ({channel['id']})"


def _check_analytics(credentials: Credentials) -> str:
    today = datetime.now(UTC).date()
    api = build("youtubeAnalytics", "v2", credentials=credentials, cache_discovery=False)
    request = api.reports().query(
        ids="channel==MINE",
        startDate=(today - timedelta(days=30)).isoformat(),
        endDate=today.isoformat(),
        metrics="views",
    )
    execute(request, "YouTube Analytics API")
    return "ok"


def _check_reporting(credentials: Credentials) -> str:
    api = build("youtubereporting", "v1", credentials=credentials, cache_discovery=False)
    execute(api.jobs().list(), "YouTube Reporting API")
    return "ok"


def run_checks(client: YouTubeClient, storage: Storage, credentials: Credentials) -> bool:
    checks: list[tuple[str, Callable[[], str]]] = [
        ("YouTube Data API v3", lambda: _check_data_api(client, storage)),
        ("YouTube Analytics API", lambda: _check_analytics(credentials)),
        ("YouTube Reporting API", lambda: _check_reporting(credentials)),
    ]
    all_passed = True
    for name, check in checks:
        try:
            print(f"[ok]   {name}: {check()}")
        except YtOptimizerError as error:
            all_passed = False
            print(f"[fail] {name}: {error}")
    return all_passed
