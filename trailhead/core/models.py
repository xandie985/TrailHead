"""Shared data types. Units are SI: metres, seconds, degrees for coordinates."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from typing import Any, Literal

PoiSource = Literal["osm", "gpx", "user"]
ElevationSource = Literal["gpx", "open-meteo", "none"]


@dataclass(frozen=True, slots=True)
class TrackPoint:
    lat: float
    lon: float
    ele: float
    dist_m: float
    """Distance along the route from its start."""


@dataclass(frozen=True, slots=True)
class Poi:
    id: str
    lat: float
    lon: float
    type: str
    name: str
    source: PoiSource
    offset_m: float = 0.0
    """Perpendicular distance from the route."""
    dist_m: float = 0.0
    """Distance along the route of the closest point."""
    passes_m: tuple[float, ...] = ()
    """Every place along the route that passes by, if there is more than one: on an
    out-and-back a spring is met twice."""

    @property
    def route_dists_m(self) -> tuple[float, ...]:
        return self.passes_m or (self.dist_m,)


@dataclass(frozen=True, slots=True)
class Checkpoint:
    name: str
    lat: float
    lon: float
    ele: float
    dist_m: float


@dataclass(frozen=True, slots=True)
class RouteStats:
    distance_m: float
    gain_m: float
    loss_m: float
    min_ele_m: float
    max_ele_m: float
    moving_time_s: float


@dataclass(frozen=True, slots=True)
class Route:
    name: str
    points: tuple[TrackPoint, ...]
    checkpoints: tuple[Checkpoint, ...]
    pois: tuple[Poi, ...]
    stats: RouteStats
    elevation_source: ElevationSource = "gpx"
    warnings: tuple[str, ...] = field(default=())
    """Problems the user should know about, e.g. missing elevation data."""

    @property
    def has_elevation(self) -> bool:
        return self.elevation_source != "none"

    def with_pois(self, pois: tuple[Poi, ...]) -> Route:
        return replace(self, pois=tuple(pois))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Route:
        return cls(
            name=data["name"],
            points=tuple(TrackPoint(**p) for p in data["points"]),
            checkpoints=tuple(Checkpoint(**c) for c in data["checkpoints"]),
            pois=tuple(Poi(**{**p, "passes_m": tuple(p["passes_m"])}) for p in data["pois"]),
            stats=RouteStats(**data["stats"]),
            elevation_source=data.get("elevation_source", "gpx"),
            warnings=tuple(data.get("warnings", ())),
        )
