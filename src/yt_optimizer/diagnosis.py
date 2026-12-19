"""Turns a video's numbers and its peers' numbers into findings. No API calls here.

Long videos are judged on clicks (CTR) and retention. Shorts are mostly served in a feed where
nobody clicks a thumbnail, so they are judged on how many viewers stay instead of swiping away.
"""

from dataclasses import dataclass
from math import sqrt
from statistics import median

from .analytics import RetentionCurve, WatchStats
from .reach_comparison import MIN_IMPRESSIONS_FOR_CTR, MIN_PEERS, ReachComparison
from .retention import Drop, biggest_mid_drop, hook_seconds, retention_at_hook, timestamp, unusual_mid_drop

MIN_VIEWS = 50  # below this, retention and stay rate are noise
# How far below the channel median counts as a problem.
CTR_RATIO = 0.8
STAY_RATIO = 0.8
HOOK_RATIO = 0.85
WATCHED_RATIO = 0.8
REACH_RATIO = 0.5
# Long videos: a mid-video drop must be large on its own and larger than this channel's usual one.
MIN_MID_DROP = 0.08
MID_DROP_RATIO = 1.5
# Shorts: points lost beyond what other Shorts lose at the same moment.
MIN_EXCESS_DROP = 0.10

# Causes come before symptoms: weak clicks or retention also reduce impressions and views.
PRIORITY = [
    "low_ctr",
    "low_stay_rate",
    "early_dropoff",
    "mid_dropoff",
    "low_retention",
    "low_impressions",
    "low_views",
]


@dataclass(frozen=True)
class VideoData:
    duration: int
    watch: WatchStats | None
    curve: RetentionCurve


def _median(values: list[float]) -> float | None:
    return median(values) if len(values) >= MIN_PEERS else None


def _noise(share: float, samples: int) -> float:
    """Half-width of the 95% interval of a share measured on this many samples."""
    share = min(max(share, 0.0), 1.0)
    return 1.96 * sqrt(share * (1 - share) / samples)


def _clearly_below(value: float, typical: float, samples: int, ratio: float) -> bool:
    """Below ratio * typical, by more than sampling noise could explain."""
    return value < ratio * typical and value + _noise(value, samples) < typical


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


def _confidence(label: str, is_short: bool, impressions: int | None, views: int, peers: int) -> dict:
    if label == "insufficient_data":
        return {"level": "low", "reason": "Too little data was available to be sure of the cause."}
    if label == "low_views":
        level = "medium" if is_short and peers >= 5 else "low"
        return {"level": level, "reason": "The view count is clear, but nothing measured here explains it."}
    levels = ["low", "medium", "high"]
    scores = [(views >= 100) + (views >= 500), 1 + (peers >= 5)]
    counts = f"{views} views, {peers} videos to compare with"
    if not is_short and label in {"low_ctr", "low_impressions", "healthy"}:
        scores.append(((impressions or 0) >= 1000) + ((impressions or 0) >= 5000))
        counts = f"{impressions or 0} impressions, {counts}"
    level = levels[min(scores)]
    advice = {"low": "Small numbers: treat this as a hint.", "medium": "Reasonable, but not certain.", "high": ""}
    return {"level": level, "reason": f"Based on {counts}. {advice[level]}".strip()}


def _drop_summary(drop: Drop | None) -> dict | None:
    return drop and {
        "from": timestamp(drop.start_seconds),
        "to": timestamp(drop.end_seconds),
        "viewers_lost_percent": round(drop.size * 100, 1),
    }


