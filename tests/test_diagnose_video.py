"""The whole diagnose_video path against a fake API."""

from datetime import UTC, date, datetime, timedelta

import pytest
from test_diagnosis import curve
from test_reach import JOB

from yt_optimizer.diagnose_video import diagnose_video
from yt_optimizer.errors import YtOptimizerError

NOW = datetime(2026, 12, 18, 20, tzinfo=UTC)


def upload(fake, video_id, published, duration="PT10M", watch=(1000, 1000, 300, 50.0), channel="UC1", **shape):
    fake.videos.append(
        {
            "id": video_id,
            "snippet": {"title": f"Title {video_id}", "publishedAt": f"{published}T18:00:00Z", "channelId": channel},
            "statistics": {},
            "contentDetails": {"duration": duration},
            "status": {"privacyStatus": "public"},
        }
    )
    if watch:
        fake.watch[video_id] = list(watch)
        fake.curves[video_id] = [list(point) for point in curve(**shape)]


@pytest.fixture
def channel(fake_youtube):
    fake_youtube.jobs = [JOB]
    upload(fake_youtube, "target", date(2026, 12, 6), hook_loss=0.6)
    upload(fake_youtube, "short", date(2026, 11, 28), duration="PT40S")
    for n in range(4):
        upload(fake_youtube, f"p{n}", date(2026, 11, 20) + timedelta(days=n))
    for n in range(26):
        day = date(2026, 11, 20) + timedelta(days=n)
        fake_youtube.add_reach_report(day, [(v["id"], 1000, 0.05) for v in fake_youtube.videos])
    return fake_youtube


def test_full_diagnosis(services, channel):
    result = diagnose_video(services, "target", 10, NOW)
    assert result["label"] == "early_dropoff"
    assert result["compared_over"].startswith("first 10 days")  # Dec 6 to Dec 15, the last complete day
    assert [peer["video_id"] for peer in result["compared_with"]] == ["p3", "p2", "p1", "p0"]
    assert result["comparison"]["impressions"] == {
        "video": 10_000, "channel_median": 10_000, "ratio": 1.0, "videos_compared": 4,
    }  # fmt: skip
    assert result["comparison"]["ctr_percent"]["video"] == 5
    assert result["caveats"] == []
    assert result["quota"]["estimated_units_used_today"] == 4


def test_every_video_is_queried_over_its_own_first_days(services, channel):
    diagnose_video(services, "target", 3, NOW)
    ranges = {q["filters"]: (q["startDate"], q["endDate"]) for q in channel.queries}
    assert ranges["video==target"] == ("2026-12-06", "2026-12-15")
    assert ranges["video==p3"] == ("2026-11-23", "2026-12-02")
    assert set(ranges) == {"video==target", "video==p3", "video==p2", "video==p1"}


def test_warns_when_peers_straddle_the_view_count_change(services, channel):
    upload(channel, "older", date(2026, 11, 10))
    result = diagnose_video(services, "target", 10, NOW)
    assert any("2026-11-16" in caveat for caveat in result["caveats"])


def test_still_diagnoses_retention_without_a_report_job(services, channel):
    channel.jobs = []
    result = diagnose_video(services, "target", 10, NOW)
    assert result["label"] == "early_dropoff"
    assert any("yt-optimizer auth" in caveat for caveat in result["caveats"])


def test_rejects_videos_it_cannot_diagnose(services, channel):
    upload(channel, "theirs", date(2026, 11, 1), channel="UC2")
    upload(channel, "fresh", date(2026, 12, 17))
    for video_id, message in [("missing", "not found"), ("theirs", "not found"), ("fresh", "too new")]:
        with pytest.raises(YtOptimizerError, match=message):
            diagnose_video(services, video_id, 10, NOW)


def test_shorts_are_compared_with_shorts_over_five_days(services, channel):
    for name in ["s1", "s2", "s3", "clip"]:
        upload(channel, name, date(2026, 12, 1), duration="PT40S")
    for name in ["short", "s1", "s2", "s3"]:
        channel.content_types[name] = "shorts"  # "clip" is a landscape video of the same length
    result = diagnose_video(services, "short", 10, NOW)
    assert result["label"] == "healthy"
    assert result["video"]["format"] == "short"
    assert result["compared_over"].startswith("first 5 days")
    assert {peer["video_id"] for peer in result["compared_with"]} == {"s1", "s2", "s3"}
    assert "ctr_percent" not in result["comparison"]
