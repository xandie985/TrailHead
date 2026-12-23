from __future__ import annotations

import math

import pytest

from trailhead.core.models import TrackPoint
from trailhead.core.timing import RouteTimer, calibrate_pace, leg_time_s, tobler_speed_mps


def line(*profile: tuple[float, float]) -> list[TrackPoint]:
    return [TrackPoint(46.0 + d / 111_195, 11.0, e, d) for d, e in profile]


def flat(length_m: int = 10_000, step: int = 100) -> list[TrackPoint]:
    return line(*((d, 500) for d in range(0, length_m + 1, step)))


def test_tobler_matches_published_values():
    assert tobler_speed_mps(0) * 3.6 == pytest.approx(5.04, abs=0.005)
    assert tobler_speed_mps(-0.05) * 3.6 == pytest.approx(6.0)
    assert tobler_speed_mps(0, off_path=True) == pytest.approx(0.6 * tobler_speed_mps(0))


def test_tobler_clamps_absurd_slopes():
    assert tobler_speed_mps(40) == tobler_speed_mps(1.0)
    assert tobler_speed_mps(-40) == tobler_speed_mps(-1.0)


def test_naismith():
    assert leg_time_s(5000, 0, 0, "naismith") == pytest.approx(3600)
    assert leg_time_s(5000, 600, 0, "naismith") == pytest.approx(7200)
    assert leg_time_s(5000, 0, 600, "naismith") == pytest.approx(3600)


@pytest.mark.parametrize(
    ("degrees", "correction_s"),
    [(3, 0), (8, -600), (20, 600)],
)
def test_langmuir_descent_corrections_per_300_m(degrees, correction_s):
    distance = 300 / math.tan(math.radians(degrees))
    naismith = leg_time_s(distance, 0, 300, "naismith")
    assert leg_time_s(distance, 0, 300, "langmuir") == pytest.approx(naismith + correction_s)


def test_zero_length_leg_takes_no_time_in_every_model():
    for model in ("naismith", "langmuir", "tobler"):
        assert leg_time_s(0, 10, 0, model) == 0


@pytest.mark.parametrize("args", [(-1, 0, 0), (1, math.nan, 0), (1, 0, -2)])
def test_leg_time_rejects_bad_values(args):
    with pytest.raises(ValueError):
        leg_time_s(*args)


def test_unknown_model_is_rejected():
    with pytest.raises(ValueError):
        leg_time_s(1, 0, 0, "magic")


def test_slope_models_are_applied_per_segment():
    # Out and back over a hill: net gain is zero, but the walk is slower than flat.
    hill = line(*((d, 300 - abs(d - 1000) * 0.3) for d in range(0, 2001, 100)))
    assert RouteTimer(hill).total_s > 1.2 * RouteTimer(flat(2000)).total_s


def test_timer_interpolates_and_clamps():
    timer = RouteTimer(flat(), "naismith")
    assert timer.total_s == pytest.approx(7200)
    assert timer.time_at(2550) == pytest.approx(2550 * 0.72)
    assert timer.time_at(-5) == 0
    assert timer.time_at(1e9) == timer.total_s
    assert timer.eta_s(2500, 5000) == pytest.approx(1800)
    assert timer.eta_s(5000, 2500) == 0


def test_pace_factor_scales_time():
    assert RouteTimer(flat(), pace_factor=1.5).total_s == pytest.approx(
        1.5 * RouteTimer(flat()).total_s
    )


def test_timer_edge_cases():
    assert RouteTimer(line((0, 1))).total_s == 0
    assert RouteTimer(line((0, 1), (0, 9))).total_s == 0
    with pytest.raises(ValueError):
        RouteTimer([])
    with pytest.raises(ValueError):
        RouteTimer(flat(), pace_factor=0)
    with pytest.raises(ValueError):
        RouteTimer(flat()).time_at(math.nan)


def samples(timer: RouteTimer, factor: float, pause_at: int | None = None):
    result, extra = [], 0.0
    for dist in range(0, 5001, 100):
        if dist == pause_at:
            extra = 3600.0
        result.append((dist, timer.time_at(dist) * factor + extra))
    return result


def test_calibration_recovers_pace_despite_a_long_break():
    timer = RouteTimer(flat())
    assert calibrate_pace(samples(timer, 1.3, pause_at=2000), timer) == pytest.approx(1.3)


def test_calibration_is_relative_to_the_current_factor_and_bounded():
    timer = RouteTimer(flat(), pace_factor=1.2)
    assert calibrate_pace(samples(timer, 1.1), timer) == pytest.approx(1.32)
    assert calibrate_pace(samples(timer, 50), timer) == 2.0
    assert calibrate_pace(samples(timer, 0.01), timer) == 0.5


def test_calibration_without_evidence_keeps_current_factor():
    timer = RouteTimer(flat(), pace_factor=1.2)
    assert calibrate_pace([], timer) == 1.2
    assert calibrate_pace(samples(timer, 2)[:3], timer) == 1.2
