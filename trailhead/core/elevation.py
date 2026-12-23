"""Elevation smoothing, climb/descent totals and slopes, independent of sampling density.

The old pipeline smoothed over a fixed number of points before applying a 2 m step filter, so
the amount of smoothing, and with it the reported climb, changed with how often the GPS logged.
Here the smoothing window is a length of trail, and climb is counted with hysteresis: a whole
rise counts, however small its steps, once a real reversal separates it from the next one.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence

import numpy as np

from trailhead.core.models import TrackPoint

SMOOTHING_WINDOW_M = 50.0
"""Roughly the noise scale of consumer GPS and ~30-90 m elevation models."""
GAIN_THRESHOLD_M = 3.0
"""Smallest reversal that ends a climb or descent."""


def _finite_array(values: Sequence[float], name: str) -> np.ndarray:
    array = np.asarray(values, dtype=float)
    if array.ndim != 1:
        raise ValueError(f"{name} must be one-dimensional")
    if not np.isfinite(array).all():
        raise ValueError(f"{name} contains NaN or infinite values")
    return array


def smooth_elevations(
    dist_m: Sequence[float], ele: Sequence[float], window_m: float = SMOOTHING_WINDOW_M
) -> list[float]:
    """Mean elevation over a `window_m` length of trail centred on each sample.

    The profile is treated as piecewise linear and integrated exactly, so adding collinear
    points does not change the result. The window shrinks symmetrically near both ends, which
    keeps constant slopes exact there too (the end samples themselves are unchanged).
    """
    dist = _finite_array(dist_m, "dist_m")
    elevation = _finite_array(ele, "ele")
    if dist.size != elevation.size:
        raise ValueError("dist_m and ele must have the same length")
    if np.any(np.diff(dist) < 0):
        raise ValueError("dist_m must be non-decreasing")
    if window_m <= 0 or dist.size < 3:
        return elevation.tolist()

    # Duplicate distances (a stationary logger) become one node with their mean elevation.
    nodes, inverse = np.unique(dist, return_inverse=True)
    if nodes.size < 2:
        return elevation.tolist()
    node_ele = np.bincount(inverse, weights=elevation) / np.bincount(inverse)

    widths = np.diff(nodes)
    slopes = np.diff(node_ele) / widths
    area = np.concatenate(([0.0], np.cumsum(widths * (node_ele[:-1] + node_ele[1:]) / 2)))

    def integral(x: np.ndarray) -> np.ndarray:
        i = np.clip(np.searchsorted(nodes, x, side="right") - 1, 0, nodes.size - 2)
        t = x - nodes[i]
        return area[i] + node_ele[i] * t + slopes[i] * t * t / 2

    half = np.minimum(window_m / 2, np.minimum(dist - nodes[0], nodes[-1] - dist))
    inner = half > 1e-9
    result = node_ele[inverse].copy()
    lo, hi = dist[inner] - half[inner], dist[inner] + half[inner]
    result[inner] = (integral(hi) - integral(lo)) / (hi - lo)
    return result.tolist()


def gain_loss(ele: Sequence[float], threshold_m: float = GAIN_THRESHOLD_M) -> tuple[float, float]:
    """Total (ascent, descent) in metres, ignoring reversals smaller than `threshold_m`."""
    values = _finite_array(ele, "ele").tolist()
    gain = loss = 0.0
    if not values:
        return gain, loss

    pivot = low = high = extreme = values[0]
    direction = 0  # +1 climbing, -1 descending, 0 not yet known
    for value in values[1:]:
        if direction == 0:
            low, high = min(low, value), max(high, value)
            if value - low >= threshold_m and value > low:
                direction, pivot, extreme = 1, low, value
            elif high - value >= threshold_m and value < high:
                direction, pivot, extreme = -1, high, value
        elif (value - extreme) * direction >= 0:
            extreme = value
        elif (extreme - value) * direction >= threshold_m:
            if direction > 0:
                gain += extreme - pivot
            else:
                loss += pivot - extreme
            direction, pivot, extreme = -direction, extreme, value

    if direction > 0:
        gain += extreme - pivot
    elif direction < 0:
        loss += pivot - extreme
    return gain, loss


def grades(points: Sequence[TrackPoint]) -> list[float]:
    """Slope (rise over run) of each segment, `len(points) - 1` values.

    Zero-length segments have no defined slope and are reported as 0. Values are raw: smooth
    the elevations first if the source is noisy.
    """
    result = []
    for a, b in itertools.pairwise(points):
        run = b.dist_m - a.dist_m
        result.append((b.ele - a.ele) / run if run > 0 else 0.0)
    return result
