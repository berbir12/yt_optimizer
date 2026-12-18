"""Command line: `yt-optimizer` serves MCP over stdio; `auth` and `check` set it up."""

import argparse
import sys
from pathlib import Path

from . import oauth, paths
from .connection_check import run_checks
from .errors import YtOptimizerError
from .quota import QuotaTracker
from .server import create_server
from .storage import SqliteStorage
from .token_store import LocalTokenStore
from .youtube import YouTubeClient


def _check() -> int:
    credentials = oauth.load_credentials(LocalTokenStore(paths.token_file_path()))
    storage = SqliteStorage(paths.database_path())
    client = YouTubeClient(QuotaTracker(storage), credentials=credentials)
    # Channel titles can hold characters the Windows console code page cannot print.
    sys.stdout.reconfigure(errors="replace")
    return 0 if run_checks(client, storage, credentials) else 1


def _auth(client_secrets: Path) -> int:
    credentials = oauth.run_auth_flow(client_secrets)
    location = oauth.save_credentials(credentials, LocalTokenStore(paths.token_file_path()))
    print(f"Login saved to: {location}")
    return _check()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="yt-optimizer", description="YouTube post-upload optimizer (MCP server).")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("serve", help="run the MCP server over stdio (default)")
    auth = commands.add_parser("auth", help="connect your YouTube channel")
    auth.add_argument("--client-secrets", type=Path, help="OAuth client JSON downloaded from Google Cloud")
    commands.add_parser("check", help="check the saved login against each Google API")
    args = parser.parse_args(argv)

    try:
        if args.command == "auth":
            return _auth(args.client_secrets or paths.default_client_secrets_path())
        if args.command == "check":
            return _check()
    except YtOptimizerError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    create_server().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
