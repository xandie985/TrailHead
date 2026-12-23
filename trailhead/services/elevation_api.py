"""Terrain elevation from the Open-Meteo elevation API (Copernicus DEM, about 90 m).

Open-Meteo data is CC BY 4.0 and needs attribution wherever it is shown.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import requests

from trailhead import config
from trailhead.services.overpass import ServiceUnavailable
from trailhead.services.throttle import TokenBucket

ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
BATCH_SIZE = 100
TIMEOUT_S = 10
_budget = TokenBucket(capacity=60, refill_s=2)


def fetch_elevations(coords: Sequence[tuple[float, float]]) -> list[float]:
    """Metres above sea level for each (lat, lon). All or nothing: never a partial guess."""
    elevations: list[float] = []
    for start in range(0, len(coords), BATCH_SIZE):
        elevations.extend(_fetch_batch(coords[start : start + BATCH_SIZE]))
    return elevations


def _fetch_batch(batch: Sequence[tuple[float, float]]) -> list[float]:
    params = {
        "latitude": ",".join(f"{lat:.6f}" for lat, _ in batch),
        "longitude": ",".join(f"{lon:.6f}" for _, lon in batch),
    }
    if not _budget.take():
        raise ServiceUnavailable("too many elevation lookups at the moment")
    try:
        response = requests.get(
            ELEVATION_URL,
            params=params,
            headers={"User-Agent": config.USER_AGENT},
            timeout=TIMEOUT_S,
        )
        response.raise_for_status()
        values = response.json()["elevation"]
        result = [float(v) for v in values]
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        # The exception text holds the request URL, i.e. the user's track: keep it out of logs.
        reason = type(exc).__name__
        raise ServiceUnavailable(f"elevation request failed ({reason})") from exc
    if len(result) != len(batch) or not all(math.isfinite(v) for v in result):
        raise ServiceUnavailable("elevation response was incomplete")
    return result
