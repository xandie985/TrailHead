"""Clean a noisy GPS trace before measuring distance.

Pipeline: accuracy gate, speed gate, innovation (Mahalanobis) gate, constant-velocity Kalman
filter, Kalman (1960), optional backward smoother, Rauch, Tung & Striebel (1965), then a
stationary clamp.

Limits: the filter assumes white measurement noise, while real GPS error is correlated in time.
It removes jitter and spikes but cannot remove slow drift.
"""

from __future__ import annotations

import itertools
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np

from trailhead.core.geo import LocalProjection, haversine_m

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Fix:
    t_s: float
    lat: float
    lon: float
    ele: float | None = None
    accuracy_m: float | None = None
    """Reported horizontal accuracy radius, None if the device gave none."""


@dataclass(frozen=True, slots=True)
class FilterConfig:
    max_accuracy_m: float = 50.0
    default_accuracy_m: float = 10.0
    accuracy_to_sigma: float = 0.5
    """Per-axis standard deviation as a fraction of the reported accuracy radius."""
    min_sigma_m: float = 3.0
    max_speed_mps: float = 6.0
    """Faster than any hiker or most trail runners."""
    gate_chi2: float = 13.8
    """99.9th percentile of chi-square with 2 degrees of freedom."""
    accel_std_mps2: float = 0.2
    """Process noise: how quickly a walker changes velocity."""
    max_rejects: int = 5
    """After this many spikes in a row, believe the receiver and start afresh."""
    max_gap_s: float = 60.0
    stop_radius_m: float = 8.0
    stop_min_s: float = 45.0
    """A stop is at least this long within stop_radius_m of its centre."""


@dataclass(frozen=True, slots=True)
class FilterResult:
    points: list[Fix]
    rejected: list[tuple[int, str]]
    """(input index, reason): "invalid", "time", "accuracy", "speed" or "innovation"."""
    raw_distance_m: float
    filtered_distance_m: float


def track_distance_m(fixes: Sequence[Fix]) -> float:
    """Sum of great-circle steps between consecutive fixes."""
    return sum(haversine_m(a.lat, a.lon, b.lat, b.lon) for a, b in itertools.pairwise(fixes))


