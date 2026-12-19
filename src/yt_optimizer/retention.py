"""Reading a retention curve: the hook, and the biggest drop after it."""

from dataclasses import dataclass
from statistics import median

from .analytics import RetentionCurve

HOOK_SECONDS = 30
HOOK_MAX_SHARE = 0.25  # on short videos, 30 s would be most of the video
DROP_SPAN = 5  # points, so 5% of the video on YouTube's 100-point curve
OUTRO_START = 0.9  # nearly every video loses viewers at the end screen


@dataclass(frozen=True)
class Drop:
    start_seconds: float
    end_seconds: float
    size: float  # share of viewers lost, 0.1 = 10 points


def hook_seconds(duration: int) -> float:
    return min(HOOK_SECONDS, duration * HOOK_MAX_SHARE)


def retention_at_hook(curve: RetentionCurve, duration: int) -> float | None:
    position = hook_seconds(duration) / duration
    return next((watching for point, watching in curve if point >= position), None)


def _mid_drops(curve: RetentionCurve, duration: int) -> dict[float, Drop]:
    """Every drop between the hook and the outro, by where in the video it starts (0 to 1)."""
    position = hook_seconds(duration) / duration
    middle = [point for point in curve if position <= point[0] <= OUTRO_START]
    return {
        round(start[0], 2): Drop(start[0] * duration, end[0] * duration, start[1] - end[1])
        for start, end in zip(middle, middle[DROP_SPAN:], strict=False)
    }


def biggest_mid_drop(curve: RetentionCurve, duration: int) -> Drop | None:
    return max(_mid_drops(curve, duration).values(), key=lambda drop: drop.size, default=None)


def unusual_mid_drop(
    video: tuple[RetentionCurve, int], peers: list[tuple[RetentionCurve, int]]
) -> tuple[Drop, float] | None:
    """The drop that most exceeds the peers' median drop at the same point, and by how much.

    All Shorts lose viewers steadily, so the biggest drop alone says little.
    """
    peer_drops = [_mid_drops(*peer) for peer in peers]
    candidates = []
    for position, drop in _mid_drops(*video).items():
        sizes = [drops[position].size for drops in peer_drops if position in drops]
        if sizes:
            candidates.append((drop, drop.size - median(sizes)))
    return max(candidates, key=lambda candidate: candidate[1], default=None)


def timestamp(seconds: float) -> str:
    minutes, secs = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"
