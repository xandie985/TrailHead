from __future__ import annotations

import itertools
import math

import numpy as np
import pytest

from benchmarks.bench_navigation import load_real_route, make_route, position_at, walk_distances
from trailhead.core.geo import LocalProjection
from trailhead.core.matching import RouteMatcher

PROJECTION = LocalProjection(46.0, 11.0)


def route_xy(*corners, step=10.0):
    """Route through corners given in local metres, densified every step metres."""
    latlon = []
    for (x0, y0), (x1, y1) in itertools.pairwise(corners):
        n = max(1, int(math.hypot(x1 - x0, y1 - y0) / step))
        for k in range(n):
            latlon.append(PROJECTION.to_latlon(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n))
    latlon.append(PROJECTION.to_latlon(*corners[-1]))
    return make_route(latlon)


SQUARE = route_xy((0, 0), (300, 0), (300, 300), (0, 300), (0, 0))
OUT_AND_BACK = route_xy((0, 0), (500, 0), (0, 0))
FIGURE_EIGHT = route_xy((0, 0), (200, 200), (400, 0), (400, 200), (200, 0), (0, 200), (0, 0))


def walk(route, noise_m, seed=1, step_s=5.0, matcher=None):
    """Feed a noisy walk along the route; returns (truth, estimate) along-route arrays."""
    matcher = matcher or RouteMatcher(route)
    rng = np.random.default_rng(seed)
    truth = walk_distances(route, step_s)
    lat, lon = position_at(route, truth)
    x, y = PROJECTION.to_xy(lat, lon)
    lat, lon = PROJECTION.to_latlon(
        x + rng.normal(0, noise_m, len(x)), y + rng.normal(0, noise_m, len(y))
    )
    prev, estimates = None, []
    for a, b in zip(lat, lon, strict=True):
        prev = matcher.match(a, b, prev_dist_m=prev).dist_m
        estimates.append(prev)
    return truth, np.array(estimates)


@pytest.mark.parametrize("route", [SQUARE, OUT_AND_BACK, FIGURE_EIGHT])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_noisy_walk_never_switches_pass(route, seed):
    truth, estimate = walk(route, noise_m=5.0, seed=seed)
    assert np.abs(estimate - truth).max() < 40.0


def test_real_loop_route_progresses_without_wrapping():
    route = load_real_route()
    length = route[-1].dist_m
    truth, estimate = walk(route, noise_m=5.0)
    assert np.abs(np.diff(estimate)).max() < 0.05 * length
    assert np.abs(estimate - truth).mean() < 15.0
    assert estimate[0] < 20.0
    assert estimate[-1] > length - 20.0


def test_loop_start_without_history_is_zero_and_flagged_ambiguous():
    lat, lon = PROJECTION.to_latlon(0.0, 3.0)
    match = RouteMatcher(SQUARE).match(lat, lon)
    assert match.dist_m < 10.0
    assert match.ambiguous


def test_history_selects_the_finish_of_a_loop():
    lat, lon = PROJECTION.to_latlon(0.0, 3.0)
    match = RouteMatcher(SQUARE).match(lat, lon, prev_dist_m=1190.0)
    assert match.dist_m > 1190.0


def test_heading_separates_out_and_back_legs():
    matcher = RouteMatcher(OUT_AND_BACK)
    lat, lon = PROJECTION.to_latlon(200.0, 0.0)
    assert matcher.match(lat, lon, heading_deg=90.0).dist_m == pytest.approx(200, abs=1)
    assert matcher.match(lat, lon, heading_deg=270.0).dist_m == pytest.approx(800, abs=1)


def test_large_gap_can_still_move_to_the_right_place():
    lat, lon = PROJECTION.to_latlon(300.0, 200.0)
    match = RouteMatcher(SQUARE).match(lat, lon, prev_dist_m=0.0)
    assert match.dist_m == pytest.approx(500, abs=1)
    assert not match.ambiguous


def test_projects_between_vertices():
    route = route_xy((0, 0), (1000, 0), step=1000.0)
    lat, lon = PROJECTION.to_latlon(420.0, 30.0)
    match = RouteMatcher(route).match(lat, lon)
    assert match.dist_m == pytest.approx(420, abs=0.5)
    assert match.offset_m == pytest.approx(30, abs=0.1)
    assert match.segment_index == 0


def test_single_point_and_duplicate_points():
    single = RouteMatcher(make_route([(46.0, 11.0)])).match(46.001, 11.0)
    assert single.dist_m == 0.0
    assert single.offset_m == pytest.approx(111.2, abs=0.1)
    route = make_route([(46.0, 11.0), (46.0, 11.0), (46.001, 11.0)])
    assert RouteMatcher(route).match(46.0005, 11.0).offset_m == pytest.approx(0, abs=1e-6)


def test_invalid_input_is_rejected():
    with pytest.raises(ValueError):
        RouteMatcher([])
    with pytest.raises(ValueError):
        RouteMatcher(SQUARE).match(float("nan"), 11.0)
    with pytest.raises(ValueError):
        RouteMatcher(SQUARE).match(46.0, 11.0, prev_dist_m=float("nan"))
