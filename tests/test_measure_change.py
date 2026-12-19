"""Measuring edits against a fake channel whose videos all fade as 1/age."""

from datetime import UTC, date, datetime, timedelta

import pytest
from test_diagnose_video import upload
from test_reach import JOB

from yt_optimizer.errors import YtOptimizerError
from yt_optimizer.measure_change import measure_change
from yt_optimizer.storage import ReachRow

PUBLISHED = date(2026, 11, 20)
EDITED = date(2026, 12, 2)
NOW = datetime(2026, 12, 14, 20, tzinfo=UTC)  # last complete day: Dec 11
DAYS = [PUBLISHED + timedelta(days=n) for n in range(22)]


def fill(storage, fake, *, ctr_after=0.05, size=30_000, lift=1.0, peers=0, skip=()):
    """The target and its peers fade alike. Only the target may change after the edit."""
    names = {"target": PUBLISHED, **{f"p{n}": PUBLISHED - timedelta(days=n) for n in range(1, peers + 1)}}
    rows = {}
    for name, published in names.items():
        if name != "target":
            upload(fake, name, published)
        fake.daily[name] = {}
        for day in DAYS:
            age = max((day - published).days, 1)
            changed = name == "target" and day >= EDITED
            count = round(size / age * (lift if changed else 1))
            rows.setdefault(day, []).append(ReachRow(name, day, count, ctr_after if changed else 0.05))
            fake.daily[name][day] = [count // 20, 50.0]
    for day, day_rows in rows.items():
        if day not in skip:
            storage.replace_reach_day("UC1", day, f"r{day}", day_rows)


@pytest.fixture
def experiment(services, storage, fake_youtube):
    fake_youtube.jobs = [JOB]
    upload(fake_youtube, "target", PUBLISHED)

    def create(change_type="title", applied=EDITED, video="target"):
        storage.save_channel("UC1", "Test Channel")
        snapshot = storage.add_snapshot(
            channel_id="UC1", video_id=video, title="Old", description="", tags=[], thumbnail_url="", thumbnail_local_path=""
        )  # fmt: skip
        number = storage.add_experiment(
            channel_id="UC1", video_id=video, change_type=change_type, hypothesis="h", new_value="New", old_snapshot_id=snapshot
        )  # fmt: skip
        storage.mark_applied(number)
        with storage._connect() as db:
            db.execute("UPDATE experiments SET applied_at = ? WHERE id = ?", (f"{applied}T20:00:00+00:00", number))
        return number

    return create


@pytest.mark.parametrize("peers", [0, 4])
@pytest.mark.parametrize(
    ("ctr_after", "verdict"), [(0.08, "improved"), (0.05, "inconclusive"), (0.03, "worse")]
)
def test_title_is_judged_by_ctr(services, storage, fake_youtube, experiment, ctr_after, verdict, peers):
    fill(storage, fake_youtube, ctr_after=ctr_after, peers=peers)
    number = experiment()
    result = measure_change(services, number, 7, NOW)
    assert result["verdict"] == verdict
    assert result["windows"]["before"] == "2026-11-25 to 2026-12-01"
    assert result["windows"]["after"] == "2026-12-03 to 2026-12-09"
    # Impressions fell by about half, but only as fast as expected.
    impressions = result["metrics"]["impressions"]
    assert impressions["after"] < 0.6 * impressions["before"]
    assert abs(int(impressions["change_beyond_expected"].rstrip("%"))) <= 5
    assert storage.experiments("UC1")[0].status == "measured"
    assert storage.results("UC1")[number].verdict == verdict


def test_tags_are_judged_by_impressions(services, storage, fake_youtube, experiment):
    fill(storage, fake_youtube, lift=1.6, peers=4)
    result = measure_change(services, experiment("tags"), 7, NOW)
    assert (result["verdict"], result["decided_by"]) == ("improved", "impressions")
    assert "4 of your other videos" in result["expected_based_on"]


def check_no_verdict(services, storage, number, reason):
    result = measure_change(services, number, 7, NOW)
    assert result["verdict"] == "inconclusive"
    assert reason in result["explanation"]
    assert storage.results("UC1")[number].effect_ratio is None  # stays out of the averages


def test_too_few_impressions_beat_any_delta(services, storage, fake_youtube, experiment):
    fill(storage, fake_youtube, ctr_after=0.5, size=1000)
    check_no_verdict(services, storage, experiment(), "each window needs 1,000")


def test_crossing_a_counting_change(services, storage, fake_youtube, experiment, monkeypatch):
    fill(storage, fake_youtube, ctr_after=0.08)
    monkeypatch.setattr("yt_optimizer.config.REPORTING_DISCONTINUITIES", [(EDITED, "test change")])
    check_no_verdict(services, storage, experiment(), "test change")


def test_overlapping_experiment(services, storage, fake_youtube, experiment):
    fill(storage, fake_youtube, ctr_after=0.08)
    number = experiment()
    experiment("tags", applied=EDITED + timedelta(days=2))
    check_no_verdict(services, storage, number, "also changed by experiment 2")


def test_edit_right_after_upload(services, storage, fake_youtube, experiment):
    fill(storage, fake_youtube, ctr_after=0.08)
    check_no_verdict(services, storage, experiment(applied=PUBLISHED + timedelta(days=4)), "had not been online")


def test_reports_that_never_came(services, storage, fake_youtube, experiment):
    fill(storage, fake_youtube, ctr_after=0.08, skip=[EDITED + timedelta(days=3)])
    number = experiment()
    with pytest.raises(YtOptimizerError, match="Try again tomorrow"):
        measure_change(services, number, 7, NOW)
    assert storage.results("UC1") == {}
    late = measure_change(services, number, 7, NOW + timedelta(days=10))
    assert "missing for 1 of 14 days" in late["explanation"]


def test_refuses_before_the_data_exists(services, storage, fake_youtube, experiment):
    number = experiment()
    with pytest.raises(YtOptimizerError, match="Too early.*2026-12-12"):
        measure_change(services, number, 7, NOW - timedelta(days=3))
    storage.mark_rolled_back(number)
    with storage._connect() as db:
        db.execute("UPDATE experiments SET rolled_back_at = '2026-12-05T20:00:00+00:00'")
    with pytest.raises(YtOptimizerError, match="rolled back before"):
        measure_change(services, number, 7, NOW)
    with pytest.raises(YtOptimizerError, match="no experiment 9"):
        measure_change(services, 9, 7, NOW)
