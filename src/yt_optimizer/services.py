"""Everything a tool call needs, wired for local use. A hosted version would wire its own."""

from dataclasses import dataclass

import httplib2

from . import oauth, paths
from .analytics import AnalyticsClient
from .google_http import authorized_http
from .quota import QuotaTracker
from .reach import ReportingClient
from .storage import SqliteStorage, Storage
from .thumbnails import ThumbnailStore
from .token_store import LocalTokenStore
from .youtube import YouTubeClient


@dataclass(frozen=True)
class Services:
    storage: Storage
    youtube: YouTubeClient
    analytics: AnalyticsClient
    reporting: ReportingClient
    thumbnails: ThumbnailStore


def open_local_services() -> Services:
    """Built per tool call: httplib2 is not thread-safe, and this picks up a fresh login."""
    http = authorized_http(oauth.load_credentials(LocalTokenStore(paths.token_file_path())))
    storage = SqliteStorage(paths.database_path())
    return Services(
        storage=storage,
        youtube=YouTubeClient(QuotaTracker(storage), http),
        analytics=AnalyticsClient(http),
        reporting=ReportingClient(http),
        thumbnails=ThumbnailStore(httplib2.Http(timeout=60), paths.thumbnails_dir()),
    )
