"""Local copies of thumbnails, so that a rollback can upload the old image again."""

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httplib2

from .errors import YtOptimizerError
from .storage import Storage

# Best first. shortsAspectRatio is the vertical image of a Short with a custom thumbnail.
SIZES = ["shortsAspectRatio", "maxres", "standard", "high", "medium", "default"]
MAX_BYTES = 50 * 1024 * 1024
# YouTube's image servers may keep serving the previous image for 2 hours after a change.
STALE_FOR = timedelta(hours=24)
IMAGE_TYPES = {b"\xff\xd8\xff": ("image/jpeg", ".jpg"), b"\x89PNG\r\n\x1a\n": ("image/png", ".png")}


def image_type(content: bytes) -> tuple[str, str]:
    """(MIME type, file extension), judged by content because extensions can lie."""
    for signature, kind in IMAGE_TYPES.items():
        if content.startswith(signature):
            return kind
    raise YtOptimizerError("The thumbnail must be a JPEG or PNG image.")


def read_image(path: str) -> bytes:
    file = Path(path).expanduser()
    if not file.is_absolute():
        raise YtOptimizerError("Give the full path of the thumbnail image.")
    if not file.is_file():
        raise YtOptimizerError(f"There is no file at {file}.")
    if file.stat().st_size > MAX_BYTES:
        raise YtOptimizerError("The thumbnail is over YouTube's 50 MB limit.")
    content = file.read_bytes()
    image_type(content)
    return content


def best_url(video: dict) -> str:
    available = video["snippet"]["thumbnails"]
    return next(available[size]["url"] for size in SIZES if size in available)


class ThumbnailStore:
    def __init__(self, http: Any, folder: Path):
        """http must not be authorized: images come from a public server."""
        self._http = http
        self._folder = folder

    def keep(self, content: bytes) -> str:
        self._folder.mkdir(parents=True, exist_ok=True)
        path = self._folder / (hashlib.sha256(content).hexdigest()[:32] + image_type(content)[1])
        if not path.exists() or path.read_bytes() != content:
            path.write_bytes(content)
        return str(path)

    def keep_current(self, storage: Storage, video: dict) -> str:
        """Save the video's current thumbnail and return the local path."""
        ours = storage.last_thumbnail_write(video["id"])
        if ours and datetime.now(UTC) - ours[1] < STALE_FOR and Path(ours[0]).is_file():
            return ours[0]
        url = best_url(video)
        if not (urlparse(url).hostname or "").endswith(".ytimg.com"):
            raise YtOptimizerError("YouTube returned an unexpected thumbnail address, so nothing was changed.")
        try:
            response, content = self._http.request(url, method="GET")
        except (httplib2.HttpLib2Error, OSError) as error:
            raise YtOptimizerError(f"Could not back up the thumbnail, so nothing was changed: {error}") from error
        if response.status != 200:
            raise YtOptimizerError(f"Could not back up the thumbnail (HTTP {response.status}), so nothing was changed.")
        return self.keep(content)
