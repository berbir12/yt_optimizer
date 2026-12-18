"""Shared plumbing for Google API calls: an authorized transport and readable errors."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httplib2
from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials
from google_auth_httplib2 import AuthorizedHttp
from googleapiclient.errors import HttpError

from .errors import NotAuthenticatedError, YtOptimizerError, explain_http_error


def authorized_http(credentials: Credentials) -> AuthorizedHttp:
    return AuthorizedHttp(credentials, http=httplib2.Http(timeout=60))


@contextmanager
def readable_errors(api_name: str) -> Iterator[None]:
    try:
        yield
    except HttpError as error:
        raise explain_http_error(error, api_name) from error
    except RefreshError as error:
        raise NotAuthenticatedError(
            "Google rejected the saved login. Run `yt-optimizer auth` again. If this happens every "
            "7 days, your OAuth app is in 'Testing': publish it (see the README), then run auth."
        ) from error
    except (TransportError, httplib2.HttpLib2Error, OSError) as error:
        raise YtOptimizerError(f"Could not reach {api_name}: {error}") from error


def execute(request: Any, api_name: str) -> dict:
    with readable_errors(api_name):
        return request.execute()
