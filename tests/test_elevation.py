from __future__ import annotations

import math

import numpy as np
import pytest

from trailhead.core.elevation import gain_loss, grades, smooth_elevations
from trailhead.core.models import TrackPoint


def profile(dist: np.ndarray) -> np.ndarray:
    """Two climbs and a descent, piecewise linear with vertices every 500 m."""
    return np.interp(dist, [0, 500, 1000, 1500, 2000], [100, 180, 130, 260, 240])


def total(dist: np.ndarray) -> tuple[float, float]:
    return gain_loss(smooth_elevations(dist, profile(dist)))


@pytest.mark.parametrize("spacing", [50, 25, 5, 1])
def test_densifying_the_same_terrain_does_not_change_totals(spacing):
    gain, loss = total(np.arange(0, 2000 + spacing, spacing, dtype=float))
    reference_gain, reference_loss = total(np.arange(0, 2001, 10, dtype=float))
    assert gain == pytest.approx(reference_gain, abs=2)
    assert loss == pytest.approx(reference_loss, abs=2)
    assert gain == pytest.approx(210, abs=6)  # smoothing rounds off vertices
    assert loss == pytest.approx(70, abs=6)


def test_long_gentle_climb_is_counted_in_full():
    dist = np.arange(0, 10_001, 5.0)
    ele = dist * 0.02  # 0.1 m per step: a per-step threshold would see nothing
    gain, loss = gain_loss(smooth_elevations(dist, ele))
    assert gain == pytest.approx(200)
    assert loss == 0


def test_noise_below_threshold_is_ignored():
    rng = np.random.default_rng(0)
    assert gain_loss(500 + rng.uniform(-1, 1, 1000), threshold_m=3) == (0, 0)


def test_small_dips_do_not_split_or_shrink_a_climb():
    assert gain_loss([0, 10, 9, 20], threshold_m=3) == (20, 0)
    assert gain_loss([0, 10, 5, 20], threshold_m=3) == (25, 5)


def test_initial_and_final_reversals():
    assert gain_loss([10, 9, 30], threshold_m=3) == (21, 0)
    assert gain_loss([30, 10, 11], threshold_m=3) == (0, 20)
    assert gain_loss([0, 20, 19], threshold_m=3) == (20, 0)


@pytest.mark.parametrize("ele", [[], [5.0], [5.0, 5.0]])
def test_degenerate_profiles(ele):
    assert gain_loss(ele) == (0, 0)
    assert smooth_elevations(list(range(len(ele))), ele) == ele


def test_duplicate_distances_are_merged():
    result = smooth_elevations([0, 0, 100, 100, 200], [0, 2, 10, 10, 20])
    assert len(result) == 5
    assert result[2] == result[3]
    assert smooth_elevations([0, 0, 0], [1, 2, 3]) == [1, 2, 3]


def test_constant_slope_is_unchanged_including_near_the_ends():
    dist = [0, 3, 10, 60, 61, 200]
    ele = [d / 10 for d in dist]
    assert smooth_elevations(dist, ele) == pytest.approx(ele)


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_non_finite_values_are_rejected(bad):
    with pytest.raises(ValueError):
        gain_loss([1, bad, 3])
    with pytest.raises(ValueError):
        smooth_elevations([0, 1, 2], [1, bad, 3])


def test_bad_inputs_are_rejected():
    with pytest.raises(ValueError):
        smooth_elevations([0, 2, 1], [1, 2, 3])
    with pytest.raises(ValueError):
        smooth_elevations([0, 1], [1])


def test_grades_per_segment():
    points = [TrackPoint(0, 0, e, d) for d, e in [(0, 0), (100, 10), (100, 12), (200, 2)]]
    assert grades(points) == pytest.approx([0.1, 0, -0.1])
    assert grades(points[:1]) == []
