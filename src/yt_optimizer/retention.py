"""Reading a retention curve: the hook, and the biggest drop after it."""

from dataclasses import dataclass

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


def biggest_mid_drop(curve: RetentionCurve, duration: int) -> Drop | None:
    position = hook_seconds(duration) / duration
    middle = [point for point in curve if position <= point[0] <= OUTRO_START]
    drops = [
        Drop(start[0] * duration, end[0] * duration, start[1] - end[1])
        for start, end in zip(middle, middle[DROP_SPAN:], strict=False)
    ]
    return max(drops, key=lambda drop: drop.size, default=None)


def timestamp(seconds: float) -> str:
    minutes, secs = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"
