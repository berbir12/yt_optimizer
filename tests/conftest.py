import json
import socket
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httplib2
import pytest

from yt_optimizer.quota import QuotaTracker
from yt_optimizer.storage import SqliteStorage
from yt_optimizer.youtube import YouTubeClient


def pytest_configure(config):
    # pytest does not create missing parents of --basetemp, so a fresh clone would fail.
    Path(config.option.basetemp).parent.mkdir(parents=True, exist_ok=True)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("tests must not use the network")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)


class FakeYouTube:
    """Stands in for httplib2.Http and answers like the Data API."""

    def __init__(self):
        self.videos = []
        self.has_channel = True
        self.error = None
        self.calls = []

    def request(self, uri, method="GET", **kwargs):
        url = urlparse(uri)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        endpoint = url.path.rsplit("/", 1)[-1]
        self.calls.append(endpoint)
        assert method == "GET"
        if self.error:
            status, reason = self.error
            body = {"error": {"code": status, "message": "nope", "errors": [{"reason": reason}]}}
            return self._reply(status, body)
        return self._reply(200, getattr(self, f"_{endpoint}")(query))

    def _reply(self, status, body):
        response = httplib2.Response({"status": status, "content-type": "application/json"})
        return response, json.dumps(body).encode()

    def _channels(self, query):
        channel = {
            "id": "UC1",
            "snippet": {"title": "Test Channel"},
            "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}},
        }
        return {"items": [channel]} if self.has_channel else {"pageInfo": {"totalResults": 0}}

    def _playlistItems(self, query):
        assert query["playlistId"] == "UU1"
        start, size = int(query.get("pageToken", 0)), int(query["maxResults"])
        page = {"items": [{"contentDetails": {"videoId": v["id"]}} for v in self.videos[start : start + size]]}
        if start + size < len(self.videos):
            page["nextPageToken"] = str(start + size)
        return page

    def _videos(self, query):
        wanted = query["id"].split(",")
        return {"items": [v for v in self.videos if v["id"] in wanted]}


@pytest.fixture
def storage(tmp_path):
    return SqliteStorage(tmp_path / "test.db")


@pytest.fixture
def fake_youtube():
    return FakeYouTube()


@pytest.fixture
def client(fake_youtube, storage):
    return YouTubeClient(QuotaTracker(storage), http=fake_youtube)
