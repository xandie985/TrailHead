"""On-trail state for one hiker: turns position fixes into HUD updates and spoken cues.

The simulator and the live GPS path share this class, so what the demo shows is the
same code that runs on a real fix.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field, replace
from typing import ClassVar

import numpy as np

from trailhead import config
from trailhead.core.geo import LocalProjection, bearing_deg
from trailhead.core.hud import HudState, compute_hud
from trailhead.core.matching import RouteMatcher
from trailhead.core.models import Route, TrackPoint
from trailhead.core.offroute import (
    UNUSABLE_ACCURACY_FACTOR,
    OffRouteDetector,
    OffRouteState,
    ReturnGuidance,
    return_guidance,
)
from trailhead.core.timing import RouteTimer, TimeModel, calibrate_pace

# Announce water once it is this close ahead.
WATER_CUE_M = 300.0
# Pace is learned from one sample per interval, over the most recent samples.
PACE_SAMPLE_S = 10.0
PACE_SAMPLES = 720
# Clocks jitter: a smaller step back in time than this is not a restart.
CLOCK_JITTER_S = 60.0
# Below this quality a fix says nothing about which part of the route the hiker is on.
UNUSABLE_ACCURACY_M = UNUSABLE_ACCURACY_FACTOR * config.OFF_ROUTE_ENTER_M


@dataclass(frozen=True, slots=True)
class Cue:
    """A spoken message. Each id is spoken once."""

    id: int
    text: str


@dataclass(frozen=True, slots=True)
class NavUpdate:
    lat: float
    lon: float
    ele: float | None
    accuracy_m: float | None
    hud: HudState
    off_route: OffRouteState
    guidance: ReturnGuidance | None
    cue: Cue | None
    pace_factor: float
    """Observed pace against the time model; the arrival times in `hud` already use it."""


@dataclass
class Navigator:
    route: Route
    model: TimeModel = "tobler"
    pace_factor: float = 1.0
    matcher: RouteMatcher = field(init=False, repr=False)
    timer: RouteTimer = field(init=False, repr=False)
    last: NavUpdate | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.matcher = RouteMatcher(self.route.points)
        self.timer = RouteTimer(self.route.points, model=self.model, pace_factor=self.pace_factor)
        self.reset()

    def reset(self) -> None:
        self.last = None
        self._detector = OffRouteDetector(
            enter_m=config.OFF_ROUTE_ENTER_M,
            exit_m=config.OFF_ROUTE_EXIT_M,
            dwell_s=config.OFF_ROUTE_DWELL_S,
        )
        self._pace_samples: deque[tuple[float, float]] = deque(maxlen=PACE_SAMPLES)
        self._last_t_s = -math.inf
        self._cue_id = 0
        self._announced: set[str] = set()

    def update(
        self,
        t_s: float,
        lat: float,
        lon: float,
        *,
        ele: float | None = None,
        accuracy_m: float | None = None,
        heading_deg: float | None = None,
    ) -> NavUpdate:
        if t_s < self._last_t_s - CLOCK_JITTER_S:
            self.reset()
        self._last_t_s = t_s = max(t_s, self._last_t_s)
        if self.last and accuracy_m is not None and accuracy_m > UNUSABLE_ACCURACY_M:
            # Show where the fix is, but keep the progress: one bad fix must not move the hiker
            # to another leg of the route.
            self.last = replace(
                self.last,
                lat=lat,
                lon=lon,
                accuracy_m=accuracy_m,
                off_route=replace(self.last.off_route, changed=False),
                cue=None,
            )
            return self.last
        hud = compute_hud(
            self.route,
            self.matcher,
            self.timer,
            lat,
            lon,
            ele=ele,
            prev_dist_m=self.last.hud.dist_m if self.last else None,
            accuracy_m=accuracy_m,
            heading_deg=heading_deg,
        )
        off = self._detector.update(t_s, hud.offset_m, accuracy_m)
        guidance = return_guidance(lat, lon, hud.match) if off.status == "off_route" else None
        pace = self._observe_pace(t_s, hud.dist_m, off)
        self.last = NavUpdate(
            lat=lat,
            lon=lon,
            ele=ele,
            accuracy_m=accuracy_m,
            hud=_at_pace(hud, pace / self.timer.pace_factor),
            off_route=off,
            guidance=guidance,
            cue=self._cue(hud, off, guidance),
            pace_factor=pace,
        )
        return self.last

    def _observe_pace(self, t_s: float, dist_m: float, off: OffRouteState) -> float:
        samples = self._pace_samples
        if off.status == "on_route" and (not samples or t_s - samples[-1][1] >= PACE_SAMPLE_S):
            samples.append((dist_m, t_s))
        return calibrate_pace(list(samples), self.timer)

    def _cue(
        self, hud: HudState, off: OffRouteState, guidance: ReturnGuidance | None
    ) -> Cue | None:
        """At most one cue per update, most urgent first."""
        text = None
        if off.changed and guidance:
            text = (
                f"You are off the route. It is {guidance.distance_m:.0f} metres "
                f"to the {_spoken_compass(guidance.compass)}."
            )
        elif off.changed and off.status == "on_route" and "off" in self._announced:
            text = "You are back on the route."
        elif off.status != "on_route":
            text = None
        elif hud.at_checkpoint and self._first(f"cp:{hud.at_checkpoint.dist_m:.0f}"):
            text = f"{hud.at_checkpoint.name}."
            if hud.ele_m is not None:
                text += f" Altitude {hud.ele_m:.0f} metres."
        elif (
            hud.next_water
            and hud.next_water_m is not None
            and hud.next_water_m <= WATER_CUE_M
            and self._first(f"water:{hud.next_water.id}:{hud.next_water_dist_m:.0f}")
        ):
            text = f"Water in {hud.next_water_m:.0f} metres."
        if off.status == "off_route":
            self._announced.add("off")
        if text is None:
            return None
        self._cue_id += 1
        return Cue(self._cue_id, text)

    def _first(self, key: str) -> bool:
        if key in self._announced:
            return False
        self._announced.add(key)
        return True


@dataclass
class SimulatedHiker:
    """Walks the route at the pace the time model predicts, with an optional wrong turn."""

    navigator: Navigator
    t_s: float = 0.0
    detour_start_m: float | None = None
    detour_bearing_deg: float = 0.0

    DETOUR_LENGTH_M: ClassVar[float] = 400.0
    DETOUR_OFFSET_M: ClassVar[float] = 120.0
    FIX_INTERVAL_S: ClassVar[float] = 5.0

    @property
    def dist_m(self) -> float:
        return self._dist_at(self.t_s)

    @property
    def finished(self) -> bool:
        return self.t_s >= self.navigator.timer.total_s

    def start_detour(self) -> None:
        """Leave in the direction that ends up furthest from the route.

        One steady direction: an offset beside the trail would swing with each of its bends.
        """
        self.detour_start_m = self.dist_m
        points = self.navigator.route.points
        middle = self._point_at(self.dist_m + self.DETOUR_LENGTH_M / 2)
        plane = LocalProjection(middle.lat, middle.lon)
        xs, ys = np.array([plane.to_xy(p.lat, p.lon) for p in points]).T

        def clearance(bearing: float) -> float:
            x, y = _offset_xy(self.DETOUR_OFFSET_M, bearing)
            return float(np.hypot(xs - x, ys - y).min())

        self.detour_bearing_deg = max(range(0, 360, 15), key=clearance)

    def step(self, dt_s: float) -> NavUpdate:
        """Advance by dt_s of trail time and return the last navigation update.

        Fixes are fed at a realistic rate however fast the playback is: alerts depend on time
        spent off the route, which a single large jump would skip.
        """
        cue = None
        fixes = max(1, math.ceil(dt_s / self.FIX_INTERVAL_S))
        for _ in range(fixes):
            self.t_s = min(self.t_s + dt_s / fixes, self.navigator.timer.total_s)
            lat, lon, ele, heading = self._position(self.dist_m)
            update = self.navigator.update(self.t_s, lat, lon, ele=ele, heading_deg=heading)
            cue = update.cue or cue
            if self.finished:
                break
        return replace(update, cue=cue)

    def _dist_at(self, t_s: float) -> float:
        timer = self.navigator.timer
        return float(np.interp(t_s, timer.cumulative_s, timer.dist_m))

    def _point_at(self, dist_m: float) -> TrackPoint:
        points = self.navigator.route.points
        index = int(np.searchsorted(self.navigator.timer.dist_m, dist_m))
        return points[min(max(index, 1), len(points) - 1)]

    def _position(self, dist_m: float) -> tuple[float, float, float | None, float]:
        points = self.navigator.route.points
        index = int(np.searchsorted(self.navigator.timer.dist_m, dist_m))
        index = min(max(index, 1), len(points) - 1)
        a, b = points[index - 1], points[index]
        span = b.dist_m - a.dist_m
        f = (dist_m - a.dist_m) / span if span > 0 else 0.0
        lat = a.lat + f * (b.lat - a.lat)
        lon = a.lon + f * (b.lon - a.lon)
        heading = bearing_deg(a.lat, a.lon, b.lat, b.lon)
        offset = self._detour_offset(dist_m)
        if offset:
            x, y = _offset_xy(offset, self.detour_bearing_deg)
            lat, lon = LocalProjection(lat, lon).to_latlon(x, y)
        ele = a.ele + f * (b.ele - a.ele) if self.navigator.route.has_elevation else None
        return lat, lon, ele, heading

    def _detour_offset(self, dist_m: float) -> float:
        if self.detour_start_m is None:
            return 0.0
        along = dist_m - self.detour_start_m
        if not 0 <= along <= self.DETOUR_LENGTH_M:
            if along > self.DETOUR_LENGTH_M:
                self.detour_start_m = None
            return 0.0
        return self.DETOUR_OFFSET_M * math.sin(math.pi * along / self.DETOUR_LENGTH_M)


def _offset_xy(distance_m: float, bearing_deg: float) -> tuple[float, float]:
    angle = math.radians(bearing_deg)
    return distance_m * math.sin(angle), distance_m * math.cos(angle)


def _at_pace(hud: HudState, scale: float) -> HudState:
    checkpoint = hud.eta_checkpoint_s
    return replace(
        hud,
        eta_checkpoint_s=None if checkpoint is None else checkpoint * scale,
        eta_finish_s=hud.eta_finish_s * scale,
    )


_COMPASS_WORDS = {"N": "north", "E": "east", "S": "south", "W": "west"}


def _spoken_compass(point: str) -> str:
    return " ".join(_COMPASS_WORDS[letter] for letter in point)
