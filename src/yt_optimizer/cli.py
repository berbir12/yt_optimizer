"""Command line: `yt-optimizer` serves MCP over stdio; `auth` and `check` set it up."""

import argparse
import sys
from pathlib import Path

from . import oauth, paths
from .connection_check import run_checks
from .demo import run_demo
from .errors import YtOptimizerError
from .server import create_server
from .services import open_local_services
from .token_store import LocalTokenStore


def _check(create_reach_job: bool = False) -> int:
    services = open_local_services()
    # Channel titles can hold characters the Windows console code page cannot print.
    sys.stdout.reconfigure(errors="replace")
    return 0 if run_checks(services, create_reach_job) else 1


def _auth(client_secrets: Path) -> int:
    credentials = oauth.run_auth_flow(client_secrets)
    location = oauth.save_credentials(credentials, LocalTokenStore(paths.token_file_path()))
    print(f"Login saved to: {location}")
    return _check(create_reach_job=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="yt-optimizer", description="YouTube post-upload optimizer (MCP server).")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("serve", help="run the MCP server over stdio (default)")
    auth = commands.add_parser("auth", help="connect your YouTube channel and start collecting impressions")
    auth.add_argument("--client-secrets", type=Path, help="OAuth client JSON downloaded from Google Cloud")
    commands.add_parser("check", help="check the saved login against each Google API")
    demo = commands.add_parser("demo", help="try the tools on a simulated channel, without any setup")
    demo.add_argument("--serve", action="store_true", help="serve the simulated channel over MCP, to use with Claude")
    args = parser.parse_args(argv)

    try:
        if args.command == "auth":
            return _auth(args.client_secrets or paths.default_client_secrets_path())
        if args.command == "check":
            return _check()
        if args.command == "demo":
            return run_demo(args.serve)
    except YtOptimizerError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    create_server().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
