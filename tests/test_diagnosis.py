"""Diagnosis logic on synthetic numbers."""

from datetime import date, timedelta

import pytest

from yt_optimizer.analytics import WatchStats
from yt_optimizer.config import crossed_discontinuities
from yt_optimizer.diagnosis import VideoData, diagnose
from yt_optimizer.reach_comparison import Reach, ReachComparison, ReachHistory
from yt_optimizer.retention import biggest_mid_drop, retention_at_hook, timestamp
from yt_optimizer.storage import ReachRow

DURATION = 600


def curve(hook_loss=0.3, drop_at=None, drop=0.0):
    """Loses hook_loss in the first 5%, then 0.2 points per step, plus one optional cliff."""
    points = []
    for step in range(1, 101):
        position = step / 100
        watching = 1 - hook_loss * min(position / 0.05, 1) - 0.002 * max(step - 5, 0)
        if drop_at and position > drop_at:
            watching -= drop
        points.append((position, watching))
    return points


def video(views=1000, percentage=50.0, engaged=None, **shape):
    engaged = views if engaged is None else engaged
    return VideoData(DURATION, WatchStats(views, engaged, 300, percentage, "videoOnDemand"), curve(**shape))


def reach(impressions=10_000, ctr=0.05, basis="same_age"):
    return ReachComparison(basis, "test", Reach(impressions, ctr), [Reach(10_000, 0.05)] * 5)


PEERS = [video()] * 5


@pytest.mark.parametrize(
    ("subject", "subject_reach", "label"),
    [
        (video(), reach(), "healthy"),
        (video(), reach(ctr=0.02), "low_ctr"),
        (video(hook_loss=0.6), reach(), "early_dropoff"),
        (video(drop_at=0.5, drop=0.2), reach(), "mid_dropoff"),
        (video(percentage=30), reach(), "low_retention"),
        (video(), reach(impressions=2000), "low_impressions"),
        # Low clicks explain low impressions, so the cause comes first.
        (video(), reach(impressions=2000, ctr=0.01), "low_ctr"),
    ],
)
def test_labels(subject, subject_reach, label):
    result = diagnose(subject, PEERS, subject_reach, is_short=False)
    assert result["label"] == label
    assert result["confidence"]["level"] in {"medium", "high"}


def test_mid_dropoff_names_the_timestamp():
    result = diagnose(video(drop_at=0.5, drop=0.2), PEERS, reach(), is_short=False)
    drop = result["retention"]["biggest_drop_after_hook"]
    start, end = (int(t.split(":")[0]) * 60 + int(t.split(":")[1]) for t in (drop["from"], drop["to"]))
    assert start <= 300 <= end
    assert drop["from"] in result["summary"]


def test_noise_is_not_a_low_ctr():
    # 3% against 5% looks bad, but 150 impressions cannot tell them apart.
    result = diagnose(video(), PEERS, reach(impressions=150, ctr=0.03), is_short=False)
    assert "low_ctr" not in [finding["label"] for finding in result["findings"]]


def test_small_numbers_mean_low_confidence():
    result = diagnose(video(views=60), PEERS, reach(impressions=900), is_short=False)
    assert result["confidence"]["level"] == "low"
    assert "900 impressions" in result["confidence"]["reason"]


def test_never_healthy_without_impression_data():
    missing = ReachComparison("none", "no data")
    result = diagnose(video(), PEERS, missing, is_short=False)
    assert result["label"] == "insufficient_data"
    assert result["not_checked"] == ["CTR", "impressions"]
    assert diagnose(video(views=100), PEERS, missing, is_short=False)["label"] == "low_views"


def test_too_few_peers_gives_no_verdict():
    result = diagnose(video(hook_loss=0.6), PEERS[:2], ReachComparison("none", "no data"), is_short=False)
    assert result["label"] == "insufficient_data"


def test_video_without_any_analytics():
    result = diagnose(VideoData(DURATION, None, []), PEERS, reach(impressions=3, ctr=0.0), is_short=False)
    assert result["label"] == "low_impressions"
    assert result["confidence"]["level"] == "low"


def test_co_views_do_not_hide_low_views():
    # Raw views are equal, but half of this video's are co-views its older peers never counted.
    result = diagnose(video(views=1000, engaged=400), PEERS, ReachComparison("none", "no data"), is_short=False)
    assert result["label"] == "low_views"


