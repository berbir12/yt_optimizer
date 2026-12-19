"""The measure_change use case for edits: equal windows before and after, corrected for age.

The day of the edit is left out, because it is partly before and partly after. New uploads are
measured in upload_experiments.py instead.
"""

from datetime import UTC, date, datetime, timedelta
from math import log
from statistics import median, stdev

from . import upload_experiments
from .analytics import DayStats
from .config import MIN_IMPRESSIONS_PER_WINDOW, crossed_discontinuities
from .decay import MIN_PEERS, expected_decay
from .diagnose_video import find_peers, last_complete_day, publish_day
from .effects import Days, Effect, window_effect
from .errors import YtOptimizerError
from .quota import PACIFIC
from .reach import sync_reach
from .reach_comparison import ReachHistory
from .services import Services
from .storage import Experiment, Result

PEERS = 10
MIN_PEER_IMPRESSIONS = 500
REPORTS_LATE_DAYS = 7  # impression reports still missing after this will not come

# What each kind of edit is meant to move. This alone decides the verdict.
PRIMARY_METRIC = {
    "title": "ctr",
    "thumbnail": "ctr",
    "description": "impressions",
    "tags": "impressions",
    "chapters": "average_percentage_viewed",
}
METRIC_NAMES = {
    "ctr": "CTR",
    "impressions": "impressions",
    "engaged_views": "engaged views",
    "average_percentage_viewed": "average percentage viewed",
}


def pacific_day(timestamp: str) -> date:
    return datetime.fromisoformat(timestamp).astimezone(PACIFIC).date()


def ready_day(experiment: Experiment, window_days: int) -> date:
    """The last day whose data the measurement needs."""
    if experiment.change_type == "next_upload":
        return pacific_day(experiment.applied_at) + timedelta(days=experiment.baseline_metrics["window_days"] - 1)
    return pacific_day(experiment.applied_at) + timedelta(days=window_days)


def percent_change(ratio: float) -> str:
    return f"{(ratio - 1) * 100:+.0f}%"


def _days(start: date, count: int) -> list[date]:
    return [start + timedelta(days=n) for n in range(count)]


def _ctr_drift(history: ReachHistory, peers: list[tuple[str, date]], before: list[int], after: list[int]):
    """How CTR changed for other videos at the same ages: (log ratio, variance, number of videos)."""
    drifts = []
    for video_id, published in peers:
        windows = [[history.day(video_id, published + timedelta(days=age)) for age in ages] for ages in (before, after)]
        if any(day is None for window in windows for day in window):
            continue
        counts = [sum(day.impressions for day in window) for window in windows]
        clicks = [sum(day.impressions * (day.ctr or 0) for day in window) for window in windows]
        if min(counts) >= MIN_PEER_IMPRESSIONS and min(clicks) > 0:
            drifts.append(log(clicks[1] / counts[1]) - log(clicks[0] / counts[0]))
    if len(drifts) < MIN_PEERS:
        return 0.0, 0.0, 0
    return median(drifts), stdev(drifts) ** 2, len(drifts)


def _other_changes(services: Services, channel_id: str, experiment: Experiment, days: set[date]) -> list[int]:
    """Experiments that started or ended on this video inside the windows."""
    return [
        other.id
        for other in services.storage.experiments(channel_id)
        if other.id != experiment.id
        and other.video_id == experiment.video_id
        and any(moment and pacific_day(moment) in days for moment in (other.applied_at, other.rolled_back_at))
    ]


def _summary(effect: Effect | None, before: float | None, after: float | None, digits: int) -> dict:
    return {
        "before": None if before is None else round(before, digits),
        "after": None if after is None else round(after, digits),
        "change_beyond_expected": effect and percent_change(effect.ratio),
        "likely_range": effect and f"{percent_change(effect.low)} to {percent_change(effect.high)}",
    }


