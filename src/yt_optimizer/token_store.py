"""OAuth secret storage: OS keyring first, owner-only file as the fallback."""

import os
from pathlib import Path
from typing import Protocol

import keyring
from keyring.errors import KeyringError

SERVICE = "yt-optimizer"
ACCOUNT = "default"


class TokenStore(Protocol):
    def load(self) -> str | None: ...

    def save(self, secret: str) -> str:
        """Persist the secret and return a human-readable description of where it went."""
        ...


class LocalTokenStore:
    def __init__(self, fallback_file: Path):
        self._file = fallback_file

    def load(self) -> str | None:
        # The file wins: it only exists when the latest save could not use the keyring.
        if self._file.exists():
            return self._file.read_text(encoding="utf-8")
        try:
            return keyring.get_password(SERVICE, ACCOUNT)
        except KeyringError:
            return None

    def save(self, secret: str) -> str:
        try:
            keyring.set_password(SERVICE, ACCOUNT, secret)
        except KeyringError:
            self._save_file(secret)
            return f"file {self._file}"
        self._file.unlink(missing_ok=True)
        return "OS keyring"

    def _save_file(self, secret: str) -> None:
        # Recreate the file so the mode applies even if an older one was more permissive.
        # Windows ignores the mode; there the user profile's ACL restricts access.
        self._file.unlink(missing_ok=True)
        descriptor = os.open(self._file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(secret)
