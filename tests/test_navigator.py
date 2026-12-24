"""The simulator drives the same navigator as live GPS, so these tests cover both."""

import copy
import itertools

import pytest

from trailhead.core.models import Poi
from trailhead.core.navigator import Navigator, SimulatedHiker
from trailhead.core.stages import plan_stages
from trailhead.services.gpx_io import build_route

LAT_PER_M = 1 / 111_195


@pytest.fixture
def out_and_back():
    """5 km north and back, with a spring at 1 km that is passed again at 9 km."""
    metres = [*range(0, 5001, 50), *range(4950, -1, -50)]
    coords = [(46 + m * LAT_PER_M, 11.0, 500.0) for m in metres]
    spring = Poi("s", 46 + 1000 * LAT_PER_M, 11.0001, "spring", "Spring", source="gpx")
    return build_route("Out and back", coords, [spring])


def feed(nav, metres, t_s, **extra):
    return nav.update(t_s, 46 + metres * LAT_PER_M, 11.0, **extra)


def walk(sim, dt_s=60.0):
    updates = []
    while not sim.finished:
        updates.append(sim.step(dt_s))
    return updates


def test_simulated_walk_progresses_from_start_to_finish(trento_route):
    updates = walk(SimulatedHiker(Navigator(trento_route)))
    progress = [u.hud.progress for u in updates]
    assert progress[0] < 0.05
    assert progress[-1] == pytest.approx(1.0, abs=0.01)
    assert all(b >= a - 0.01 for a, b in itertools.pairwise(progress))
    assert not any(u.off_route.status == "off_route" for u in updates)


@pytest.mark.parametrize("dt_s", [5.0, 60.0, 300.0])
def test_wrong_turn_is_reported_at_any_playback_speed(trento_route, dt_s):
    sim = SimulatedHiker(Navigator(trento_route))
    sim.step(900)
    sim.start_detour()
    cues = [u.cue.text for u in walk(sim, dt_s) if u.cue]
    # At very high speed one step can hold both cues; only the latest is spoken.
    if dt_s < 300:
        assert any(c.startswith("You are off the route") for c in cues)
    assert "You are back on the route." in cues


@pytest.mark.parametrize("start_s", [0, 600, 1500, 2700, 4500])
def test_wrong_turn_stays_off_the_route_until_the_hiker_returns(trento_route, start_s):
    """Also on this loop, where the start and the way back lie side by side."""
    sim = SimulatedHiker(Navigator(trento_route))
    if start_s:
        sim.step(start_s)
    sim.start_detour()
    off = [sim.step(30).off_route.status == "off_route" for _ in range(40)]
    first, last = off.index(True), len(off) - 1 - off[::-1].index(True)
    assert last - first >= 5
    assert all(off[first : last + 1])


def test_guidance_points_back_to_the_trail(trento_route):
    sim = SimulatedHiker(Navigator(trento_route))
    sim.step(900)
    sim.start_detour()
    guided = [u for u in walk(sim, 5.0) if u.guidance]
    assert guided
    assert all(0 < u.guidance.distance_m <= sim.DETOUR_OFFSET_M + 5 for u in guided)


def test_each_cue_id_is_unique(trento_route):
    ids = [u.cue.id for u in walk(SimulatedHiker(Navigator(trento_route)), 5.0) if u.cue]
    assert ids
    assert len(ids) == len(set(ids))


def test_slow_walker_gets_later_arrival(trento_route):
    nav = Navigator(trento_route)
    ghost = SimulatedHiker(Navigator(trento_route))
    for t in range(0, 3000, 10):
        # Covers in t seconds what the model expects in t / 1.5.
        ghost.t_s = t / 1.5
        lat, lon, ele, _ = ghost._position(ghost.dist_m)
        update = nav.update(t, lat, lon, ele=ele)
    assert update.pace_factor == pytest.approx(1.5, abs=0.15)
    planned = nav.timer.eta_s(update.hud.dist_m, trento_route.stats.distance_m)
    assert update.hud.eta_finish_s == pytest.approx(planned * update.pace_factor)


def test_clock_restart_does_not_crash(trento_route):
    nav = Navigator(trento_route)
    start = trento_route.points[0]
    nav.update(1_700_000_000, start.lat, start.lon)
    assert nav.update(1.0, start.lat, start.lon).hud.progress == pytest.approx(0, abs=0.01)


def test_state_is_deep_copyable(trento_route):
    nav = Navigator(trento_route)
    nav.update(0, trento_route.points[0].lat, trento_route.points[0].lon)
    assert copy.deepcopy(nav).last == nav.last


def test_one_useless_fix_does_not_move_progress_to_the_other_leg(out_and_back):
    nav = Navigator(out_and_back)
    for k in range(101):
        feed(nav, 10 * k, 10 * k)
    poor = feed(nav, 4600, 1010, accuracy_m=2000)
    assert poor.hud.dist_m == pytest.approx(1000, abs=20)
    assert poor.accuracy_m == 2000
    for k in range(101, 201):
        update = feed(nav, 10 * k, 10 * k + 10)
    assert update.hud.dist_m == pytest.approx(2000, abs=20)


def test_small_clock_jitter_keeps_the_leg(out_and_back):
    nav = Navigator(out_and_back)
    for k in range(701):
        metres = 10 * k if k <= 500 else 10_000 - 10 * k
        feed(nav, metres, 10 * k)
    assert feed(nav, 3000, 6999.999).hud.dist_m == pytest.approx(7000, abs=20)


def test_spring_on_an_out_and_back_counts_both_times(out_and_back):
    (spring,) = out_and_back.pois
    assert spring.route_dists_m == pytest.approx((1000, 9000), abs=20)
    nav = Navigator(out_and_back)
    for k in range(801):
        metres = 10 * k if k <= 500 else 10_000 - 10 * k
        update = feed(nav, metres, 10 * k)
    assert update.hud.next_water_m == pytest.approx(1000, abs=30)
    (stage,) = plan_stages(out_and_back).stages
    assert len(stage.water) == 1
    assert stage.longest_dry_m == pytest.approx(8000, abs=40)