def diagnose(video: VideoData, peers: list[VideoData], reach: ReachComparison, is_short: bool) -> dict:
    findings: list[dict] = []

    def find(label: str, explanation: str) -> None:
        findings.append({"label": label, "explanation": explanation})

    watch = video.watch
    peers = [peer for peer in peers if peer.watch]
    # Engaged views kept one definition through YouTube's 2025 and 2026 view-count changes.
    everyone = [peer.watch for peer in peers] + ([watch] if watch else [])
    use_engaged = all(stats.engaged_views for stats in everyone)

    def count(stats: WatchStats | None) -> int:
        return 0 if stats is None else stats.engaged_views if use_engaged else stats.views

    own_count = count(watch)
    peer_counts = [count(peer.watch) for peer in peers]
    solid_peers = [peer for peer in peers if count(peer.watch) >= MIN_VIEWS]

    # Getting people to start watching
    impressions = reach.video.impressions if reach.video else None
    ctr = reach.video.ctr if reach.video else None
    typical_ctr, typical_impressions = _median(reach.peer_ctrs), _median(reach.peer_impressions)
    stay_rate = watch.stay_rate if watch else None
    peer_stay_rates = [peer.watch.stay_rate for peer in solid_peers]
    typical_stay = _median(peer_stay_rates)
    typical_count = _median(peer_counts)
    if is_short:
        start_checked = stay_rate is not None and typical_stay is not None and watch.views >= MIN_VIEWS
        if start_checked and _clearly_below(stay_rate, typical_stay, watch.views, STAY_RATIO):
            find(
                "low_stay_rate",
                f"People swipe away at once: {stay_rate:.0%} of views became engaged views, against a channel "
                f"median of {typical_stay:.0%}. That points at the very first frames and the premise.",
            )
    else:
        start_checked = ctr is not None and typical_ctr is not None and impressions >= MIN_IMPRESSIONS_FOR_CTR
        if start_checked and _clearly_below(ctr, typical_ctr, impressions, CTR_RATIO):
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
    if (is_short or not typical_impressions) and typical_count and own_count < REACH_RATIO * typical_count:
        unit = "engaged views" if use_engaged else "views"
        reason = (
            "YouTube stopped showing it sooner than usual. Feed reach varies a lot between Shorts."
            if is_short
            else "Without comparable impression counts, it is unclear whether it was shown less or clicked less."
        )
        find(
            "low_views",
            f"It got {own_count:,} {unit} against a channel median of {typical_count:,.0f} at the same age. {reason}",
        )

    # Keeping them
    hook = retention_at_hook(video.curve, video.duration)
    peer_hooks = [h for peer in solid_peers if (h := retention_at_hook(peer.curve, peer.duration)) is not None]
    typical_hook = _median(peer_hooks)
    drop = biggest_mid_drop(video.curve, video.duration)
    retention_checked = own_count >= MIN_VIEWS and hook is not None and typical_hook is not None
    if retention_checked:
        if _clearly_below(hook, typical_hook, own_count, HOOK_RATIO):
            find(
                "early_dropoff",
                f"People start but leave early: {hook:.0%} are still watching at "
                f"{timestamp(hook_seconds(video.duration))}, against a channel median of {typical_hook:.0%}. "
                "The opening may not deliver what the first impression promises.",
            )
        if is_short:
            unusual = unusual_mid_drop(
                (video.curve, video.duration), [(peer.curve, peer.duration) for peer in solid_peers if peer.curve]
            )
            if unusual and unusual[1] >= max(MIN_EXCESS_DROP, _noise(unusual[0].size, own_count)):
                drop = unusual[0]
                find(
                    "mid_dropoff",
                    f"Between {timestamp(drop.start_seconds)} and {timestamp(drop.end_seconds)} it loses "
                    f"{drop.size * 100:.0f}% of the starting audience, {unusual[1] * 100:.0f} points more than "
                    "your other Shorts lose at that moment.",
                )
        else:
            peer_drops = [d.size for peer in solid_peers if (d := biggest_mid_drop(peer.curve, peer.duration))]
            if drop and drop.size >= max(MIN_MID_DROP, MID_DROP_RATIO * (_median(peer_drops) or 0)):
                find(
                    "mid_dropoff",
                    f"The biggest drop after the opening is between {timestamp(drop.start_seconds)} and "
                    f"{timestamp(drop.end_seconds)}, where {drop.size * 100:.0f}% of the starting audience leaves.",
                )
        typical_watched = _median([peer.watch.average_view_percentage for peer in solid_peers])
        watched = watch.average_view_percentage
        has_drop = any(finding["label"] in {"early_dropoff", "mid_dropoff"} for finding in findings)
        if not has_drop and typical_watched and watched < WATCHED_RATIO * typical_watched:
            find(
                "low_retention",
                f"People watch {watched:.0f}% on average, against a channel median of {typical_watched:.0f}%, "
                "with no single drop to blame. The pacing may be slow throughout.",
            )

    findings.sort(key=lambda finding: PRIORITY.index(finding["label"]))
    checks = [("stay rate" if is_short else "CTR", start_checked), ("retention", retention_checked)]
    if not is_short:
        checks.insert(1, ("impressions", typical_impressions is not None))
    unchecked = [name for name, checked in checks if not checked]
    if findings:
        label, summary = findings[0]["label"], findings[0]["explanation"]
    elif start_checked and retention_checked:
        label = "healthy"
        what = "the share of viewers who stay" if is_short else "clicks"
        summary = f"Nothing to fix: {what} and retention are in line with this channel or better."
    else:
        label = "insufficient_data"
        summary = f"No problem found, but there was not enough data to check: {', '.join(unchecked)}."

    def watch_row(metric: str, digits: int = 1) -> dict:
        return _row(getattr(watch, metric) if watch else None, [getattr(p.watch, metric) for p in peers], digits)

    comparison = {
        "views": watch_row("views", 0),
        "engaged_views": watch_row("engaged_views", 0),
        "average_view_seconds": watch_row("average_view_seconds"),
        "average_percentage_viewed": watch_row("average_view_percentage"),
        "percent_watching_after_hook": _row(None if hook is None else hook * 100, _percent(peer_hooks)),
    }
    if is_short:
        comparison["stay_rate_percent"] = _row(
            None if stay_rate is None else stay_rate * 100, _percent(peer_stay_rates)
        )
    else:
        comparison["impressions"] = _row(impressions, reach.peer_impressions, 0)
        comparison["ctr_percent"] = _row(None if ctr is None else ctr * 100, _percent(reach.peer_ctrs), 2)
        comparison["impressions_and_ctr_basis"] = reach.description

    return {
        "label": label,
        "summary": summary,
        "confidence": _confidence(label, is_short, impressions, own_count, len(peers)),
        "findings": findings,
        "not_checked": unchecked,
        "comparison": comparison,
        "retention": {
            "hook_ends_at": timestamp(hook_seconds(video.duration)),
            "biggest_drop_after_hook": _drop_summary(drop),
            # Every fifth point is enough to see the shape.
            "curve": [
                {"at": timestamp(position * video.duration), "percent_watching": round(watching * 100, 1)}
                for position, watching in video.curve[4::5]
            ],
        },
    }
