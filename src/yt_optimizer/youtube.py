"""Thin client over the YouTube Data API: quota accounting and readable errors."""

from collections.abc import Iterator
from typing import Any

from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from httplib2 import HttpLib2Error

from .errors import NotAuthenticatedError, YtOptimizerError, explain_http_error
from .quota import READ_COST, QuotaTracker

PAGE_SIZE = 50


def execute(request: Any, api_name: str) -> dict:
    try:
        return request.execute()
    except HttpError as error:
        raise explain_http_error(error, api_name) from error
    except RefreshError as error:
        raise NotAuthenticatedError(
            "Google rejected the saved login. Run `yt-optimizer auth` again. If this happens "
            "every 7 days, your OAuth app is still in 'Testing' publishing status."
        ) from error
    except (TransportError, HttpLib2Error, OSError) as error:
        raise YtOptimizerError(f"Could not reach {api_name}: {error}") from error


class YouTubeClient:
    def __init__(self, quota: QuotaTracker, **build_args: Any):
        """build_args go to googleapiclient's build(): credentials=... or http=..."""
        self.quota = quota
        self._api = build("youtube", "v3", cache_discovery=False, **build_args)

    def _read(self, request: Any) -> dict:
        self.quota.charge(READ_COST)  # charged up front: Google bills failed calls too
        return execute(request, "YouTube Data API v3")

    def my_channel(self) -> dict:
        response = self._read(self._api.channels().list(part="snippet,contentDetails", mine=True))
        if not response.get("items"):
            raise YtOptimizerError(
                "This Google account has no YouTube channel. If yours is a Brand Account, run "
                "`yt-optimizer auth` again and pick the channel itself on the account screen."
            )
        return response["items"][0]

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
                request = self._api.videos().list(part="snippet,statistics,contentDetails,status", id=",".join(ids))
                yield self._read(request).get("items", [])
            page_token = page.get("nextPageToken")
            if not page_token:
                return
