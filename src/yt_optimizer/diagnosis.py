"""Turns a video's numbers and its peers' numbers into findings. No API calls here."""

from dataclasses import dataclass
from math import sqrt
from statistics import median

from .analytics import RetentionCurve, WatchStats
from .reach_comparison import MIN_IMPRESSIONS_FOR_CTR, MIN_PEERS, ReachComparison
from .retention import biggest_mid_drop, hook_seconds, retention_at_hook, timestamp

MIN_VIEWS_FOR_RETENTION = 50
# How far below the channel median counts as a problem.
CTR_RATIO = 0.8
HOOK_RATIO = 0.85
WATCHED_RATIO = 0.8
REACH_RATIO = 0.5
# A mid-video drop must be large on its own and larger than this channel's usual one.
MIN_MID_DROP = 0.08
MID_DROP_RATIO = 1.5

# Causes come before symptoms: weak clicks or retention also reduce impressions.
PRIORITY = ["low_ctr", "early_dropoff", "mid_dropoff", "low_retention", "low_impressions", "low_views"]
USES_IMPRESSIONS = {"low_ctr", "low_impressions", "healthy"}


@dataclass(frozen=True)
class VideoData:
    duration: int
    watch: WatchStats | None
    curve: RetentionCurve


def _median(values: list[float]) -> float | None:
    return median(values) if len(values) >= MIN_PEERS else None


def _clearly_below(value: float, typical: float, samples: int, ratio: float) -> bool:
    """Below ratio * typical, by more than sampling noise could explain (95%)."""
    share = min(max(value, 0.0), 1.0)
    noise = 1.96 * sqrt(share * (1 - share) / samples)
    return value < ratio * typical and value + noise < typical


def _row(value: float | None, peer_values: list[float], digits: int = 1) -> dict:
    typical = _median(peer_values)
    return {
        "video": None if value is None else round(value, digits),
        "channel_median": None if typical is None else round(typical, digits),
        "ratio": round(value / typical, 2) if value is not None and typical else None,
        "videos_compared": len(peer_values),
    }


def _percent(values: list[float]) -> list[float]:
    return [value * 100 for value in values]


def _confidence(label: str, impressions: int | None, views: int, peers: int) -> dict:
    if label in {"insufficient_data", "low_views"}:
        return {"level": "low", "reason": "Too little data was available to be sure of the cause."}
    levels = ["low", "medium", "high"]
    scores = [(views >= 100) + (views >= 500), 1 + (peers >= 5)]
    counts = f"{views} views, {peers} videos to compare with"
    if label in USES_IMPRESSIONS:
        scores.append(((impressions or 0) >= 1000) + ((impressions or 0) >= 5000))
        counts = f"{impressions or 0} impressions, {counts}"
    level = levels[min(scores)]
    advice = {"low": "Small numbers: treat this as a hint.", "medium": "Reasonable, but not certain.", "high": ""}
    return {"level": level, "reason": f"Based on {counts}. {advice[level]}".strip()}


