"""Synthetic route payload in the shape map.js expects (no real trail data)."""

from __future__ import annotations

import math
from typing import Any

CENTRE = (46.0700, 11.1200)
BBOX = (11.05, 46.02, 11.19, 46.12)


def _loop(n: int = 120) -> list[list[float]]:
    points = []
    for i in range(n):
        a = 2 * math.pi * i / (n - 1)
        r = 0.018 + 0.004 * math.sin(3 * a)
        lat = CENTRE[0] + r * math.sin(a)
        lon = CENTRE[1] + 1.4 * r * math.cos(a)
        points.append(
            [round(lat, 6), round(lon, 6), 600 + 300 * math.sin(a), 13900.0 * i / (n - 1)]
        )
    return points


def route_payload(name: str = "Sample loop", basemap: dict[str, Any] | None = None) -> dict:
    points = _loop()
    kinds = [
        ("drinking_water", "Drinking water", "W", "#38bdf8", "osm"),
        ("alpine_hut", "Alpine hut", "H", "#047857", "gpx"),
        ("viewpoint", "Viewpoint", "V", "#a855f7", "osm"),
        ("waypoint", "Waypoint", "*", "#fbbf24", "user"),
    ]
    pois = [
        {
            "id": f"poi-{i}",
            "lat": points[15 + 27 * i][0] + 0.0008,
            "lon": points[15 + 27 * i][1],
            "type": kind,
            "name": f"{label} {i + 1}",
            "offset_m": 89.0,
            "source": source,
            "icon": icon,
            "color": color,
            "label": label,
        }
        for i, (kind, label, icon, color, source) in enumerate(kinds)
    ]
    checkpoints = [
        {"name": n, "lat": points[i][0], "lon": points[i][1], "ele": points[i][2], "dist_m": d}
        for n, i, d in (("Start", 0, 0.0), ("CP 1", 40, 4600.0), ("Finish", 119, 13900.0))
    ]
    stages = [
        {
            "index": i,
            "color": color,
            "latlngs": [p[:2] for p in points[a : b + 1]],
            "label": f"Stage {i + 1}",
            "start_m": points[a][3],
            "end_m": points[b][3],
        }
        for i, (color, a, b) in enumerate((("#f59e0b", 0, 60), ("#22d3ee", 60, 119)))
    ]
    return {
        "name": name,
        "points": points,
        "checkpoints": checkpoints,
        "pois": pois,
        "stages": stages,
        "basemap": basemap,
    }
