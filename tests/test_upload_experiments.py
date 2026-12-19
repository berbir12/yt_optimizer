from datetime import UTC, date, datetime, timedelta

import pytest
from test_diagnose_video import upload

from yt_optimizer.changes import rollback_change
from yt_optimizer.errors import YtOptimizerError
from yt_optimizer.measure_change import measure_change
from yt_optimizer.playbook import pending_measurements
from yt_optimizer.upload_experiments import link_upload, plan_next_upload

NOW = datetime(2026, 12, 30, 20, tzinfo=UTC)


@pytest.fixture
def shorts(fake_youtube):
    """Eight ordinary Shorts with stay rates from 46% to 53%."""
    for n in range(8):
        add_short(fake_youtube, f"s{n}", date(2026, 12, 1) + timedelta(days=n), stay=0.46 + n / 100)
    return fake_youtube


def add_short(fake, name, published, stay=0.5, views=1000):
    upload(fake, name, published, duration="PT30S", watch=(views, round(views * stay), 20, 70.0))
    fake.content_types[name] = "shorts"


def plan(services, storage, metric="stay_rate", pattern="Punchline  First"):
    number = plan_next_upload(services, "Open with the punchline", "Fewer people swipe.", metric, pattern)["experiment_id"]
    with storage._connect() as db:  # planned in the story's past, not at test time
        db.execute("UPDATE experiments SET planned_at = '2026-12-15T00:00:00+00:00' WHERE id = ?", (number,))
    return number


@pytest.mark.parametrize(("stay", "verdict"), [(0.75, "improved"), (0.5, "inconclusive"), (0.25, "worse")])
def test_whole_story(services, storage, shorts, stay, verdict):
    number = plan(services, storage)
    assert pending_measurements(services, NOW)["planned_uploads"][0]["experiment_id"] == number
    add_short(shorts, "new", date(2026, 12, 20), stay=stay)
    link_upload(services, number, "new")
    assert pending_measurements(services, NOW - timedelta(days=5))["waiting"][0]["experiment_id"] == number
    assert pending_measurements(services, NOW)["ready"][0]["experiment_id"] == number
    result = measure_change(services, number, 7, NOW)
    assert result["verdict"] == verdict
    assert result["channel_median"] == 49.5
    assert len(result["compared_with"]) == 8
    assert pending_measurements(services, NOW)["ready"] == []


def test_cannot_link_a_video_whose_numbers_are_known(services, storage, shorts):
    with pytest.raises(YtOptimizerError, match="before the experiment was planned"):
        link_upload(services, plan(services, storage), "s7")


def test_link_checks(services, storage, shorts):
    first, second = plan(services, storage), plan(services, storage)
    add_short(shorts, "new", date(2026, 12, 20))
    upload(shorts, "long", date(2026, 12, 20))
    link_upload(services, first, "new")
    link_upload(services, first, "new")  # repeating it is harmless
    for number, video, message in [(second, "new", "already belongs"), (second, "long", "only means something"), (99, "new", "not a planned")]:
        with pytest.raises(YtOptimizerError, match=message):
            link_upload(services, number, video)


def test_earlier_tests_of_the_same_idea_are_not_the_yardstick(services, storage, shorts):
    for n in range(3):
        add_short(shorts, f"t{n}", date(2026, 12, 17) + timedelta(days=n), stay=0.8)
        link_upload(services, plan(services, storage), f"t{n}")
    result = measure_change(services, 3, 7, NOW)
    assert result["channel_median"] == 49.5
    assert result["verdict"] == "improved"


def test_too_little_data(services, storage, shorts):
    number = plan(services, storage)
    add_short(shorts, "new", date(2026, 12, 20), stay=0.9, views=40)
    link_upload(services, number, "new")
    with pytest.raises(YtOptimizerError, match="Too early"):
        measure_change(services, number, 7, NOW - timedelta(days=5))
    result = measure_change(services, number, 7, NOW)
    assert result["verdict"] == "inconclusive"
    assert "36 engaged views" in result["explanation"]


def test_unlinked_or_not_an_edit(services, storage, shorts):
    number = plan(services, storage)
    with pytest.raises(YtOptimizerError, match="link_upload"):
        measure_change(services, number, 7, NOW)
    with pytest.raises(YtOptimizerError, match="nothing to roll back"):
        rollback_change(services, number, dry_run=True)
