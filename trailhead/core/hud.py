"""Live heads-up state: where the walker is on the route and what comes next."""

from __future__ import annotations

from dataclasses import dataclass

from trailhead.config import HIGH_ALTITUDE_M, PROXIMITY_ALERT_M
from trailhead.core.geo import haversine_m
from trailhead.core.matching import RouteMatch, RouteMatcher
from trailhead.core.models import Checkpoint, Poi, Route
from trailhead.core.taxonomy import WATER_TYPES
from trailhead.core.timing import RouteTimer

AT_CHECKPOINT_M = 50.0
_PASSED_TOLERANCE_M = 10.0
_CHECKPOINT_ALONG_ROUTE_M = 150.0
"""Keeps the start and finish of a loop, which share a location, apart."""


@dataclass(frozen=True, slots=True)
class NearbyPoi:
    poi: Poi
    distance_m: float
    """Straight-line distance from the walker."""


@dataclass(frozen=True, slots=True)
class HudState:
    progress: float
    dist_m: float
    remaining_m: float
    ele_m: float | None
    """None when neither the fix nor the route has elevation."""
    offset_m: float
    match: RouteMatch
    next_checkpoint: Checkpoint | None
    eta_checkpoint_s: float | None
    eta_finish_s: float
    next_water: Poi | None
    next_water_m: float | None
    """Distance along the route to `next_water`."""
    next_water_dist_m: float | None
    """Where that is on the route; tells the two passes of an out-and-back apart."""
    nearby: tuple[NearbyPoi, ...]
    at_checkpoint: Checkpoint | None
    high_altitude: bool


def compute_hud(
    route: Route,
    matcher: RouteMatcher,
    timer: RouteTimer,
    lat: float,
    lon: float,
    *,
    ele: float | None = None,
    prev_dist_m: float | None = None,
    accuracy_m: float | None = None,
    heading_deg: float | None = None,
) -> HudState:
    """HUD for one position fix. Pass the previous `dist_m` so loops resolve correctly."""
    match = matcher.match(
        lat, lon, prev_dist_m=prev_dist_m, heading_deg=heading_deg, accuracy_m=accuracy_m
    )
    length = route.points[-1].dist_m
    dist = min(max(match.dist_m, 0.0), length)
    if ele is None and route.has_elevation:
        ele = match.ele

    upcoming = [c for c in route.checkpoints if c.dist_m > dist + _PASSED_TOLERANCE_M]
    next_checkpoint = min(upcoming, key=lambda c: c.dist_m, default=None)

    water = [
        (d, p)
        for p in route.pois
        if p.type in WATER_TYPES
        for d in p.route_dists_m
        if d >= dist - _PASSED_TOLERANCE_M
    ]
    water_dist, next_water = min(
        water, key=lambda item: (item[0], item[1].offset_m), default=(None, None)
    )

    nearby = sorted(
        (
            NearbyPoi(p, d)
            for p in route.pois
            if (d := haversine_m(lat, lon, p.lat, p.lon)) <= PROXIMITY_ALERT_M
        ),
        key=lambda n: n.distance_m,
    )

    here = [
        c
        for c in route.checkpoints
        if abs(c.dist_m - dist) <= _CHECKPOINT_ALONG_ROUTE_M
        and haversine_m(lat, lon, c.lat, c.lon) <= AT_CHECKPOINT_M
    ]

    return HudState(
        progress=dist / length if length > 0 else 0.0,
        dist_m=dist,
        remaining_m=length - dist,
        ele_m=ele,
        offset_m=match.offset_m,
        match=match,
        next_checkpoint=next_checkpoint,
        eta_checkpoint_s=(timer.eta_s(dist, next_checkpoint.dist_m) if next_checkpoint else None),
        eta_finish_s=timer.eta_s(dist, length),
        next_water=next_water,
        next_water_m=None if water_dist is None else max(0.0, water_dist - dist),
        next_water_dist_m=water_dist,
        nearby=tuple(nearby),
        at_checkpoint=min(here, key=lambda c: abs(c.dist_m - dist), default=None),
        high_altitude=ele is not None and ele >= HIGH_ALTITUDE_M,
    )
