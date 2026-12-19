"""One edit per video per measurement period, with room to fix a typo."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime

import pytest
from test_changes import apply, video  # noqa: F401

from yt_optimizer.changes import rollback_change
from yt_optimizer.edit_limit import blocked_until
from yt_optimizer.errors import YtOptimizerError
from yt_optimizer.storage import Experiment

NOON = "T20:00:00+00:00"  # noon Pacific


def edit(applied, undone=None, video_id="v1", change_type="title"):
    return Experiment(
        id=1,
        video_id=video_id,
        change_type=change_type,
        hypothesis="",
        old_snapshot_id=1,
        new_value="",
        applied_at=applied and applied + NOON,
        baseline_metrics={},
        status="applied",
        rolled_back_at=undone and undone + NOON,
        pattern=None,
        metric=None,
        planned_at=None,
    )


def blocked(edits, day="2026-12-10"):
    return blocked_until(edits, "v1", datetime.fromisoformat(day + NOON))


def test_next_edit_is_possible_once_the_week_after_the_last_one_is_over():
    edits = [edit("2026-12-03")]
    assert blocked(edits, "2026-12-03") == date(2026, 12, 11)
    assert blocked(edits, "2026-12-10") == date(2026, 12, 11)
    assert blocked(edits, "2026-12-11") is None


def test_days_are_counted_in_pacific_time():
    edits = [edit("2026-12-03")]
    assert blocked_until(edits, "v1", datetime(2026, 12, 11, 7, 59, tzinfo=UTC)) == date(2026, 12, 11)
    assert blocked_until(edits, "v1", datetime(2026, 12, 11, 8, 0, tzinfo=UTC)) is None


def test_only_edits_made_to_this_video_count():
    assert blocked([edit("2026-12-09", video_id="other")]) is None
    assert blocked([edit("2026-12-09", change_type="next_upload")]) is None
    assert blocked([edit(None)]) is None  # the write failed


def test_undoing_frees_the_video_only_on_the_same_day_and_not_endlessly():
    typo = edit("2026-12-09", undone="2026-12-09")
    assert blocked([typo, typo]) is None
    assert blocked([typo, typo, typo]) == date(2026, 12, 17)
    assert blocked([edit("2026-12-08", undone="2026-12-09")]) == date(2026, 12, 16)


def test_a_second_edit_is_refused_but_can_be_previewed_and_undone(services, storage, video):  # noqa: F811
    first = apply(services, "title", "New title")
    preview = apply(services, "tags", "three", dry_run=True)
    assert "edited too recently" in preview["next_step"]
    assert "dry_run=false" not in preview["next_step"]
    with pytest.raises(YtOptimizerError, match="edited too recently"):
        apply(services, "tags", "three")
    assert video["snippet"]["tags"] == ["one", "two words"]
    assert len(storage.experiments("UC1")) == 1
    assert rollback_change(services, first["experiment_id"], dry_run=False)["rolled_back"] is True


def test_parallel_calls_cannot_slip_past_the_limit(services, storage, video):  # noqa: F811
    def attempt(title):
        try:
            return apply(services, "title", title)["applied"]
        except YtOptimizerError:
            return False

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(attempt, ["A", "B", "C", "D"])) == 1
    assert len(storage.experiments("UC1")) == 1
