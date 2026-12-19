"""Tunable defaults and known breaks in YouTube's reporting."""

from datetime import date

MEASUREMENT_WINDOW_DAYS = 7
MAX_EDITS_INCLUDING_UNDONE = 3  # per video and measurement period, see edit_limit.py
MIN_IMPRESSIONS_PER_WINDOW = 1000  # below this, before/after verdicts are always inconclusive

# Days on which YouTube changed how a metric is counted. Numbers from before and after one of
# these are not comparable. Add new entries here.
REPORTING_DISCONTINUITIES: list[tuple[date, str]] = [
    (date(2026, 11, 16), "YouTube began counting co-views in views and watch time"),
]


def crossed_discontinuities(start: date, end: date) -> list[str]:
    """Breaks inside the inclusive range start..end. A range starting on the day is clean."""
    return [f"{day}: {reason}" for day, reason in REPORTING_DISCONTINUITIES if start < day <= end]
