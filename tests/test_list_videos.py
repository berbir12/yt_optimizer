from datetime import UTC, datetime, timedelta

import pytest

from yt_optimizer.errors import YtOptimizerError
from yt_optimizer.videos import duration_seconds, list_videos

NOW = datetime(2026, 12, 18, 12, tzinfo=UTC)


def make_video(video_id, age_days, privacy="public", **statistics):
    published = (NOW - timedelta(days=age_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "id": video_id,
        "snippet": {"title": f"Title {video_id}", "publishedAt": published},
        "statistics": statistics or {"viewCount": "100", "likeCount": "5", "commentCount": "1"},
        "contentDetails": {"duration": "PT2M5S"},
        "status": {"privacyStatus": privacy},
    }


def ids(result):
    return [video["video_id"] for video in result["videos"]]


def test_filters_young_and_private_videos(client, fake_youtube):
    fake_youtube.videos = [
        make_video("new", 1),
        make_video("secret", 5, privacy="private"),
        make_video("unlisted", 6, privacy="unlisted"),
        make_video("old", 10),
    ]
    result = list_videos(client, 20, 3, NOW)
    assert ids(result) == ["unlisted", "old"]
    old = result["videos"][1]
    assert old["views"] == 100
    assert old["lifetime_views_per_day"] == 10
    assert old["duration_seconds"] == 125


def test_hidden_counts_are_none_not_zero(client, fake_youtube):
    fake_youtube.videos = [make_video("a", 5, viewCount="0")]
    video = list_videos(client, 20, 3, NOW)["videos"][0]
    assert (video["views"], video["likes"], video["comments"]) == (0, None, None)


def test_stops_paging_at_limit(client, fake_youtube):
    fake_youtube.videos = [make_video(f"v{n}", 5 + n) for n in range(120)]
    result = list_videos(client, 10, 3, NOW)
    assert ids(result) == [f"v{n}" for n in range(10)]
    assert fake_youtube.calls == ["channels", "playlistItems", "videos"]
    assert result["quota"]["estimated_units_used_today"] == 3


def test_follows_pages_until_limit(client, fake_youtube):
    fake_youtube.videos = [make_video(f"v{n}", 5 + n) for n in range(120)]
    assert len(ids(list_videos(client, 110, 3, NOW))) == 110


def test_empty_channel(client):
    assert list_videos(client, 20, 3, NOW)["videos"] == []


def test_account_without_channel(client, fake_youtube):
    fake_youtube.has_channel = False
    with pytest.raises(YtOptimizerError, match="no YouTube channel"):
        list_videos(client, 20, 3, NOW)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        ((403, "quotaExceeded"), "midnight Pacific"),
        ((403, "accessNotConfigured"), "not enabled"),
        ((429, "rateLimitExceeded"), "Wait a minute"),
        ((401, "authError"), "yt-optimizer auth"),
        ((500, "backendError"), "HTTP 500"),
    ],
)
def test_api_errors_are_readable_and_still_charged(client, fake_youtube, error, message):
    fake_youtube.error = error
    with pytest.raises(YtOptimizerError, match=message):
        list_videos(client, 20, 3, NOW)
    assert client.quota.summary()["estimated_units_used_today"] == 1


@pytest.mark.parametrize(
    ("iso", "seconds"), [("PT45S", 45), ("PT1H2M3S", 3723), ("P1DT1S", 86401), ("P0D", 0), ("", None)]
)
def test_duration_seconds(iso, seconds):
    assert duration_seconds(iso) == seconds
