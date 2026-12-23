from __future__ import annotations

import copy

import pytest

from trailhead.core.matching import RouteMatch
from trailhead.core.offroute import OffRouteDetector, return_guidance


def detector():
    return OffRouteDetector(enter_m=50, exit_m=30, dwell_s=15)


def run(det, offsets, accuracy=None, start=0.0):
    return [det.update(start + t, offset, accuracy) for t, offset in enumerate(offsets)]


def test_alarm_only_after_dwell():
    states = run(detector(), [80] * 20)
    assert states[0].status == "suspect"
    assert states[0].since_s == 0.0
    assert states[14].status == "suspect"
    assert states[15].status == "off_route"
    assert [s.changed for s in states].count(True) == 2


def test_no_flapping_around_entry_threshold():
    states = run(detector(), [55, 45] * 100)
    statuses = [s.status for s in states]
    first = statuses.index("off_route")
    assert set(statuses[first:]) == {"off_route"}


def test_short_spike_below_exit_cancels():
    states = run(detector(), [80] * 5 + [10] + [80] * 5)
    assert states[5].status == "on_route"
    assert states[5].since_s is None
    assert "off_route" not in [s.status for s in states]


def test_returns_only_inside_exit_distance():
    det = detector()
    run(det, [80] * 20)
    assert det.update(20, 40).status == "off_route"
    assert det.update(21, 29).status == "on_route"


def test_poor_accuracy_widens_threshold_and_unusable_fixes_are_ignored():
    assert run(detector(), [70] * 30, accuracy=40)[-1].status == "on_route"
    assert run(detector(), [500] * 30, accuracy=300)[-1].status == "on_route"


def test_silence_does_not_count_as_dwell():
    det = detector()
    det.update(0, 80)
    assert det.update(600, 80).status == "suspect"


def test_rejects_bad_input():
    det = detector()
    det.update(10, 0)
    with pytest.raises(ValueError):
        det.update(9, 0)
    with pytest.raises(ValueError):
        det.update(11, float("nan"))
    with pytest.raises(ValueError):
        OffRouteDetector(enter_m=30, exit_m=50)


def test_deepcopy_keeps_independent_state():
    det = detector()
    run(det, [80] * 5)
    clone = copy.deepcopy(det)
    run(clone, [0], start=5)
    assert det.update(20, 80).status == "off_route"


def test_return_guidance_points_back_to_match():
    match = RouteMatch(0, 111, 46.0, 11.0, 0, 0, False)
    guidance = return_guidance(46.001, 11.0, match)
    assert guidance.distance_m == pytest.approx(111.2, abs=0.1)
    assert guidance.bearing_deg == pytest.approx(180)
    assert guidance.compass == "S"
