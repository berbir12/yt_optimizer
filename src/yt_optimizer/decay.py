"""What would have happened without the change.

Views and impressions fall as a video ages. The expected fall comes from the channel's other videos
at the same ages or, without enough of those, from extending the video's own curve.
"""

from dataclasses import dataclass
from math import exp, log
from statistics import mean, median, stdev

MIN_PEERS = 3
MIN_PEER_EVENTS = 50
STEEPEST = -3.0  # counts ~ age ** slope

Counts = dict[int, float]  # age in days -> count on that day


@dataclass(frozen=True)
class Decay:
    shape: Counts  # relative size expected at each age
    variance: float  # of the log of the expected after/before ratio
    basis: str


def _total(counts: Counts, ages: list[int]) -> float:
    return sum(counts.get(age, 0) for age in ages)


def _from_peers(before: list[int], after: list[int], peers: list[Counts]) -> Decay | None:
    usable = [peer for peer in peers if _total(peer, before) >= MIN_PEER_EVENTS]
    if len(usable) < MIN_PEERS:
        return None
    drops = [log((_total(peer, after) + 0.5) / _total(peer, before)) for peer in usable]
    shape = {
        age: max(median(peer.get(age, 0) / _total(peer, before) for peer in usable), 1e-6) for age in before + after
    }
    # Medians per day need not add up to the median drop, so scale the second window to match it.
    correction = exp(median(drops)) * _total(shape, before) / _total(shape, after)
    shape.update({age: shape[age] * correction for age in after})
    return Decay(shape, stdev(drops) ** 2, f"how {len(usable)} of your other videos changed at the same age")


def _from_own_curve(own: Counts, before: list[int], after: list[int]) -> Decay:
    xs = [log(age) for age in before]
    ys = [log(own.get(age, 0) + 0.5) for age in before]
    center_x, center_y = mean(xs), mean(ys)
    spread = sum((x - center_x) ** 2 for x in xs)
    raw_slope = sum((x - center_x) * (y - center_y) for x, y in zip(xs, ys, strict=True)) / spread
    residuals = sum((y - center_y - raw_slope * (x - center_x)) ** 2 for x, y in zip(xs, ys, strict=True))
    slope_variance = residuals / (len(xs) - 2) / spread
    slope = min(max(raw_slope, STEEPEST), 0.0)  # never expect growth
    distance = mean(log(age) for age in after) - center_x
    return Decay(
        {age: age**slope for age in before + after},
        slope_variance * distance**2,
        "this video's own trend before the change, because too few other videos have data at the same age",
    )


def expected_decay(own: Counts, before: list[int], after: list[int], peers: list[Counts]) -> Decay:
    """Ages must be 1 or more: the upload day is partial and follows no curve."""
    return _from_peers(before, after, peers) or _from_own_curve(own, before, after)