class _Track:
    """Forward Kalman pass over one gap-free run of fixes.

    State rows are position and velocity, columns are x and y. The measurement noise is isotropic,
    so both axes share one 2x2 covariance.
    """

    def __init__(self, index: int, t_s: float, z: np.ndarray, var: float) -> None:
        self.indices = [index]
        self.times = [t_s]
        self.last_z = z
        self.states = [np.vstack([z, np.zeros(2)])]
        self.covs = [np.diag([var, 4.0])]
        self.predicted: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []

    def predict(self, t_s: float, accel_std: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        dt = t_s - self.times[-1]
        f = np.array([[1.0, dt], [0.0, 1.0]])
        q = accel_std**2 * np.array([[dt**3 / 3, dt**2 / 2], [dt**2 / 2, dt]])
        return f @ self.states[-1], f @ self.covs[-1] @ f.T + q, f

    def update(
        self,
        index: int,
        t_s: float,
        z: np.ndarray,
        var: float,
        prediction: tuple[np.ndarray, np.ndarray, np.ndarray],
    ) -> None:
        state, cov, _ = prediction
        gain = cov[:, 0] / (cov[0, 0] + var)
        self.indices.append(index)
        self.times.append(t_s)
        self.last_z = z
        self.predicted.append(prediction)
        self.states.append(state + np.outer(gain, z - state[0]))
        self.covs.append(cov - np.outer(gain, cov[0]))

    def positions(self, smooth: bool) -> np.ndarray:
        states = list(self.states)
        if smooth:
            for k in range(len(states) - 2, -1, -1):
                state_next, cov_next, f = self.predicted[k]
                back_gain = self.covs[k] @ f.T @ np.linalg.inv(cov_next)
                states[k] = self.states[k] + back_gain @ (states[k + 1] - state_next)
        return np.array([s[0] for s in states])


def filter_track(
    fixes: Sequence[Fix], config: FilterConfig | None = None, smooth: bool = True
) -> FilterResult:
    """Reject bad fixes and estimate positions for the rest.

    smooth=True uses future fixes (post-hike statistics); smooth=False is causal (live display),
    except for the stationary clamp, which looks at the whole stop.
    """
    config = config or FilterConfig()
    finite = [f for f in fixes if _is_finite(f)]
    raw_distance = track_distance_m(finite)
    if not finite:
        rejected = [(i, "invalid") for i in range(len(fixes))]
        return FilterResult([], rejected, raw_distance, 0.0)
    projection = LocalProjection(finite[0].lat, finite[0].lon)

    tracks, rejected = _forward_pass(fixes, projection, config)
    points: list[Fix] = []
    for track in tracks:
        xy = _clamp_stops(np.array(track.times), track.positions(smooth), config)
        for index, (x, y) in zip(track.indices, xy, strict=True):
            lat, lon = projection.to_latlon(float(x), float(y))
            points.append(replace(fixes[index], lat=lat, lon=lon))
    if rejected:
        logger.debug("rejected %d of %d fixes", len(rejected), len(fixes))
    return FilterResult(points, sorted(rejected), raw_distance, track_distance_m(points))


def _is_finite(fix: Fix) -> bool:
    return all(math.isfinite(v) for v in (fix.t_s, fix.lat, fix.lon))


def _forward_pass(
    fixes: Sequence[Fix], projection: LocalProjection, config: FilterConfig
) -> tuple[list[_Track], list[tuple[int, str]]]:
    tracks: list[_Track] = []
    rejected: list[tuple[int, str]] = []
    spikes = 0
    for index, fix in enumerate(fixes):
        if not _is_finite(fix):
            rejected.append((index, "invalid"))
            continue
        accuracy = fix.accuracy_m
        if accuracy is None or not math.isfinite(accuracy):
            accuracy = config.default_accuracy_m
        if accuracy > config.max_accuracy_m:
            rejected.append((index, "accuracy"))
            continue
        var = max(accuracy * config.accuracy_to_sigma, config.min_sigma_m) ** 2
        z = np.array(projection.to_xy(fix.lat, fix.lon))
        track = tracks[-1] if tracks else None
        if track is not None and fix.t_s <= track.times[-1]:
            rejected.append((index, "time"))
            continue
        if track is None or fix.t_s - track.times[-1] > config.max_gap_s:
            tracks.append(_Track(index, fix.t_s, z, var))
            spikes = 0
            continue

        prediction = track.predict(fix.t_s, config.accel_std_mps2)
        reason = _gate(track, fix.t_s, z, var, prediction, config)
        if reason is None:
            track.update(index, fix.t_s, z, var, prediction)
            spikes = 0
        elif spikes < config.max_rejects:
            rejected.append((index, reason))
            spikes += 1
        else:
            # The receiver insists. A lone first fix that everything disagrees with was the spike.
            if len(track.indices) == 1:
                rejected.append((track.indices[0], reason))
                tracks.pop()
            tracks.append(_Track(index, fix.t_s, z, var))
            spikes = 0
    return tracks, rejected


def _gate(
    track: _Track,
    t_s: float,
    z: np.ndarray,
    var: float,
    prediction: tuple[np.ndarray, np.ndarray, np.ndarray],
    config: FilterConfig,
) -> str | None:
    # Speed allows for measurement noise, so jitter at 1 Hz is not mistaken for sprinting.
    jump = float(np.hypot(*(z - track.last_z))) - 2 * math.sqrt(var)
    if jump / (t_s - track.times[-1]) > config.max_speed_mps:
        return "speed"
    state, cov, _ = prediction
    innovation = z - state[0]
    if float(innovation @ innovation) / (cov[0, 0] + var) > config.gate_chi2:
        return "innovation"
    return None


def _clamp_stops(times: np.ndarray, xy: np.ndarray, config: FilterConfig) -> np.ndarray:
    """Collapse each stop to its centre so a resting hiker does not accumulate distance."""
    out = xy.copy()
    start = 0
    while start < len(xy):
        total = xy[start].copy()
        end = start + 1
        while end < len(xy) and math.dist(xy[end], total / (end - start)) <= config.stop_radius_m:
            total += xy[end]
            end += 1
        if times[end - 1] - times[start] >= config.stop_min_s:
            out[start:end] = total / (end - start)
            start = end
        else:
            start += 1
    return out
