"""Thin client over the YouTube Data API, with quota accounting."""

from collections.abc import Iterator
from typing import Any

from googleapiclient.discovery import build
from googleapiclient.http import MediaInMemoryUpload

from .errors import YtOptimizerError
from .google_http import execute
from .quota import READ_COST, WRITE_COST, QuotaTracker

API_NAME = "YouTube Data API v3"
PAGE_SIZE = 50
VIDEO_PARTS = "snippet,statistics,contentDetails,status"


class YouTubeClient:
    def __init__(self, quota: QuotaTracker, http: Any):
        self.quota = quota
        self._api = build("youtube", "v3", http=http, cache_discovery=False)

    def _read(self, request: Any) -> dict:
        self.quota.charge(READ_COST)  # charged up front: Google bills failed calls too
        return execute(request, API_NAME)

    def _write(self, request: Any) -> dict:
        self.quota.require(WRITE_COST)
        self.quota.charge(WRITE_COST)
        return execute(request, API_NAME)

    def update_snippet(self, video_id: str, snippet: dict) -> dict:
        """snippet must be complete: YouTube clears what is missing."""
        return self._write(self._api.videos().update(part="snippet", body={"id": video_id, "snippet": snippet}))

    def set_thumbnail(self, video_id: str, content: bytes, mime_type: str) -> None:
        media = MediaInMemoryUpload(content, mimetype=mime_type)
        self._write(self._api.thumbnails().set(videoId=video_id, media_body=media))

    def my_channel(self) -> dict:
        response = self._read(self._api.channels().list(part="snippet,contentDetails", mine=True))
        if not response.get("items"):
            raise YtOptimizerError(
                "This Google account has no YouTube channel. If yours is a Brand Account, run "
                "`yt-optimizer auth` again and pick the channel itself on the account screen."
            )
        return response["items"][0]

    def video(self, video_id: str, channel_id: str) -> dict:
        request = self._api.videos().list(part=VIDEO_PARTS, id=video_id)
        items = self._read(request).get("items", [])
        if not items or items[0]["snippet"]["channelId"] != channel_id:
            raise YtOptimizerError(f"Video {video_id!r} was not found on the connected channel.")
        return items[0]

    def upload_pages(self, playlist_id: str) -> Iterator[list[dict]]:
        """Yield full video resources one page (up to 50) at a time, in uploads-playlist order."""
        page_token = None
        while True:
            page = self._read(
                self._api.playlistItems().list(
                    part="contentDetails", playlistId=playlist_id, maxResults=PAGE_SIZE, pageToken=page_token
                )
            )
            ids = [item["contentDetails"]["videoId"] for item in page.get("items", [])]
            if ids:
                request = self._api.videos().list(part=VIDEO_PARTS, id=",".join(ids))
                yield self._read(request).get("items", [])
            page_token = page.get("nextPageToken")
            if not page_token:
                return
