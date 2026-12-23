"""Synthetic GPS error laid over a known path, for the benchmarks and the GPS lab.

The error is time-correlated (AR(1)) plus a white part and outlier spikes, because real GPS error
is not white. It is a model, not recorded error: it can compare methods, not predict how well
they do in the field.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from trailhead.core.filtering import Fix
from trailhead.core.geo import LocalProjection
from trailhead.core.models import TrackPoint

WALK_MPS = 1.2


@dataclass(frozen=True)
class Noise:
    sigma_m: float
    """Per-axis standard deviation of the correlated part."""
    tau_s: float
    white_m: float
    outlier_rate: float


SCENARIOS = {
    "none": Noise(0.0, 60.0, 0.0, 0.0),
    "nominal": Noise(4.0, 60.0, 1.5, 0.01),
    "poor": Noise(10.0, 30.0, 4.0, 0.03),
}


def position_at(route: Sequence[TrackPoint], dist_m: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    along = [p.dist_m for p in route]
    return (
        np.interp(dist_m, along, [p.lat for p in route]),
        np.interp(dist_m, along, [p.lon for p in route]),
    )


def walk_distances(route: Sequence[TrackPoint], dt_s: float, stop_s: float = 0.0) -> np.ndarray:
    """True along-route distance at each tick, optionally resting halfway."""
    length = route[-1].dist_m
    dist = np.append(np.arange(0.0, length, WALK_MPS * dt_s), length)
    half = int(np.searchsorted(dist, length / 2))
    return np.insert(dist, half, np.full(int(stop_s / dt_s), dist[half]))


def noise_xy(rng: np.random.Generator, n: int, dt_s: float, noise: Noise) -> np.ndarray:
    """(n, 2) metres of stationary AR(1) error plus white error."""
    rho = math.exp(-dt_s / noise.tau_s)
    shocks = rng.standard_normal((n, 2)) * noise.sigma_m
    error = shocks.copy()
    for k in range(1, n):
        error[k] = rho * error[k - 1] + math.sqrt(1 - rho**2) * shocks[k]
    return error + rng.standard_normal((n, 2)) * noise.white_m


def noisy_fixes(
    lat: np.ndarray, lon: np.ndarray, dt_s: float, noise: Noise, rng: np.random.Generator
) -> list[Fix]:
    """Corrupt true positions; half of the outlier spikes admit to poor accuracy, half lie."""
    n = len(lat)
    projection = LocalProjection(float(lat[0]), float(lon[0]))
    x, y = projection.to_xy(lat, lon)
    error = noise_xy(rng, n, dt_s, noise)
    spikes = rng.random(n) < noise.outlier_rate
    radius = rng.uniform(40, 150, n) * spikes
    angle = rng.uniform(0, 2 * math.pi, n)
    accuracy = rng.uniform(6, 16, n) * max(1.0, noise.sigma_m / 5)
    honest = spikes & (rng.random(n) < 0.5)
    accuracy[honest] = rng.uniform(60, 150, int(honest.sum()))
    out_lat, out_lon = projection.to_latlon(
        x + error[:, 0] + radius * np.cos(angle), y + error[:, 1] + radius * np.sin(angle)
    )
    return [
        Fix(k * dt_s, float(out_lat[k]), float(out_lon[k]), None, float(accuracy[k]))
        for k in range(n)
    ]
