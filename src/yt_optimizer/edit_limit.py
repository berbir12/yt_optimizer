"""How often one video may be edited.

The limit keeps experiments from overlapping, and stops a model from editing a live video over and
over. It has no override that a model could pass. Rolling back is never limited.
"""

from datetime import UTC, date, datetime, timedelta

from .config import MAX_EDITS_INCLUDING_UNDONE, MEASUREMENT_WINDOW_DAYS
from .quota import pacific_day
from .storage import Experiment

WAIT = timedelta(days=MEASUREMENT_WINDOW_DAYS + 1)  # the day of the edit itself is not measured


def _undone_same_day(edit: Experiment) -> bool:
    return bool(edit.rolled_back_at) and pacific_day(edit.rolled_back_at) == pacific_day(edit.applied_at)


def blocked_until(experiments: list[Experiment], video_id: str, now: datetime | None = None) -> date | None:
    """The first day (Pacific time) on which this video may be edited again, or None if it may be now."""
    today = pacific_day((now or datetime.now(UTC)).isoformat())
    recent = [
        edit
        for edit in experiments
        if edit.video_id == video_id
        and edit.change_type != "next_upload"
        and edit.applied_at
        and pacific_day(edit.applied_at) + WAIT > today
    ]
    # An edit undone on the same day leaves clean data, so a typo can be corrected right away.
    days = [pacific_day(edit.applied_at) for edit in recent if not _undone_same_day(edit)]
    if len(recent) >= MAX_EDITS_INCLUDING_UNDONE:
        newest_first = sorted((pacific_day(edit.applied_at) for edit in recent), reverse=True)
        days.append(newest_first[MAX_EDITS_INCLUDING_UNDONE - 1])
    return max(days) + WAIT if days else None


def limit_message(day: date) -> str:
    return (
        f"This video was edited too recently. It can be edited again from {day} (Pacific time), so that each "
        "change can be measured on its own. rollback_change still works."
    )
