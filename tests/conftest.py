import json
import socket
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httplib2
import pytest

from yt_optimizer.analytics import AnalyticsClient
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


class FakeYouTube:
    """Stands in for httplib2.Http and answers like the Data, Analytics and Reporting APIs."""

    def __init__(self):
        self.videos = []
        self.has_channel = True
        self.error = None
        self.calls = []
        self.watch = {}  # video id -> [views, engagedViews, averageViewDuration, averageViewPercentage]
        self.content_types = {}  # video id -> creatorContentType, long videos by default
        self.curves = {}  # video id -> [[position, watching], ...]
        self.queries = []
        self.report_types = ["channel_basic_a3", "channel_reach_basic_a1"]
        self.jobs = []
        self.reports = []
        self.files = {}  # download url -> csv text
        self.images = {}  # thumbnail url -> bytes served by the image server
        self.uploaded = {}  # video id -> bytes of its real current thumbnail
        self.write_error = None

    def request(self, uri, method="GET", **kwargs):
        url = urlparse(uri)
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        endpoint = url.path.rsplit("/", 1)[-1]
        self.calls.append(endpoint)
        if url.hostname == "i.ytimg.com":
            assert "authorization" not in {key.lower() for key in kwargs.get("headers") or {}}
            image = self.images.get(uri)
            return httplib2.Response({"status": 200 if image else 404}), image or b""
        if method != "GET" and url.path != "/v1/jobs":
            return self._change(method, url.path, query, kwargs["body"])
        if method == "POST":
            job = {**json.loads(kwargs["body"]), "id": "job1", "createTime": "2026-12-18T00:00:00Z"}
            self.jobs.append(job)
            return self._reply(200, job)
        assert method == "GET"
        if self.error:
            status, reason = self.error
            body = {"error": {"code": status, "message": "nope", "errors": [{"reason": reason}]}}
            return self._reply(status, body)
        if uri in self.files:
            return httplib2.Response({"status": 200}), self.files[uri].encode()
        if url.path == "/v2/reports":
            return self._reply(200, self._analytics(query))
        if url.path == "/v1/reportTypes":
            return self._reply(200, {"reportTypes": [{"id": name} for name in self.report_types]})
        if url.path == "/v1/jobs":
            return self._reply(200, {"jobs": self.jobs})
        if url.path == "/v1/jobs/job1/reports":
            return self._reply(200, {"reports": self.reports})
        return self._reply(200, getattr(self, f"_{endpoint}")(query))

    def _change(self, method, path, query, body):
        if self.write_error:
            status, reason = self.write_error
            return self._reply(status, {"error": {"code": status, "message": "nope", "errors": [{"reason": reason}]}})
        if (method, path) == ("POST", "/upload/youtube/v3/thumbnails/set"):
            # As on YouTube, the image server keeps serving the old picture for a while.
            self.uploaded[query["videoId"]] = body
            return self._reply(200, {"items": []})
        assert (method, path, query["part"]) == ("PUT", "/youtube/v3/videos", "snippet")
        sent = json.loads(body)
        video = next(v for v in self.videos if v["id"] == sent["id"])
        new = sent["snippet"]
        assert new["title"] and new["categoryId"]
        snippet = video["snippet"]
        # Whatever is left out is erased or reset, except the default language.
        snippet.update(title=new["title"], categoryId=new["categoryId"], description=new.get("description", ""))
        snippet["defaultAudioLanguage"] = new.get("defaultAudioLanguage", "en-US")
        snippet.pop("tags", None)
        if new.get("tags"):
            snippet["tags"] = new["tags"]
        return self._reply(200, video)

    def _reply(self, status, body):
        response = httplib2.Response({"status": status, "content-type": "application/json"})
        return response, json.dumps(body).encode()

    def _analytics(self, query):
        self.queries.append(query)
        video_id = query["filters"].removeprefix("video==")
        if query.get("dimensions") == "elapsedVideoTimeRatio":
            return {"rows": self.curves.get(video_id, [])}
        content_type = self.content_types.get(video_id, "videoOnDemand")
        return {"rows": [[content_type, *self.watch[video_id]]] if video_id in self.watch else []}

    def add_reach_report(self, day, rows, report_id=None, created="2026-12-18T00:00:00Z"):
        report_id = report_id or f"r{day}"
        url = f"https://youtubereporting.googleapis.com/v1/media/{report_id}?alt=media"
        self.reports.append(
            {"id": report_id, "startTime": f"{day}T08:00:00Z", "createTime": created, "downloadUrl": url}
        )
        lines = ["date,channel_id,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr"]
        lines += [f"{str(day).replace('-', '')},UC1,{video},{count},{ctr}" for video, count, ctr in rows]
        self.files[url] = "\n".join(lines) + "\n"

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
    return YouTubeClient(QuotaTracker(storage), fake_youtube)


@pytest.fixture
def services(fake_youtube, storage, client, tmp_path):
    thumbnails = ThumbnailStore(fake_youtube, tmp_path / "thumbnails")
    return Services(storage, client, AnalyticsClient(fake_youtube), ReportingClient(fake_youtube), thumbnails)
