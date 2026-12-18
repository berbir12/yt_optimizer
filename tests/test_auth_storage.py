import json
import os
import stat

import keyring
import pytest
from google.oauth2.credentials import Credentials
from keyring.errors import NoKeyringError

from yt_optimizer import oauth
from yt_optimizer.errors import NotAuthenticatedError, YtOptimizerError
from yt_optimizer.token_store import LocalTokenStore


@pytest.fixture
def fake_keyring(monkeypatch):
    entries = {}
    monkeypatch.setattr(keyring, "get_password", lambda service, user: entries.get((service, user)))
    monkeypatch.setattr(keyring, "set_password", lambda service, user, value: entries.update({(service, user): value}))
    return entries


@pytest.fixture
def no_keyring(monkeypatch):
    def fail(*args):
        raise NoKeyringError()

    monkeypatch.setattr(keyring, "get_password", fail)
    monkeypatch.setattr(keyring, "set_password", fail)


def credentials():
    return Credentials(token="ACCESS", refresh_token="REFRESH", client_id="ID", client_secret="SECRET")


def test_round_trip_through_keyring(fake_keyring, tmp_path):
    store = LocalTokenStore(tmp_path / "token.json")
    assert oauth.save_credentials(credentials(), store) == "OS keyring"
    assert not (tmp_path / "token.json").exists()
    assert "ACCESS" not in str(fake_keyring)
    loaded = oauth.load_credentials(store)
    assert (loaded.refresh_token, loaded.client_id, loaded.client_secret) == ("REFRESH", "ID", "SECRET")


def test_falls_back_to_private_file(no_keyring, tmp_path):
    path = tmp_path / "token.json"
    path.write_text("stale")
    store = LocalTokenStore(path)
    assert "token.json" in oauth.save_credentials(credentials(), store)
    assert oauth.load_credentials(store).refresh_token == "REFRESH"
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_missing_login(fake_keyring, tmp_path):
    with pytest.raises(NotAuthenticatedError, match="yt-optimizer auth"):
        oauth.load_credentials(LocalTokenStore(tmp_path / "token.json"))


def test_rejects_missing_and_web_clients(tmp_path):
    path = tmp_path / "client.json"
    with pytest.raises(YtOptimizerError, match="No OAuth client file"):
        oauth.run_auth_flow(path)
    path.write_text(json.dumps({"web": {}}))
    with pytest.raises(YtOptimizerError, match="Desktop app"):
        oauth.run_auth_flow(path)
