"""The simulator drives the same navigator as live GPS, so these tests cover both."""

import copy
import itertools

import pytest

from trailhead.core.navigator import Navigator, SimulatedHiker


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
