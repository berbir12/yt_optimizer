"""OAuth flow and credential (de)serialization."""

import json
from pathlib import Path

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from .errors import NotAuthenticatedError, YtOptimizerError
from .token_store import TokenStore

SCOPES = [
    # Read the channel and videos, update metadata, set thumbnails. youtube.readonly cannot
    # write. This scope also permits deletion, but no code here ever calls a delete method.
    "https://www.googleapis.com/auth/youtube.force-ssl",
    # Read non-monetary analytics, and manage the bulk report jobs that carry impressions/CTR.
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]
TOKEN_URI = "https://oauth2.googleapis.com/token"


def run_auth_flow(client_secrets: Path) -> Credentials:
    if not client_secrets.is_file():
        raise YtOptimizerError(
            f"No OAuth client file at {client_secrets}. Download the JSON for a 'Desktop app' "
            "OAuth client from Google Cloud and pass it with --client-secrets."
        )
    try:
        is_desktop = "installed" in json.loads(client_secrets.read_text(encoding="utf-8"))
    except ValueError as error:
        raise YtOptimizerError(f"{client_secrets} is not valid JSON.") from error
    if not is_desktop:
        raise YtOptimizerError("That OAuth client is not a 'Desktop app' client. Create one of that type.")

    flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets), SCOPES)
    try:
        # prompt=consent: Google only returns a refresh token on first consent otherwise.
        credentials = flow.run_local_server(port=0, prompt="consent")
    except Warning as error:  # oauthlib raises a Warning when granted scopes differ
        raise YtOptimizerError("Not all permissions were granted. Retry and tick every checkbox.") from error
    if not credentials.refresh_token:
        raise YtOptimizerError("Google did not return a refresh token. Run auth again.")
    return credentials


def save_credentials(credentials: Credentials, store: TokenStore) -> str:
    # The access token is left out: it lasts an hour, and Windows Credential Manager caps
    # entries at 2560 bytes.
    return store.save(
        json.dumps(
            {
                "client_id": credentials.client_id,
                "client_secret": credentials.client_secret,
                "refresh_token": credentials.refresh_token,
                "scopes": SCOPES,
            }
        )
    )


def load_credentials(store: TokenStore) -> Credentials:
    secret = store.load()
    if not secret:
        raise NotAuthenticatedError("No YouTube channel is connected. Run `yt-optimizer auth` in a terminal.")
    saved = json.loads(secret)
    return Credentials(
        token=None,
        refresh_token=saved["refresh_token"],
        token_uri=TOKEN_URI,
        client_id=saved["client_id"],
        client_secret=saved["client_secret"],
        scopes=saved["scopes"],
    )
