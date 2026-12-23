"""Polyline simplification, Douglas & Peucker (1973), iterative so long tracks cannot overflow.

Deviation from the paper: distances are measured to the chord segment rather than the infinite
line, so out-and-back tracks keep their turnaround.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from trailhead.core.filtering import Fix
from trailhead.core.geo import LocalProjection
from trailhead.core.models import TrackPoint


def douglas_peucker(points: Sequence[TrackPoint | Fix], tolerance_m: float) -> list[int]:
    """Ascending indices of the points to keep; dropped points lie within tolerance_m."""
    if not (math.isfinite(tolerance_m) and tolerance_m >= 0):
        raise ValueError("tolerance_m must be a finite number >= 0")
    n = len(points)
    if n <= 2:
        return list(range(n))
    lat = np.array([p.lat for p in points], dtype=float)
    lon = np.array([p.lon for p in points], dtype=float)
    if not (np.isfinite(lat).all() and np.isfinite(lon).all()):
        raise ValueError("coordinates must be finite")
    x, y = LocalProjection(float(lat.mean()), float(lon[0])).to_xy(lat, lon)

    keep = np.zeros(n, dtype=bool)
    keep[0] = keep[-1] = True
    spans = [(0, n - 1)]
    while spans:
        first, last = spans.pop()
        if last - first < 2:
            continue
        dx, dy = x[last] - x[first], y[last] - y[first]
        rx, ry = x[first + 1 : last] - x[first], y[first + 1 : last] - y[first]
        length_sq = dx * dx + dy * dy
        t = np.clip((rx * dx + ry * dy) / length_sq, 0.0, 1.0) if length_sq > 0 else 0.0
        distance = np.hypot(rx - t * dx, ry - t * dy)
        worst = int(np.argmax(distance))
        if distance[worst] > tolerance_m:
            split = first + 1 + worst
            keep[split] = True
            spans += [(first, split), (split, last)]
    return np.flatnonzero(keep).tolist()
