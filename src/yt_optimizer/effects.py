"""How big a change was, and how sure we can be. Pure arithmetic, no API calls.

Everything is done on the log scale, where +100% and -50% are the same distance from "no change".
"""

from dataclasses import dataclass
from math import exp, log, sqrt
from statistics import mean, median, stdev

# Two-sided 95% critical values of Student's t. Beyond 3 the approximation is within 1%.
T_SMALL = {1: 12.706, 2: 4.303, 3: 3.182}
MIN_EFFECT = 0.05  # a change under 5% is not worth calling a win or a loss


@dataclass(frozen=True)
class Effect:
    """ratio 1.2 means 20% more than expected. low and high bound the 95% range."""

    ratio: float
    low: float
    high: float

    @property
    def verdict(self) -> str:
        if self.low > 1 and self.ratio >= 1 + MIN_EFFECT:
            return "improved"
        if self.high < 1 and self.ratio <= 1 - MIN_EFFECT:
            return "worse"
        return "inconclusive"


def t_critical(degrees: int) -> float:
    return T_SMALL.get(degrees) or 1.96 + 2.4 / degrees + 3.4 / degrees**2


def _effect(log_ratio: float, variance: float, degrees: int) -> Effect:
    margin = min(t_critical(degrees) * sqrt(variance), 20)  # keeps exp() finite
    return Effect(exp(log_ratio), exp(log_ratio - margin), exp(log_ratio + margin))


# One (numerator, denominator) per day, such as (clicks, impressions) or (views, expected share).
Days = list[tuple[float, float]]


def _log_rate(days: Days) -> float:
    # The half keeps a window without any events finite.
    return log((sum(n for n, _ in days) + 0.5) / sum(d for _, d in days))


def _variance(days: Days, events: bool) -> float:
    """From how much the result moves when one day is left out, so uneven days count as noise."""
    left_out = [_log_rate(days[:i] + days[i + 1 :]) for i in range(len(days))]
    center = mean(left_out)
    jackknife = (len(days) - 1) / len(days) * sum((value - center) ** 2 for value in left_out)
    # Counted events are never more certain than their number allows, however even the days look.
    return max(jackknife, 1 / (sum(n for n, _ in days) + 0.5)) if events else jackknife


def window_effect(
    before: Days, after: Days, *, events: bool, drift: float = 0.0, drift_variance: float = 0.0
) -> Effect | None:
    """The change in a rate between two windows, beyond an expected drift (a log ratio)."""

    def usable(days: Days) -> bool:
        return len(days) >= 3 and all(sum(d for _, d in days[:i] + days[i + 1 :]) > 0 for i in range(len(days)))

    if not usable(before) or not usable(after):
        return None
    variance = _variance(before, events) + _variance(after, events) + drift_variance
    return _effect(_log_rate(after) - _log_rate(before) - drift, variance, len(before) + len(after) - 2)


def versus_peers(value: float, peers: list[float]) -> Effect | None:
    """One video against earlier ones. The range covers how much single videos normally differ."""
    logs = [log(peer) for peer in peers if peer > 0]
    if value <= 0 or len(logs) < 3:
        return None
    return _effect(log(value) - median(logs), stdev(logs) ** 2 * (1 + 1 / len(logs)), len(logs) - 1)


def combine(ratios: list[float]) -> Effect | None:
    """The typical effect over several experiments, judged by how well they agree."""
    if len(ratios) < 3:
        return None
    logs = [log(ratio) for ratio in ratios]
    return _effect(mean(logs), stdev(logs) ** 2 / len(logs), len(logs) - 1)
