"""Per-visitor waypoints and journal, held in gr.State.

Nothing is global and nothing touches disk, so one visitor of a public demo can never
read or wipe another's notes. The state is lost when the tab closes; to_json() lets
the user keep it.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Literal

from trailhead.core.models import Poi, TrackPoint
from trailhead.services.overpass import clean_name, locate_pois

MAX_WAYPOINTS = 200
MAX_JOURNAL_ENTRIES = 500
MAX_TEXT_CHARS = 2000
MAX_JSON_BYTES = 8 * 1024 * 1024

Origin = Literal["voice", "typed"]


class SessionError(ValueError):
    """Input the store refuses. The message is safe to show to the user."""


@dataclass(frozen=True, slots=True)
class JournalEntry:
    id: str
    created_at: str
    """ISO 8601, UTC."""
    lat: float
    lon: float
    ele: float | None
    dist_m: float | None
    text: str
    origin: Origin


@dataclass
class SessionStore:
    waypoints: list[Poi] = field(default_factory=list)
    journal: list[JournalEntry] = field(default_factory=list)
    next_id: int = 1
    """Only ever grows, so an id is never reused after a deletion."""

    def add_waypoint(self, lat: float, lon: float, poi_type: str, name: str) -> Poi:
        if len(self.waypoints) >= MAX_WAYPOINTS:
            raise SessionError(f"Waypoint limit of {MAX_WAYPOINTS} reached.")
        _check_position(lat, lon)
        kind = clean_name(poi_type, 40) or "waypoint"
        poi = Poi(
            id=self._new_id("user"),
            lat=float(lat),
            lon=float(lon),
            type=kind,
            name=clean_name(name) or "Waypoint",
            source="user",
        )
        self.waypoints.append(poi)
        return poi

    def remove_waypoint(self, waypoint_id: str) -> bool:
        kept = [w for w in self.waypoints if w.id != waypoint_id]
        removed = len(kept) != len(self.waypoints)
        self.waypoints = kept
        return removed

    def clear_waypoints(self) -> None:
        self.waypoints = []

    def waypoint_pois(self, points: Sequence[TrackPoint]) -> tuple[Poi, ...]:
        """The user's waypoints placed along the given route."""
        if not points:
            return tuple(self.waypoints)
        return tuple(locate_pois(points, self.waypoints))

    def add_journal(
        self,
        text: str,
        lat: float,
        lon: float,
        *,
        ele: float | None = None,
        dist_m: float | None = None,
        origin: Origin = "typed",
    ) -> JournalEntry:
        if len(self.journal) >= MAX_JOURNAL_ENTRIES:
            raise SessionError(f"Journal limit of {MAX_JOURNAL_ENTRIES} entries reached.")
        _check_position(lat, lon)
        entry = JournalEntry(
            id=self._new_id("journal"),
            created_at=datetime.now(UTC).isoformat(timespec="seconds"),
            lat=float(lat),
            lon=float(lon),
            ele=_optional_number(ele),
            dist_m=_optional_number(dist_m),
            text=_check_text(text),
            origin=_check_origin(origin),
        )
        self.journal.append(entry)
        return entry

    def clear_journal(self) -> None:
        self.journal = []

    def to_json(self) -> str:
        return json.dumps(
            {
                "next_id": self.next_id,
                "waypoints": [asdict(w) for w in self.waypoints],
                "journal": [asdict(e) for e in self.journal],
            },
            ensure_ascii=False,
            allow_nan=False,
        )

    @classmethod
    def from_json(cls, text: str) -> SessionStore:
        """Rebuild a store, applying the same limits as the add methods."""
        if len(text) > MAX_JSON_BYTES:
            raise SessionError("Session data is too large.")
        try:
            data = json.loads(text)
            if len(data["waypoints"]) > MAX_WAYPOINTS or len(data["journal"]) > MAX_JOURNAL_ENTRIES:
                raise SessionError("Session data holds too many entries.")
            waypoints = [_load_waypoint(w) for w in data["waypoints"]]
            journal = [_load_entry(e) for e in data["journal"]]
            used = [int(x.id.rsplit("-", 1)[1]) for x in (*waypoints, *journal)]
            next_id = max([int(data["next_id"]), *(n + 1 for n in used)])
        except SessionError:
            raise
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
            raise SessionError("Session data is not valid.") from exc
        return cls(waypoints=waypoints, journal=journal, next_id=next_id)

    def _new_id(self, prefix: str) -> str:
        new_id = f"{prefix}-{self.next_id}"
        self.next_id += 1
        return new_id


def _check_position(lat: float, lon: float) -> None:
    if not (math.isfinite(lat) and math.isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180):
        raise SessionError("Position is missing or out of range.")


def _optional_number(value: float | None) -> float | None:
    if value is None:
        return None
    if not math.isfinite(value):
        raise SessionError("Elevation and distance must be finite numbers.")
    return float(value)


def _check_text(text: str) -> str:
    stripped = str(text).strip()
    if not stripped:
        raise SessionError("The note is empty.")
    if len(stripped) > MAX_TEXT_CHARS:
        raise SessionError(f"The note is longer than {MAX_TEXT_CHARS} characters.")
    return stripped


def _check_origin(origin: str) -> Origin:
    if origin not in ("voice", "typed"):
        raise SessionError("Unknown journal origin.")
    return origin


def _load_waypoint(data: dict) -> Poi:
    _check_position(data["lat"], data["lon"])
    return Poi(
        id=str(data["id"]),
        lat=float(data["lat"]),
        lon=float(data["lon"]),
        type=clean_name(data["type"], 40),
        name=clean_name(data["name"]),
        source="user",
    )


def _load_entry(data: dict) -> JournalEntry:
    _check_position(data["lat"], data["lon"])
    return JournalEntry(
        id=str(data["id"]),
        created_at=datetime.fromisoformat(data["created_at"]).isoformat(),
        lat=float(data["lat"]),
        lon=float(data["lon"]),
        ele=_optional_number(data["ele"]),
        dist_m=_optional_number(data["dist_m"]),
        text=_check_text(data["text"]),
        origin=_check_origin(data["origin"]),
    )
