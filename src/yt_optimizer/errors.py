"""Errors whose message is safe and useful to show to the user."""

from googleapiclient.errors import HttpError


class YtOptimizerError(Exception):
    pass


class NotAuthenticatedError(YtOptimizerError):
    pass


def error_reason(error: HttpError) -> str:
    details = error.error_details if isinstance(error.error_details, list) else []
    for detail in details:
        if isinstance(detail, dict) and detail.get("reason"):
            return detail["reason"]
    return ""


def explain_http_error(error: HttpError, api_name: str) -> YtOptimizerError:
    reason = error_reason(error)
    status = error.resp.status
    if reason in {"accessNotConfigured", "SERVICE_DISABLED"}:
        message = (
            f"{api_name} is not enabled in your Google Cloud project. Enable it under "
            "APIs & Services > Library, wait a minute, then retry."
        )
    elif reason in {"quotaExceeded", "dailyLimitExceeded"}:
        message = f"{api_name} daily quota is used up. It resets at midnight Pacific time."
    elif status == 429 or reason in {"rateLimitExceeded", "userRateLimitExceeded"}:
        message = f"{api_name} is rate limiting requests. Wait a minute, then retry."
    elif status == 401 or reason in {"insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}:
        message = f"{api_name} rejected the credentials. Run `yt-optimizer auth` again."
    else:
        message = f"{api_name} returned HTTP {status} ({reason or 'no reason given'}): {error.reason}"
    return YtOptimizerError(message)
