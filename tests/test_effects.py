"""The statistics on synthetic decay curves, where the truth is known."""

import random
from math import exp

import pytest

from yt_optimizer.decay import expected_decay
from yt_optimizer.effects import Effect, combine, t_critical, versus_peers, window_effect

BEFORE, AFTER = list(range(5, 12)), list(range(13, 20))


def decaying(size=2000.0, slope=-1.0, lift=1.0, noise=0.0, rng=None):
    """Daily counts falling with age, multiplied by lift from day 12 on."""
    counts = {}
    for age in range(1, 25):
        wobble = exp(rng.gauss(0, noise)) if rng else 1
        counts[age] = round(size * age**slope * wobble * (lift if age >= 12 else 1))
    return counts


def measure(own, peers):
    decay = expected_decay(own, BEFORE, AFTER, peers)
    days = [[(own[age], decay.shape[age]) for age in ages] for ages in (BEFORE, AFTER)]
    return window_effect(*days, events=True, drift_variance=decay.variance)


@pytest.mark.parametrize("peers", [[], [decaying(size) for size in (500, 3000, 9000)]], ids=["own curve", "peers"])
def test_natural_decay_is_not_blamed_on_the_change(peers):
    own = decaying()
    assert sum(own[a] for a in AFTER) < 0.6 * sum(own[a] for a in BEFORE)  # naively, a disaster
    effect = measure(own, peers)
    assert effect.ratio == pytest.approx(1, abs=0.03)
    assert effect.verdict == "inconclusive"


@pytest.mark.parametrize(("lift", "verdict"), [(1.5, "improved"), (0.6, "worse"), (1.02, "inconclusive")])
def test_finds_real_effects_hidden_in_the_decay(lift, verdict):
    peers = [decaying(size) for size in (500, 3000, 9000)]
    for effect in (measure(decaying(lift=lift), []), measure(decaying(lift=lift), peers)):
        assert effect.ratio == pytest.approx(lift, rel=0.05)
        assert effect.verdict == verdict


@pytest.mark.parametrize("with_peers", [False, True])
def test_rarely_sees_effects_that_are_not_there(with_peers):
    rng = random.Random(1)
    runs, wrong = 400, 0
    for _ in range(runs):
        peers = [decaying(rng.uniform(500, 9000), rng.gauss(-1, 0.2), 1, 0.3, rng) for _ in range(6 * with_peers)]
        wrong += measure(decaying(2000, rng.gauss(-1, 0.2), 1, 0.3, rng), peers).verdict != "inconclusive"
    assert wrong / runs < 0.08


def test_peers_that_disagree_make_the_result_less_certain():
    alike = measure(decaying(), [decaying(slope=s) for s in (-1, -1.05, -0.95)])
    mixed = measure(decaying(), [decaying(slope=s) for s in (-1, -2.5, -0.1)])
    assert mixed.high / mixed.low > 2 * alike.high / alike.low


def test_ctr_needs_enough_clicks():
    def ctr(impressions, before, after):
        return window_effect(
            [(impressions * before, impressions)] * 7, [(impressions * after, impressions)] * 7, events=True
        )

    assert ctr(200, 0.04, 0.05).verdict == "inconclusive"  # 56 against 70 clicks
    assert ctr(5000, 0.04, 0.05).verdict == "improved"
    assert ctr(5000, 0.04, 0.04).ratio == pytest.approx(1)
    assert ctr(5000, 0.04, 0).verdict == "worse"


def test_one_spike_is_not_an_improvement():
    flat = [(40, 1000)] * 7
    assert window_effect(flat, [(40, 1000)] * 6 + [(300, 1000)], events=True).verdict == "inconclusive"


def test_windows_without_data():
    assert window_effect([(0, 0)] * 7, [(1, 10)] * 7, events=True) is None


def test_single_video_against_peers():
    peers = [0.46, 0.48, 0.5, 0.49, 0.47, 0.51]
    assert versus_peers(0.8, peers).verdict == "improved"
    assert versus_peers(0.5, peers).verdict == "inconclusive"
    assert versus_peers(0.25, peers).verdict == "worse"
    assert versus_peers(0.5, peers[:2]) is None
    assert versus_peers(1500, [60, 3000, 700, 1200]).verdict == "inconclusive"


def test_repeated_small_wins_add_up():
    assert combine([1.2, 1.25, 1.18, 1.22]).verdict == "improved"
    assert combine([1.5, 0.7, 1.2]).verdict == "inconclusive"
    assert combine([1.5, 1.5]) is None


def test_tiny_effects_are_not_wins_however_certain():
    assert Effect(1.02, 1.01, 1.03).verdict == "inconclusive"


@pytest.mark.parametrize(("degrees", "expected"), [(1, 12.706), (4, 2.776), (12, 2.179), (54, 2.005)])
def test_t_critical(degrees, expected):
    assert t_critical(degrees) == pytest.approx(expected, rel=0.01)