def measure_edit(
    services: Services, channel: dict, experiment: Experiment, window_days: int, now: datetime | None
) -> dict:
    channel_id, video_id = channel["id"], experiment.video_id
    edited = pacific_day(experiment.applied_at)
    before_days, after_days = _days(edited - timedelta(days=window_days), window_days), _days(
        edited + timedelta(days=1), window_days
    )
    both = before_days + after_days
    last_day = last_complete_day(now)
    if after_days[-1] > last_day:
        raise YtOptimizerError(
            f"Too early. This needs data up to {after_days[-1]}, which YouTube should have by "
            f"{after_days[-1] + timedelta(days=3)}."
        )
    if experiment.rolled_back_at and pacific_day(experiment.rolled_back_at) <= after_days[-1]:
        raise YtOptimizerError("This change was rolled back before the measuring window ended, so it has no result.")
    sync_reach(services.reporting, services.storage, channel_id)
    covered = set(services.storage.reach_reports(channel_id))
    missing = [day for day in both if day not in covered]
    if missing and last_day - after_days[-1] < timedelta(days=REPORTS_LATE_DAYS):
        raise YtOptimizerError(
            f"YouTube's impression reports are still missing for {len(missing)} of the {len(both)} days. Try again "
            "tomorrow."
        )

    video = services.youtube.video(video_id, channel_id)
    published = publish_day(video)
    ages = [[(day - published).days for day in days] for days in (before_days, after_days)]
    stats = services.analytics.daily_stats(video_id, max(before_days[0], published), after_days[-1])
    history = ReachHistory(services.storage.reach_rows(channel_id), covered)
    reach = [[history.day(video_id, day) for day in days if day in covered] for days in (before_days, after_days)]
    impressions = [sum(day.impressions for day in window) for window in reach]

    # Reasons why no verdict would be honest, whatever the numbers say
    problems = []
    if ages[0][0] < 1:
        problems.append(f"the video had not been online for {window_days} full days before the change")
    if breaks := crossed_discontinuities(before_days[0], after_days[-1]):
        problems.append(f"YouTube changed its counting during the measurement ({'; '.join(breaks)})")
    if missing:
        problems.append(f"impression data is missing for {len(missing)} of {len(both)} days")
    if min(impressions) < MIN_IMPRESSIONS_PER_WINDOW:
        problems.append(
            f"there were only {impressions[0]:,} impressions before and {impressions[1]:,} after, and each window "
            f"needs {MIN_IMPRESSIONS_PER_WINDOW:,}"
        )
    if others := _other_changes(services, channel_id, experiment, set(both)):
        problems.append(f"the video was also changed by experiment {', '.join(map(str, others))} in that time")

    effects: dict[str, Effect | None] = dict.fromkeys(METRIC_NAMES)
    basis = None
    if ages[0][0] >= 1:
        peers = []
        uploads = channel["contentDetails"]["relatedPlaylists"]["uploads"]
        for peer in find_peers(services, uploads, video, last_day - timedelta(days=ages[1][-1]), PEERS):
            start = publish_day(peer)
            first, last = start + timedelta(days=ages[0][0]), start + timedelta(days=ages[1][-1])
            peers.append((peer["id"], start, services.analytics.daily_stats(peer["id"], first, last)))

        def volume(own: dict[int, float], peer_counts: list[dict[int, float]]) -> tuple[Effect | None, str]:
            decay = expected_decay(own, *ages, peer_counts)
            windows: list[Days] = [[(own.get(age, 0), decay.shape[age]) for age in group] for group in ages]
            return window_effect(*windows, events=True, drift_variance=decay.variance), decay.basis

        def by_age(daily: dict[date, DayStats], start: date) -> dict[int, float]:
            return {(day - start).days: stat.engaged_views for day, stat in daily.items()}

        def shown_by_age(peer_id: str, start: date) -> dict[int, float] | None:
            shown = {age: history.day(peer_id, start + timedelta(days=age)) for age in ages[0] + ages[1]}
            return None if None in shown.values() else {age: day.impressions for age, day in shown.items()}

        effects["engaged_views"], basis = volume(
            by_age(stats, published), [by_age(daily, start) for _, start, daily in peers]
        )
        watched = [
            [(s.average_view_percentage * s.engaged_views, s.engaged_views) for d in days if (s := stats.get(d))]
            for days in (before_days, after_days)
        ]
        effects["average_percentage_viewed"] = window_effect(*watched, events=False)
        if not missing:
            own_shown = shown_by_age(video_id, published)
            peer_shown = [counts for peer_id, start, _ in peers if (counts := shown_by_age(peer_id, start))]
            effects["impressions"], impressions_basis = volume(own_shown, peer_shown)
            drift, variance, count = _ctr_drift(history, [(peer_id, start) for peer_id, start, _ in peers], *ages)
            clicks = [[(day.impressions * (day.ctr or 0), day.impressions) for day in window] for window in reach]
            effects["ctr"] = window_effect(*clicks, events=True, drift=drift, drift_variance=variance)
            if PRIMARY_METRIC[experiment.change_type] == "impressions":
                basis = impressions_basis
            elif PRIMARY_METRIC[experiment.change_type] == "ctr":
                basis = (
                    f"how CTR changed for {count} of your other videos at the same age"
                    if count
                    else "no change in CTR, because too few other videos have data at the same age"
                )

    def total(days: list[date], metric: str) -> float | None:
        window = [s for day in days if (s := stats.get(day))]
        views = sum(s.engaged_views for s in window)
        if metric == "engaged_views":
            return views
        return sum(s.average_view_percentage * s.engaged_views for s in window) / views if views else None

    values = {
        metric: [total(days, metric) for days in (before_days, after_days)]
        for metric in ("engaged_views", "average_percentage_viewed")
    }
    values["impressions"] = impressions
    values["ctr"] = [
        sum(day.impressions * (day.ctr or 0) for day in window) / count * 100 if count else None
        for window, count in zip(reach, impressions, strict=True)
    ]

    metric = PRIMARY_METRIC[experiment.change_type]
    effect = effects[metric]
    if problems:
        verdict = "inconclusive"
        explanation = f"No verdict, because {' and '.join(problems)}."
        effect = None  # must not feed the playbook's averages
    elif effect is None:
        verdict, explanation = "inconclusive", f"No verdict, because there was too little data on {METRIC_NAMES[metric]}."
    else:
        verdict = effect.verdict
        name = METRIC_NAMES[metric]
        spread = f"likely between {percent_change(effect.low)} and {percent_change(effect.high)}"
        explanation = f"The {name} changed {percent_change(effect.ratio)} compared with what was expected ({spread}). " + {
            "improved": "That is more than normal day-to-day variation explains.",
            "worse": "That is more than normal day-to-day variation explains. Consider rolling it back.",
            "inconclusive": "That could be normal variation, so it does not show that the change did anything.",
        }[verdict]
    table = {
        name: _summary(effects[name], *values[name], 2 if name == "ctr" else 1 if "percentage" in name else 0)
        for name in METRIC_NAMES
    }
    result = Result(
        experiment_id=experiment.id,
        measured_at=datetime.now(UTC).isoformat(),
        window_hours=window_days * 24,
        metrics_before={name: row["before"] for name, row in table.items()},
        metrics_after={name: row["after"] for name, row in table.items()},
        verdict=verdict,
        explanation=explanation,
        metric=metric,
        effect_ratio=effect and effect.ratio,
        effect_low=effect and effect.low,
        effect_high=effect and effect.high,
    )
    services.storage.save_result(result)
    return {
        "experiment_id": experiment.id,
        "change_type": experiment.change_type,
        "hypothesis": experiment.hypothesis,
        "verdict": verdict,
        "explanation": explanation,
        "decided_by": METRIC_NAMES[metric],
        "expected_based_on": basis,
        "windows": {
            "before": f"{before_days[0]} to {before_days[-1]}",
            "after": f"{after_days[0]} to {after_days[-1]}",
            "left_out": f"{edited}, the day of the change",
        },
        "metrics": {("ctr_percent" if name == "ctr" else name): row for name, row in table.items()},
        "quota": services.youtube.quota.summary(),
    }


def measure_change(services: Services, experiment_id: int, window_days: int, now: datetime | None = None) -> dict:
    channel = services.youtube.my_channel()
    experiment = services.storage.experiment(channel["id"], experiment_id)
    if not experiment:
        raise YtOptimizerError(f"There is no experiment {experiment_id} on this channel.")
    if not experiment.applied_at:
        what = "linked to an upload. Use link_upload" if experiment.change_type == "next_upload" else "applied"
        raise YtOptimizerError(f"Experiment {experiment_id} has not been {what}.")
    if experiment.change_type == "next_upload":
        return upload_experiments.measure_upload(services, channel, experiment, now)
    return measure_edit(services, channel, experiment, window_days, now)