def diagnose(video: VideoData, peers: list[VideoData], reach: ReachComparison) -> dict:
    findings: list[dict] = []

    def find(label: str, explanation: str) -> None:
        findings.append({"label": label, "explanation": explanation})

    views = video.watch.views if video.watch else 0
    peer_watch = [peer.watch for peer in peers if peer.watch]
    everyone = peer_watch + ([video.watch] if video.watch else [])
    # Engaged views kept one definition through YouTube's 2025 and 2026 view-count changes.
    use_engaged = all(stats.engaged_views for stats in everyone)
    count = (lambda stats: stats.engaged_views) if use_engaged else (lambda stats: stats.views)
    own_count = count(video.watch) if video.watch else 0
    peer_counts = [count(stats) for stats in peer_watch]

    # Clicks and impressions
    impressions = reach.video.impressions if reach.video else None
    ctr = reach.video.ctr if reach.video else None
    typical_ctr, typical_impressions = _median(reach.peer_ctrs), _median(reach.peer_impressions)
    ctr_checked = ctr is not None and typical_ctr is not None and impressions >= MIN_IMPRESSIONS_FOR_CTR
    if ctr_checked and _clearly_below(ctr, typical_ctr, impressions, CTR_RATIO):
        find(
            "low_ctr",
            f"People see it but don't click: {ctr:.1%} CTR against a channel median of {typical_ctr:.1%}. "
            "That points at the title and thumbnail.",
        )
    if typical_impressions and impressions < REACH_RATIO * typical_impressions:
        find(
            "low_impressions",
            f"YouTube isn't showing it: {impressions:,} impressions against a channel median of "
            f"{typical_impressions:,.0f} at the same age. Look at topic, search terms and description.",
        )
    typical_count = _median(peer_counts)
    if not typical_impressions and typical_count and own_count < REACH_RATIO * typical_count:
        find(
            "low_views",
            f"It got {own_count:,} views against a channel median of {typical_count:,.0f} at the same age. "
            "Without comparable impression counts, it is unclear whether it was shown less or clicked less.",
        )

    # Retention
    hook = retention_at_hook(video.curve, video.duration)
    peer_hooks = [h for peer in peers if (h := retention_at_hook(peer.curve, peer.duration)) is not None]
    drop = biggest_mid_drop(video.curve, video.duration)
    peer_drops = [d.size for peer in peers if (d := biggest_mid_drop(peer.curve, peer.duration))]
    typical_hook, typical_drop = _median(peer_hooks), _median(peer_drops)
    retention_checked = views >= MIN_VIEWS_FOR_RETENTION and hook is not None and typical_hook is not None
    if retention_checked:
        if _clearly_below(hook, typical_hook, views, HOOK_RATIO):
            find(
                "early_dropoff",
                f"People click but leave early: {hook:.0%} are still watching at "
                f"{timestamp(hook_seconds(video.duration))}, against a channel median of {typical_hook:.0%}. "
                "The opening may not match what the title and thumbnail promise.",
            )
        if drop and drop.size >= max(MIN_MID_DROP, MID_DROP_RATIO * (typical_drop or 0)):
            find(
                "mid_dropoff",
                f"The biggest drop after the opening is between {timestamp(drop.start_seconds)} and "
                f"{timestamp(drop.end_seconds)}, where {drop.size * 100:.0f}% of the starting audience leaves.",
            )
        typical_watched = _median([stats.average_view_percentage for stats in peer_watch])
        watched = video.watch.average_view_percentage
        has_drop = any(finding["label"] in {"early_dropoff", "mid_dropoff"} for finding in findings)
        if not has_drop and typical_watched and watched < WATCHED_RATIO * typical_watched:
            find(
                "low_retention",
                f"People watch {watched:.0f}% on average, against a channel median of {typical_watched:.0f}%, "
                "with no single drop to blame. The pacing may be slow throughout.",
            )

    findings.sort(key=lambda finding: PRIORITY.index(finding["label"]))
    unchecked = [
        name
        for name, checked in [
            ("CTR", ctr_checked),
            ("impressions", typical_impressions is not None),
            ("retention", retention_checked),
        ]
        if not checked
    ]
    if findings:
        label, summary = findings[0]["label"], findings[0]["explanation"]
    elif ctr_checked and retention_checked:
        label, summary = "healthy", "Nothing to fix: clicks and retention are in line with this channel or better."
    else:
        label = "insufficient_data"
        summary = f"No problem found, but there was not enough data to check: {', '.join(unchecked)}."

    watch = video.watch
    return {
        "label": label,
        "summary": summary,
        "confidence": _confidence(label, impressions, views, len(peers)),
        "findings": findings,
        "not_checked": unchecked,
        "comparison": {
            "impressions": _row(impressions, reach.peer_impressions, 0),
            "ctr_percent": _row(None if ctr is None else ctr * 100, _percent(reach.peer_ctrs), 2),
            "views": _row(watch.views if watch else None, [stats.views for stats in peer_watch], 0),
            "engaged_views": _row(watch.engaged_views if watch else None, [s.engaged_views for s in peer_watch], 0),
            "average_view_seconds": _row(
                watch.average_view_seconds if watch else None, [s.average_view_seconds for s in peer_watch]
            ),
            "average_percentage_viewed": _row(
                watch.average_view_percentage if watch else None, [s.average_view_percentage for s in peer_watch]
            ),
            "percent_watching_after_hook": _row(None if hook is None else hook * 100, _percent(peer_hooks)),
        },
        "impressions_and_ctr_basis": reach.description,
        "retention": {
            "hook_ends_at": timestamp(hook_seconds(video.duration)),
            "biggest_drop_after_hook": drop
            and {
                "from": timestamp(drop.start_seconds),
                "to": timestamp(drop.end_seconds),
                "viewers_lost_percent": round(drop.size * 100, 1),
            },
            # Every fifth point is enough to see the shape.
            "curve": [
                {"at": timestamp(position * video.duration), "percent_watching": round(watching * 100, 1)}
                for position, watching in video.curve[4::5]
            ],
        },
    }
