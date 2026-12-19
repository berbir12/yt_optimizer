import socket
from datetime import UTC, datetime
from pathlib import Path

import pytest

from yt_optimizer.analytics import AnalyticsClient
from yt_optimizer.fake_youtube import FakeYouTube
from yt_optimizer.quota import QuotaTracker
from yt_optimizer.reach import ReportingClient
from yt_optimizer.services import Services
from yt_optimizer.storage import SqliteStorage
from yt_optimizer.thumbnails import ThumbnailStore
from yt_optimizer.youtube import YouTubeClient


def pytest_configure(config):
    # pytest does not create missing parents of --basetemp, so a fresh clone would fail.
    Path(config.option.basetemp).parent.mkdir(parents=True, exist_ok=True)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("tests must not use the network")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.fixture
def storage(tmp_path):
    return SqliteStorage(tmp_path / "test.db")


@pytest.fixture
def fake_youtube():
    return FakeYouTube()


@pytest.fixture
def client(fake_youtube, storage):
    # A fixed clock, so that tests do not fail while the quota day changes at midnight Pacific.
    return YouTubeClient(QuotaTracker(storage, lambda: datetime(2026, 12, 18, 20, tzinfo=UTC)), fake_youtube)


@pytest.fixture
def services(fake_youtube, storage, client, tmp_path):
    thumbnails = ThumbnailStore(fake_youtube, tmp_path / "thumbnails")
    return Services(storage, client, AnalyticsClient(fake_youtube), ReportingClient(fake_youtube), thumbnails)
