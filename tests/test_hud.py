from __future__ import annotations

import pytest

from trailhead.core.hud import compute_hud
from trailhead.core.matching import RouteMatcher
from trailhead.core.models import Checkpoint, Poi, Route, RouteStats, TrackPoint
from trailhead.core.timing import RouteTimer

DEG_M = 111_195.0


def lat(dist_m: float) -> float:
    return 46.0 + dist_m / DEG_M


def poi(dist_m: float, kind: str = "drinking_water", north_m: float | None = None) -> Poi:
    at = dist_m if north_m is None else north_m
    return Poi(f"{kind}-{dist_m}", lat(at), 11.0, kind, kind, "osm", 0.0, dist_m)


def make(pois=(), checkpoints=True, ele=500.0, source="gpx"):
    points = tuple(TrackPoint(lat(d), 11.0, ele, d) for d in range(0, 2001, 100))
    marks = tuple(
        Checkpoint(n, lat(d), 11.0, ele, d)
        for n, d in (("Start", 0.0), ("Km 1", 1000.0), ("End", 2000.0))
    )
    route = Route(
        "r",
        points,
        marks if checkpoints else (),
        tuple(pois),
        RouteStats(2000, 0, 0, ele, ele, 0),
        elevation_source=source,
    )
    return route, RouteMatcher(route.points), RouteTimer(route.points, "naismith")


def test_at_start():
    hud = compute_hud(*make([poi(300)]), lat(0), 11.0)
    assert hud.progress == pytest.approx(0, abs=0.001)
    assert hud.next_checkpoint.name == "Km 1"
    assert hud.at_checkpoint.name == "Start"
    assert hud.eta_checkpoint_s == pytest.approx(720, abs=2)
    assert hud.eta_finish_s == pytest.approx(1440, abs=2)
    assert hud.next_water_m == pytest.approx(300, abs=2)


def test_at_end_and_past_the_end():
    route, matcher, timer = make([poi(300)])
    for position in (2000, 2500):
        hud = compute_hud(route, matcher, timer, lat(position), 11.0, prev_dist_m=1900)
        assert hud.progress == pytest.approx(1)
        assert hud.remaining_m == pytest.approx(0, abs=1)
        assert hud.next_checkpoint is None and hud.eta_checkpoint_s is None
        assert hud.eta_finish_s == pytest.approx(0, abs=1)
        assert hud.next_water is None and hud.next_water_m is None
    assert hud.offset_m == pytest.approx(500, abs=5)


def test_without_water_checkpoints_or_elevation():
    hud = compute_hud(*make(checkpoints=False, source="none"), lat(500), 11.0)
    assert hud.next_water is None and hud.next_checkpoint is None and hud.at_checkpoint is None
    assert hud.ele_m is None and not hud.high_altitude


def test_off_route_keeps_reporting_progress():
    hud = compute_hud(*make(), lat(500), 11.01)
    assert hud.offset_m > 500
    assert hud.progress == pytest.approx(0.25, abs=0.01)


def test_nearby_is_sorted_by_straight_line_distance():
    pois = [poi(600, "peak", north_m=600), poi(520), poi(1500)]
    hud = compute_hud(*make(pois), lat(500), 11.0)
    assert [n.poi.dist_m for n in hud.nearby] == [520, 600]
    assert hud.nearby[0].distance_m == pytest.approx(20, abs=1)


def test_high_altitude_prefers_the_measured_elevation():
    assert compute_hud(*make(ele=2600), lat(0), 11.0).high_altitude
    hud = compute_hud(*make(ele=2600), lat(0), 11.0, ele=100.0)
    assert hud.ele_m == 100 and not hud.high_altitude