def test_hook_scales_down_for_short_videos():
    points = [(step / 100, 1 - step / 200) for step in range(1, 101)]
    assert retention_at_hook(points, 600) == pytest.approx(0.975)  # 30 s is 5%
    assert retention_at_hook(points, 40) == pytest.approx(0.875)  # 25% of 40 s


def test_end_screen_drop_is_ignored():
    assert biggest_mid_drop(curve(drop_at=0.95, drop=0.4), DURATION).size < 0.05
    assert biggest_mid_drop([], DURATION) is None


def test_timestamp():
    assert [timestamp(s) for s in (5, 65, 3725)] == ["0:05", "1:05", "1:02:05"]


def test_discontinuity_boundaries():
    change = date(2026, 11, 16)
    day = timedelta(days=1)
    assert crossed_discontinuities(change - day, change)
    assert not crossed_discontinuities(change, change + 7 * day)
    assert not crossed_discontinuities(change - 7 * day, change - day)


START = date(2026, 11, 20)


def days(count, start=START):
    return {start + timedelta(days=n) for n in range(count)}


def rows(video_id, count, impressions=100, ctr=0.05, start=START):
    return [ReachRow(video_id, day, impressions, ctr) for day in sorted(days(count, start))]


def test_impressions_are_compared_at_the_same_age():
    # x is 5 days in. Its peers had the same daily reach, then kept collecting for 10 more days.
    peers = [(name, START) for name in "abc"]
    history = ReachHistory(
        rows("x", 5, start=START + timedelta(days=10)) + sum((rows(p, 15) for p, _ in peers), []), days(15)
    )
    result = history.compare(("x", START + timedelta(days=10)), peers, 5)
    assert result.basis == "same_age"
    assert result.video.impressions == 500
    assert result.peer_impressions == [500] * 3


def test_old_videos_fall_back_to_recent_ctr_only():
    old = START - timedelta(days=300)
    peers = [(name, old) for name in "abc"]
    history = ReachHistory(rows("x", 15, ctr=0.02) + sum((rows(p, 15) for p, _ in peers), []), days(15))
    result = history.compare(("x", old), peers, 28)
    assert result.basis == "recent_days"
    assert result.video.ctr == pytest.approx(0.02)
    assert result.peer_ctrs == pytest.approx([0.05] * 3)
    assert result.peer_impressions == []


def test_no_reach_history():
    assert ReachHistory([], set()).compare(("x", START), [], 28).basis == "none"


def test_ctr_is_weighted_by_impressions():
    history = ReachHistory([ReachRow("x", START, 900, 0.02), ReachRow("x", START + timedelta(days=1), 100, 0.12)], days(2))
    assert history.total("x", sorted(days(2))).ctr == pytest.approx(0.03)


NO_REACH = ReachComparison("none", "not used for Shorts")


def short(views=1000, stay=0.5, percentage=70.0, **shape):
    return VideoData(30, WatchStats(views, round(views * stay), 20, percentage, "shorts"), curve(**shape))


SHORTS = [short()] * 6


@pytest.mark.parametrize(
    ("subject", "label"),
    [
        (short(), "healthy"),
        (short(stay=0.3), "low_stay_rate"),
        (short(hook_loss=0.6), "early_dropoff"),
        (short(drop_at=0.5, drop=0.2), "mid_dropoff"),
        (short(percentage=40), "low_retention"),
        (short(views=400), "low_views"),
        # 60 views but 30 engaged: a drop in so few people means nothing.
        (short(views=60, drop_at=0.5, drop=0.3), "low_views"),
    ],
)
def test_shorts_labels_need_no_impressions(subject, label):
    assert diagnose(subject, SHORTS, NO_REACH, is_short=True)["label"] == label


def test_a_drop_every_short_has_is_not_a_problem():
    dropping = short(drop_at=0.5, drop=0.2)
    assert diagnose(dropping, [dropping] * 6, NO_REACH, is_short=True)["label"] == "healthy"


def test_stay_rate_noise_is_not_a_problem():
    # 39% against 50%, on 60 views.
    result = diagnose(short(views=60, stay=0.39), SHORTS, NO_REACH, is_short=True)
    assert "low_stay_rate" not in [finding["label"] for finding in result["findings"]]
