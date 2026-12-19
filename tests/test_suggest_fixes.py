import pytest
from test_diagnose_video import NOW, channel, upload  # noqa: F401

from yt_optimizer.diagnosis import PRIORITY
from yt_optimizer.suggest_fixes import LONG_TASKS, SHORT_TASKS, suggest_fixes


@pytest.fixture
def with_details(channel):  # noqa: F811
    for number, video in enumerate(channel.videos):
        video["statistics"] = {"viewCount": str(number * 10)}
        video["snippet"]["thumbnails"] = {"default": {"url": "https://i.ytimg.com/x.jpg"}}
    return channel


def test_long_video(services, with_details):
    result = suggest_fixes(services, "target", NOW)
    assert result["diagnosis"]["label"] == "early_dropoff"
    assert result["instructions"]["task"] == LONG_TASKS["early_dropoff"]
    assert "apply_change" in result["instructions"]["apply_to"]
    assert result["current"]["title"] == "Title target"
    # Best first, long videos only, and none whose first 28 days are still running.
    assert result["top_titles"] == []


def test_short_is_about_the_next_upload(services, with_details):
    with_details.content_types["short"] = "shorts"
    result = suggest_fixes(services, "short", NOW)
    assert result["instructions"]["apply_to"].startswith("The next upload")
    assert result["instructions"]["task"] == SHORT_TASKS["insufficient_data"]  # no other Shorts here


def test_top_titles_are_ranked(services, with_details):
    for video in with_details.videos:
        if video["id"].startswith("p"):
            video["snippet"]["publishedAt"] = "2026-10-01T18:00:00Z"
    titles = suggest_fixes(services, "target", NOW)["top_titles"]
    assert [title["video_id"] for title in titles] == ["p3", "p2", "p1", "p0"]


def test_every_label_has_a_task():
    shared = {"healthy", "insufficient_data"}
    assert set(LONG_TASKS) == shared | set(PRIORITY) - {"low_stay_rate"}
    assert set(SHORT_TASKS) == shared | set(PRIORITY) - {"low_ctr", "low_impressions"}
