from __future__ import annotations

import numpy as np
import pytest

from benchmarks.bench_navigation import Noise, noisy_fixes
from trailhead.core.filtering import FilterConfig, Fix, filter_track, track_distance_m
from trailhead.core.geo import haversine_m

M_PER_DEG = 111_195.0


def straight(speed=1.2, n=200, t0=0.0, accuracy=10.0):
    return [Fix(t0 + k, 46.0 + speed * k / M_PER_DEG, 11.0, 500.0, accuracy) for k in range(n)]


def test_empty_and_single():
    assert filter_track([]).points == []
    assert filter_track([]).filtered_distance_m == 0.0
    one = filter_track(straight(n=1))
    assert len(one.points) == 1
    assert one.filtered_distance_m == 0.0


def test_clean_straight_walk_is_preserved():
    fixes = straight()
    result = filter_track(fixes)
    assert result.rejected == []
    assert result.filtered_distance_m == pytest.approx(track_distance_m(fixes), rel=0.005)
    assert result.points[50].ele == 500.0


def test_slow_climb_is_not_mistaken_for_a_stop():
    fixes = straight(speed=0.5)
    result = filter_track(fixes)
    assert result.filtered_distance_m == pytest.approx(track_distance_m(fixes), rel=0.02)


def test_outlier_and_bad_inputs_are_rejected_with_reasons():
    fixes = straight()
    fixes[50] = Fix(50, fixes[50].lat + 200 / M_PER_DEG, 11.0, None, 10.0)
    fixes[60] = Fix(60, fixes[60].lat, 11.0, None, 500.0)
    fixes[70] = Fix(70, float("nan"), 11.0)
    fixes[80] = Fix(79, fixes[80].lat, 11.0, None, 10.0)
    reasons = dict(filter_track(fixes).rejected)
    assert reasons == {50: "speed", 60: "accuracy", 70: "invalid", 80: "time"}


def test_duplicate_positions_and_all_invalid():
    same = [Fix(k, 46.0, 11.0) for k in range(10)]
    assert filter_track(same).filtered_distance_m == pytest.approx(0, abs=1e-6)
    result = filter_track([Fix(0, float("nan"), 11.0)])
    assert result.points == []
    assert result.rejected == [(0, "invalid")]


def test_a_first_fix_spike_is_discarded():
    fixes = straight()
    fixes[0] = Fix(0, 46.01, 11.0, None, 10.0)
    result = filter_track(fixes)
    assert dict(result.rejected)[0] == "speed"
    assert haversine_m(result.points[0].lat, 11.0, fixes[6].lat, 11.0) < 15


def test_a_real_relocation_is_accepted_after_a_few_rejects():
    before = straight(n=50)
    after = [Fix(f.t_s, f.lat + 0.01, f.lon, None, 10.0) for f in straight(n=50, t0=50)]
    result = filter_track(before + after)
    assert len(result.rejected) == FilterConfig().max_rejects
    assert result.points[-1].lat == pytest.approx(after[-1].lat, abs=1e-4)


def test_noisy_stop_and_walk():
    n = 600
    lat = np.full(n, 46.0)
    lat[300:] += 1.2 * np.arange(300) / M_PER_DEG
    fixes = noisy_fixes(
        lat, np.full(n, 11.0), 1.0, Noise(4, 60, 1.5, 0.01), np.random.default_rng(7)
    )
    truth_m = 1.2 * 299
    result = filter_track(fixes)
    stopped = [f for f in result.points if f.t_s < 300]
    assert track_distance_m(stopped) < 60
    assert result.filtered_distance_m == pytest.approx(truth_m, rel=0.15)
    assert result.raw_distance_m > 2 * truth_m


def test_causal_mode_returns_same_fixes_as_smoothed():
    fixes = straight()
    causal, smoothed = filter_track(fixes, smooth=False), filter_track(fixes)
    assert [p.t_s for p in causal.points] == [p.t_s for p in smoothed.points]
