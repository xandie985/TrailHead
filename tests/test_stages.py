from __future__ import annotations

import itertools
import random

import pytest

from trailhead.core.models import Poi, Route, RouteStats, TrackPoint
from trailhead.core.stages import StageConfig, plan_stages, stages_from_splits
from trailhead.core.timing import RouteTimer

HOUR_M = 5000  # flat ground under Naismith: 5 km per hour


def poi(dist_m: float, kind: str = "alpine_hut", offset_m: float = 0, name: str = "") -> Poi:
    return Poi(f"{kind}-{dist_m}-{name}", 46.0, 11.0, kind, name or kind, "osm", offset_m, dist_m)


def route(length_m: float, pois: tuple[Poi, ...] = (), source: str = "gpx") -> Route:
    step = 500
    dists = [d * step for d in range(int(length_m // step) + 1)]
    if dists[-1] < length_m:
        dists.append(length_m)
    points = tuple(TrackPoint(46 + d / 111_195, 11.0, 500.0, d) for d in dists)
    stats = RouteStats(length_m, 0, 0, 500, 500, 0)
    return Route("test", points, (), pois, stats, elevation_source=source)


def config(target: float = 6, maximum: float = 8, **extra) -> StageConfig:
    return StageConfig(target_hours=target, max_hours=maximum, model="naismith", **extra)


def ends(plan):
    return [s.end_m for s in plan.stages]


def test_one_day_route():
    plan = plan_stages(route(2 * HOUR_M, (poi(HOUR_M),)), config(dry_warning_m=20_000))
    assert ends(plan) == [2 * HOUR_M]
    assert plan.feasible and not plan.warnings


def test_balances_days_instead_of_walking_as_far_as_possible():
    huts = tuple(poi(h * HOUR_M) for h in (3, 6, 8))
    plan = plan_stages(route(12 * HOUR_M, huts), config())
    assert ends(plan) == [6 * HOUR_M, 12 * HOUR_M]


def test_infeasible_gap_uses_an_unsupported_bivouac_and_says_so():
    plan = plan_stages(route(14 * HOUR_M), config())
    assert not plan.feasible
    assert len(plan.stages) == 2
    assert plan.stages[0].end_poi is None
    assert plan.stages[0].time_s == pytest.approx(7 * 3600, abs=900)
    assert all(s.time_s <= 8 * 3600 + 1e-6 for s in plan.stages)
    assert any("bivouac" in w for w in plan.warnings)


def test_real_stops_are_preferred_over_bivouacs():
    huts = (poi(6 * HOUR_M), poi(18 * HOUR_M))
    plan = plan_stages(route(24 * HOUR_M, huts), config())
    assert [s.end_poi for s in plan.stages] == [huts[0], None, huts[1], None]
    assert plan.stages[1].end_m == pytest.approx(12 * HOUR_M, abs=HOUR_M / 4)


def test_clustered_huts_give_no_empty_days():
    huts = tuple(poi(6 * HOUR_M + i, name=str(i)) for i in (0, 0.2, 3, 10))
    plan = plan_stages(route(12 * HOUR_M, huts), config())
    assert len(plan.stages) == 2
    assert all(s.distance_m > HOUR_M for s in plan.stages)


def test_hut_exactly_at_the_end():
    hut = poi(12 * HOUR_M)
    plan = plan_stages(route(12 * HOUR_M, (poi(6 * HOUR_M), hut)), config())
    assert plan.stages[-1].end_poi == hut
    assert len(plan.stages) == 2


def test_far_and_unsuitable_pois_are_not_stops():
    pois = (poi(6 * HOUR_M, offset_m=900), poi(6 * HOUR_M, "viewpoint"))
    plan = plan_stages(route(12 * HOUR_M, pois), config())
    assert not plan.feasible


def test_zero_length_and_single_point_routes():
    single = Route("s", (TrackPoint(46, 11, 1, 0),), (), (), RouteStats(0, 0, 0, 1, 1, 0))
    plan = plan_stages(single)
    assert plan.stages == () and plan.warnings
    with pytest.raises(ValueError):
        plan_stages(Route("e", (), (), (), RouteStats(0, 0, 0, 0, 0, 0)))


def test_missing_elevation_is_reported():
    plan = plan_stages(route(HOUR_M, source="none"), config())
    assert any("elevation" in w for w in plan.warnings)


def test_invalid_config():
    with pytest.raises(ValueError):
        StageConfig(target_hours=9, max_hours=8)


def brute_force_cost(stop_times, total_s, target_s, max_s):
    best = None
    for count in range(len(stop_times) + 1):
        for chosen in itertools.combinations(stop_times, count):
            times = [0, *chosen, total_s]
            days = [b - a for a, b in itertools.pairwise(times)]
            if max(days) <= max_s + 1e-6:
                cost = sum((d - target_s) ** 2 for d in days)
                best = cost if best is None else min(best, cost)
    return best


@pytest.mark.parametrize("seed", range(150))
def test_dynamic_programme_is_optimal(seed):
    rng = random.Random(seed)
    length = rng.randrange(8, 30) * HOUR_M
    huts = sorted(rng.sample(range(500, length, 500), rng.randrange(1, 9)))
    case = route(length, tuple(poi(d) for d in huts))
    settings = config(rng.choice([4, 5, 6]), rng.choice([7, 8, 10]))
    timer = RouteTimer(case.points, "naismith")
    expected = brute_force_cost(
        [timer.time_at(d) for d in huts],
        timer.total_s,
        settings.target_hours * 3600,
        settings.max_hours * 3600,
    )
    plan = plan_stages(case, settings)
    if expected is None:
        assert not plan.feasible
    else:
        assert plan.feasible
        cost = sum((s.time_s - settings.target_hours * 3600) ** 2 for s in plan.stages)
        assert cost == pytest.approx(expected)


def test_dry_stretch_includes_start_and_end_of_stage():
    pois = (poi(HOUR_M, "drinking_water"), poi(2 * HOUR_M, "spring"), poi(3000, "bus_stop"))
    plan = plan_stages(route(6 * HOUR_M, pois), config(dry_warning_m=15_000))
    stage = plan.stages[0]
    assert stage.longest_dry_m == 4 * HOUR_M
    assert len(stage.water) == 2 and len(stage.bailouts) == 1
    assert any("water" in w for w in plan.warnings)


def test_stage_without_water_is_dry_throughout():
    stage = plan_stages(route(HOUR_M), config()).stages[0]
    assert stage.longest_dry_m == HOUR_M
    assert stage.latlngs[0] == (46.0, 11.0)
    assert len(stage.latlngs) == len(route(HOUR_M).points)


def test_stages_from_splits():
    hut = poi(6 * HOUR_M)
    case = route(12 * HOUR_M, (hut,))
    plan = stages_from_splits(case, [6 * HOUR_M + 20], config())
    assert plan.stages[0].end_poi == hut
    assert plan.feasible
    edited = stages_from_splits(case, [2 * HOUR_M, 2 * HOUR_M], config())
    assert ends(edited) == [2 * HOUR_M, 12 * HOUR_M]
    assert not edited.feasible
    assert any("over the" in w for w in edited.warnings)
    assert any("bivouac" in w for w in edited.warnings)


@pytest.mark.parametrize("split", [0, -1, 12 * HOUR_M, 1e9])
def test_splits_outside_the_route_are_rejected(split):
    with pytest.raises(ValueError):
        stages_from_splits(route(12 * HOUR_M), [split])
