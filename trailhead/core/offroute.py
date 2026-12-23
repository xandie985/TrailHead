"""Off-route detection with hysteresis, dwell time and allowance for poor GPS accuracy."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from trailhead.config import OFF_ROUTE_DWELL_S, OFF_ROUTE_ENTER_M, OFF_ROUTE_EXIT_M
from trailhead.core.geo import bearing_deg, compass_point, haversine_m
from trailhead.core.matching import RouteMatch

Status = Literal["on_route", "suspect", "off_route"]

# Accuracy up to this is normal; anything worse widens the entry threshold by the excess.
NOMINAL_ACCURACY_M = 10.0
# A fix less accurate than this multiple of enter_m says nothing and is ignored.
UNUSABLE_ACCURACY_FACTOR = 2.0
# Silence longer than this restarts the dwell timer: there was no evidence in between.
MAX_GAP_S = 60.0


@dataclass(frozen=True, slots=True)
class OffRouteState:
    status: Status
    offset_m: float
    since_s: float | None
    """Time the current excursion began, None while on route."""
    changed: bool
    """True when status differs from the previous update."""


@dataclass(frozen=True, slots=True)
class ReturnGuidance:
    """Straight line back to the route; it ignores terrain."""

    distance_m: float
    bearing_deg: float
    compass: str


class OffRouteDetector:
    """on_route -> suspect (beyond enter_m) -> off_route (still beyond after dwell_s).

    Only coming back within exit_m cancels an excursion, so noise around enter_m cannot flap.
    Holds plain values only, so it can be deep-copied into per-visitor UI state.
    """

    def __init__(
        self,
        enter_m: float = OFF_ROUTE_ENTER_M,
        exit_m: float = OFF_ROUTE_EXIT_M,
        dwell_s: float = OFF_ROUTE_DWELL_S,
    ) -> None:
        if not 0 <= exit_m <= enter_m or dwell_s < 0:
            raise ValueError("need 0 <= exit_m <= enter_m and dwell_s >= 0")
        self.enter_m = enter_m
        self.exit_m = exit_m
        self.dwell_s = dwell_s
        self._status: Status = "on_route"
        self._since_s: float | None = None
        self._last_s: float | None = None

    def update(self, t_s: float, offset_m: float, accuracy_m: float | None = None) -> OffRouteState:
        """Feed one matched fix. Times must not go backwards."""
        if not (math.isfinite(t_s) and math.isfinite(offset_m)):
            raise ValueError("t_s and offset_m must be finite")
        if self._last_s is not None and t_s < self._last_s:
            raise ValueError("t_s went backwards")
        previous = self._status
        accuracy = NOMINAL_ACCURACY_M
        if accuracy_m is not None and math.isfinite(accuracy_m):
            accuracy = accuracy_m
        if accuracy <= UNUSABLE_ACCURACY_FACTOR * self.enter_m:
            self._advance(t_s, offset_m, accuracy)
        return OffRouteState(self._status, offset_m, self._since_s, self._status != previous)

    def _advance(self, t_s: float, offset_m: float, accuracy_m: float) -> None:
        gap = self._last_s is not None and t_s - self._last_s > MAX_GAP_S
        self._last_s = t_s
        beyond = offset_m > self.enter_m + max(0.0, accuracy_m - NOMINAL_ACCURACY_M)
        if offset_m <= self.exit_m:
            self._status, self._since_s = "on_route", None
            return
        if self._status == "off_route":
            return
        if self._status == "suspect" and gap:
            self._status, self._since_s = "on_route", None
        if beyond:
            if self._status == "on_route":
                self._status, self._since_s = "suspect", t_s
            if t_s - self._since_s >= self.dwell_s:
                self._status = "off_route"


def return_guidance(lat: float, lon: float, match: RouteMatch) -> ReturnGuidance:
    """Direction from the current position to the matched point on the route."""
    bearing = bearing_deg(lat, lon, match.lat, match.lon)
    return ReturnGuidance(
        distance_m=haversine_m(lat, lon, match.lat, match.lon),
        bearing_deg=bearing,
        compass=compass_point(bearing),
    )
