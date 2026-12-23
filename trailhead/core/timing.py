"""Walking-time models and a distance-indexed timer for a route.

Models:

* Naismith (1892): 5 km/h plus 1 hour per 600 m of ascent (the usual metric statement).
* Langmuir corrections to Naismith (*Mountaincraft and Leadership*): on descents of 5 to 12
  degrees subtract 10 minutes per 300 m of height lost; steeper than 12 degrees add 10
  minutes per 300 m lost.
* Tobler (1993): speed = 6 exp(-3.5 |slope + 0.05|) km/h, slope as rise over run; multiply
  by 0.6 off-path.

Deviations: models are applied segment by segment on distance-smoothed elevations, and slopes
steeper than `MAX_ABS_SLOPE` (45 degrees) are clamped, because such values on a walking track
are almost always elevation noise and Tobler's exponential would turn one into hours.
None of the models includes rests or fatigue.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Literal, get_args

import numpy as np

from trailhead.core.elevation import smooth_elevations
from trailhead.core.models import TrackPoint

TimeModel = Literal["naismith", "langmuir", "tobler"]

FLAT_SPEED_MPS = 5.0 / 3.6
ASCENT_S_PER_M = 3600.0 / 600.0
LANGMUIR_S_PER_M = 600.0 / 300.0
OFF_PATH_FACTOR = 0.6
MAX_ABS_SLOPE = 1.0

# Calibration: windows of at least this much predicted walking, at least this many windows.
_WINDOW_S = 120.0
_MIN_WINDOWS = 3
_PACE_BOUNDS = (0.5, 2.0)


def tobler_speed_mps(slope: float, *, off_path: bool = False) -> float:
    """Tobler (1993) walking speed for a slope given as rise over run."""
    if not math.isfinite(slope):
        raise ValueError("slope must be finite")
    slope = max(-MAX_ABS_SLOPE, min(MAX_ABS_SLOPE, slope))
    speed = 6.0 * math.exp(-3.5 * abs(slope + 0.05)) / 3.6
    return speed * OFF_PATH_FACTOR if off_path else speed


def leg_time_s(
    distance_m: float, gain_m: float, loss_m: float, model: TimeModel = "tobler"
) -> float:
    """Time for one leg of roughly constant slope.

    Tobler and Langmuir need a slope, so on a leg with both ascent and descent they use the
    net slope and the mean descent slope respectively; pass single segments for accuracy.
    Gain and loss are each capped at `MAX_ABS_SLOPE * distance_m`, so a zero-length leg
    takes no time.
    """
    if model not in get_args(TimeModel):
        raise ValueError(f"unknown time model: {model!r}")
    for value in (distance_m, gain_m, loss_m):
        if not math.isfinite(value) or value < 0:
            raise ValueError("distance, gain and loss must be finite and non-negative")
    if distance_m == 0:
        return 0.0
    gain = min(gain_m, MAX_ABS_SLOPE * distance_m)
    loss = min(loss_m, MAX_ABS_SLOPE * distance_m)

    if model == "tobler":
        return distance_m / tobler_speed_mps((gain - loss) / distance_m)

    time_s = distance_m / FLAT_SPEED_MPS + gain * ASCENT_S_PER_M
    if model == "langmuir":
        angle = math.degrees(math.atan(loss / distance_m))
        if angle > 12:
            time_s += loss * LANGMUIR_S_PER_M
        elif angle >= 5:
            time_s -= loss * LANGMUIR_S_PER_M
    return time_s


class RouteTimer:
    """Cumulative predicted time along a route.

    `pace_factor` multiplies every time: above 1 is slower than the model.
    """

    def __init__(
        self,
        points: Sequence[TrackPoint],
        model: TimeModel = "tobler",
        pace_factor: float = 1.0,
    ) -> None:
        if not points:
            raise ValueError("cannot time an empty route")
        if not math.isfinite(pace_factor) or pace_factor <= 0:
            raise ValueError("pace_factor must be positive")
        self.model = model
        self.pace_factor = pace_factor
        self.dist_m = np.array([p.dist_m for p in points], dtype=float)
        self.ele_m = np.array(smooth_elevations(self.dist_m, [p.ele for p in points]), dtype=float)
        legs = [
            leg_time_s(run, max(rise, 0.0), max(-rise, 0.0), model) * pace_factor
            for run, rise in zip(
                np.diff(self.dist_m).tolist(), np.diff(self.ele_m).tolist(), strict=True
            )
        ]
        self.cumulative_s = np.concatenate(([0.0], np.cumsum(legs)))

    @property
    def total_s(self) -> float:
        return float(self.cumulative_s[-1])

    def time_at(self, dist_m: float) -> float:
        """Predicted time from the start to `dist_m`, clamped to the route."""
        if math.isnan(dist_m):
            raise ValueError("dist_m is NaN")
        return float(np.interp(dist_m, self.dist_m, self.cumulative_s))

    def eta_s(self, from_m: float, to_m: float) -> float:
        """Time still needed from `from_m` to `to_m`; 0 if the target is already passed."""
        return max(0.0, self.time_at(to_m) - self.time_at(from_m))


def calibrate_pace(observed: Sequence[tuple[float, float]], timer: RouteTimer) -> float:
    """Pace factor that fits the walker, from `(dist_m, t_s)` samples in time order.

    Samples are grouped into windows of about two minutes of predicted walking and the median
    observed/predicted ratio is taken, so a lunch stop or a GPS jump does not dominate. The
    result is bounded to 0.5-2.0. With fewer than three complete windows there is not enough
    evidence and the timer's own factor is returned unchanged.
    """
    ratios = []
    if observed:
        start_dist, start_t = observed[0]
        for dist_m, t_s in observed[1:]:
            predicted = timer.time_at(dist_m) - timer.time_at(start_dist)
            if predicted < 0 or t_s < start_t:
                start_dist, start_t = dist_m, t_s  # walked back or clock reset: restart
            elif predicted >= _WINDOW_S:
                ratios.append((t_s - start_t) / predicted)
                start_dist, start_t = dist_m, t_s
    if len(ratios) < _MIN_WINDOWS:
        return timer.pace_factor
    low, high = _PACE_BOUNDS
    return float(min(high, max(low, float(np.median(ratios)) * timer.pace_factor)))
