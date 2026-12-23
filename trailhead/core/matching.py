"""Match a position to a route, resolving loops, out-and-backs and self-crossings.

Every fix is projected on every route segment (not the nearest vertex). The choice between
candidates borrows the two-term cost of hidden-Markov map matching, Newson & Krumm (2009): a
Gaussian emission cost on the distance to the segment and an exponential transition cost.

Deviations from the paper: there is no Viterbi decoding over a whole trace, only a greedy step
from the previous along-route distance; the transition cost penalises along-route jumps (we do
not receive the previous raw fix), penalises going backwards more than forwards, and is capped so
that a clearly better position can still win after a signal gap or shortcut. An optional heading
term separates legs walked in opposite directions.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from trailhead.core.geo import LocalProjection
from trailhead.core.models import TrackPoint

DEFAULT_SIGMA_M = 10.0
MIN_SIGMA_M = 5.0
MAX_SIGMA_M = 100.0
TRANSITION_BETA_M = 30.0
# Strong asymmetry: with a mild one, the matcher can slide back down the outbound leg after an
# out-and-back turnaround and never recover.
BACKWARD_FACTOR = 8.0
TRANSITION_CAP = 12.0
HEADING_WEIGHT = 4.0
# Candidates within this cost of each other cannot be told apart by position.
AMBIGUITY_COST = 2.0
# Near-equal candidates further apart than this along the route are separate passes.
PASS_GAP_M = 50.0
# A place counts as passed again where the route comes this much further away than at its nearest.
PASS_SLACK_M = 30.0


@dataclass
class RouteMatch:
    """A position projected on the route."""

    dist_m: float
    """Distance along the route."""
    offset_m: float
    """Distance from the queried position to the route."""
    lat: float
    lon: float
    ele: float
    segment_index: int
    ambiguous: bool
    """Another pass of the route is about as close to the position."""


class RouteMatcher:
    """Precomputes segment geometry once; each query is a vectorised pass over all segments."""

    def __init__(self, points: Sequence[TrackPoint]) -> None:
        if not points:
            raise ValueError("a route needs at least one point")
        lat = np.array([p.lat for p in points], dtype=float)
        lon = np.array([p.lon for p in points], dtype=float)
        ele = np.array([p.ele for p in points], dtype=float)
        dist = np.array([p.dist_m for p in points], dtype=float)
        if not (np.isfinite(lat).all() and np.isfinite(lon).all() and np.isfinite(dist).all()):
            raise ValueError("route coordinates and distances must be finite")
        if len(points) == 1:
            lat, lon, ele, dist = (np.repeat(v, 2) for v in (lat, lon, ele, dist))

        self._projection = LocalProjection(float(lat.mean()), float(lon[0]))
        x, y = self._projection.to_xy(lat, lon)
        self._ax, self._ay = x[:-1], y[:-1]
        self._dx, self._dy = np.diff(x), np.diff(y)
        length_sq = self._dx**2 + self._dy**2
        self._has_length = length_sq > 0
        self._inv_length_sq = np.where(self._has_length, 1.0 / np.maximum(length_sq, 1e-12), 0.0)
        self._bearing = np.arctan2(self._dx, self._dy)
        self._dist, self._ddist = dist[:-1], np.diff(dist)
        self._ele, self._dele = ele[:-1], np.diff(ele)

    def match(
        self,
        lat: float,
        lon: float,
        *,
        prev_dist_m: float | None = None,
        heading_deg: float | None = None,
        accuracy_m: float | None = None,
    ) -> RouteMatch:
        """Best match for a position.

        prev_dist_m is the dist_m of the previous match; without it the earliest of equally good
        passes wins, so the start of a loop is 0 and not the full length. Pass heading_deg only
        when moving, a stationary GPS heading is noise.
        """
        if not (math.isfinite(lat) and math.isfinite(lon)):
            raise ValueError("position must be finite")
        if prev_dist_m is not None and not math.isfinite(prev_dist_m):
            raise ValueError("prev_dist_m must be finite or None")

        t, offset, along = self._project(lat, lon)
        cost = 0.5 * (offset / _sigma_m(accuracy_m)) ** 2
        if heading_deg is not None and math.isfinite(heading_deg):
            turn = 1.0 - np.cos(self._bearing - math.radians(heading_deg))
            cost += 0.5 * HEADING_WEIGHT * np.where(self._has_length, turn, 1.0)

        if prev_dist_m is None:
            near = np.flatnonzero(cost <= cost.min() + AMBIGUITY_COST)
            first_pass = _passes(near, along)[0]
            best = int(first_pass[np.argmin(cost[first_pass])])
        else:
            best = int(np.argmin(cost + _transition_cost(along - prev_dist_m)))

        rivals = np.flatnonzero(offset <= self._rival_offset(offset[best], accuracy_m))
        ambiguous = any(
            np.min(np.abs(along[group] - along[best])) > PASS_GAP_M
            for group in _passes(rivals, along)
        )
        match_lat, match_lon = self._projection.to_latlon(
            self._ax[best] + t[best] * self._dx[best], self._ay[best] + t[best] * self._dy[best]
        )
        return RouteMatch(
            dist_m=float(along[best]),
            offset_m=float(offset[best]),
            lat=float(match_lat),
            lon=float(match_lon),
            ele=float(self._ele[best] + t[best] * self._dele[best]),
            segment_index=best,
            ambiguous=ambiguous,
        )

    def passes(self, lat: float, lon: float) -> tuple[float, ...]:
        """Distances along the route at which it goes by a fixed place, in order."""
        _, offset, along = self._project(lat, lon)
        near = np.flatnonzero(offset <= offset.min() + PASS_SLACK_M)
        # Neighbouring segments are one pass however long they are.
        breaks = np.flatnonzero((np.diff(near) > 1) & (np.diff(along[near]) > PASS_GAP_M)) + 1
        groups = np.split(near, breaks)
        return tuple(float(along[group[np.argmin(offset[group])]]) for group in groups)

    def _project(self, lat: float, lon: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Per segment: position on it (0 to 1), offset from it, and distance along the route."""
        qx, qy = self._projection.to_xy(lat, lon)
        rx, ry = qx - self._ax, qy - self._ay
        t = np.clip((rx * self._dx + ry * self._dy) * self._inv_length_sq, 0.0, 1.0)
        offset = np.hypot(rx - t * self._dx, ry - t * self._dy)
        return t, offset, self._dist + t * self._ddist

    @staticmethod
    def _rival_offset(best_offset: float, accuracy_m: float | None) -> float:
        """Largest offset whose emission cost is within AMBIGUITY_COST of the chosen one."""
        sigma = _sigma_m(accuracy_m)
        return math.sqrt(best_offset**2 + 2 * AMBIGUITY_COST * sigma**2)


def _sigma_m(accuracy_m: float | None) -> float:
    if accuracy_m is None or not math.isfinite(accuracy_m):
        return DEFAULT_SIGMA_M
    return min(max(accuracy_m, MIN_SIGMA_M), MAX_SIGMA_M)


def _transition_cost(delta_m: np.ndarray) -> np.ndarray:
    penalised = np.where(delta_m >= 0, delta_m, -BACKWARD_FACTOR * delta_m) / TRANSITION_BETA_M
    # The small uncapped term breaks ties between capped candidates towards the nearer one.
    return np.minimum(penalised, TRANSITION_CAP) + 1e-4 * penalised


def _passes(indices: np.ndarray, along: np.ndarray) -> list[np.ndarray]:
    """Group segment indices (ascending) into contiguous stretches of route."""
    breaks = np.flatnonzero(np.diff(along[indices]) > PASS_GAP_M) + 1
    return np.split(indices, breaks)
