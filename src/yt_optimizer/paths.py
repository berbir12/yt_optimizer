"""Where local data lives. Override with YT_OPTIMIZER_HOME."""

import os
from pathlib import Path

from platformdirs import user_data_path


def data_dir() -> Path:
    override = os.environ.get("YT_OPTIMIZER_HOME")
    path = Path(override).expanduser() if override else user_data_path("yt-optimizer", appauthor=False)
    path.mkdir(parents=True, exist_ok=True)
    return path


def database_path() -> Path:
    return data_dir() / "yt-optimizer.db"


def default_client_secrets_path() -> Path:
    return data_dir() / "client_secret.json"


def thumbnails_dir() -> Path:
    return data_dir() / "thumbnails"


def token_file_path() -> Path:
    return data_dir() / "token.json"
