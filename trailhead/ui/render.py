"""Turns domain objects into HTML, chart and map payloads. Escapes every external string."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from html import escape
from typing import Any

import numpy as np
import plotly.graph_objects as go

from trailhead import config
from trailhead.core.geo import format_decimal, format_dms, format_utm, haversine_m
from trailhead.core.models import Poi, Route
from trailhead.core.navigator import NavUpdate
from trailhead.core.stages import StagePlan
from trailhead.core.taxonomy import EXIT_TYPES, SLEEP_TYPES, describe
from trailhead.services.readiness import ReadinessItem, is_ready

AMBER = "#f59e0b"
# More would not be visible, and the chart is sent again as the hiker moves.
CHART_POINTS = 600
STAGE_COLORS = ("#f59e0b", "#38bdf8", "#34d399", "#f472b6", "#a78bfa", "#fb923c", "#facc15")


def fmt_km(metres: float) -> str:
    return f"{metres / 1000:.1f} km" if metres >= 1000 else f"{metres:.0f} m"


def fmt_time(seconds: float | None) -> str:
    if seconds is None:
        return "–"
    minutes = round(seconds / 60)
    return f"{minutes // 60}h {minutes % 60:02d}m" if minutes >= 60 else f"{minutes} min"


def stats(items: Iterable[tuple[str, str]]) -> str:
    cells = "".join(
        f'<div class="th-stat"><div class="th-stat__value">{escape(value)}</div>'
        f'<div class="th-stat__label">{escape(label)}</div></div>'
        for label, value in items
    )
    return f'<div class="th-stats">{cells}</div>'


def alert(text: str, kind: str = "") -> str:
    modifier = f" th-alert--{kind}" if kind else ""
    return f'<div class="th-alert{modifier}" role="status">{escape(text)}</div>'


def table(headers: Iterable[str], rows: Iterable[Iterable[str]], empty: str) -> str:
    """Plain HTML: gr.Dataframe keeps the height of its first content and hides later rows."""
    body = "".join(
        f"<tr>{''.join(f'<td>{escape(cell)}</td>' for cell in row)}</tr>" for row in rows
    )
    if not body:
        return f'<p class="th-muted">{escape(empty)}</p>'
    head = "".join(f'<th scope="col">{escape(h)}</th>' for h in headers)
    return (
        f'<div class="th-table"><table><thead><tr>{head}</tr></thead>'
        f"<tbody>{body}</tbody></table></div>"
    )


def route_summary(route: Route, moving_time_s: float) -> str:
    s = route.stats
    climb = f"+{s.gain_m:.0f} / −{s.loss_m:.0f} m" if route.has_elevation else "unknown"
    altitude = f"{s.min_ele_m:.0f}–{s.max_ele_m:.0f} m" if route.has_elevation else "unknown"
    warnings = "".join(alert(w, "warn") for w in route.warnings)
    return (
        stats(
            [
                ("Distance", fmt_km(s.distance_m)),
                ("Ascent / descent", climb),
                ("Altitude", altitude),
                ("Walking time", fmt_time(moving_time_s)),
            ]
        )
        + warnings
    )


def hud(update: NavUpdate) -> str:
    h = update.hud
    water = f"{fmt_km(h.next_water_m)}" if h.next_water_m is not None else "none"
    return stats(
        [
            ("Progress", f"{h.progress * 100:.0f} %"),
            ("Remaining", fmt_km(h.remaining_m)),
            ("Altitude", f"{h.ele_m:.0f} m" if h.ele_m is not None else "unknown"),
            ("Checkpoint in", fmt_time(h.eta_checkpoint_s)),
            ("Finish in", fmt_time(h.eta_finish_s)),
            ("Water in", water),
        ]
    )


def nav_alerts(update: NavUpdate) -> str:
    h, off, parts = update.hud, update.off_route, []
    if update.guidance:
        g = update.guidance
        parts.append(
            alert(
                f"Off route: the trail is {g.distance_m:.0f} m to the {g.compass} "
                f"({g.bearing_deg:.0f}°).",
                "danger",
            )
        )
    elif off.status == "suspect":
        parts.append(alert(f"Drifting from the route ({off.offset_m:.0f} m).", "warn"))
    if h.high_altitude:
        parts.append(
            alert(
                f"Above {config.HIGH_ALTITUDE_M:.0f} m: watch for headache, nausea or dizziness.",
                "warn",
            )
        )
    if h.at_checkpoint:
        parts.append(alert(f"At checkpoint {h.at_checkpoint.name}.", "ok"))
    for near in h.nearby[:4]:
        kind = describe(near.poi.type)
        parts.append(alert(f"{kind.icon} {near.poi.name} ({kind.label}), {near.distance_m:.0f} m"))
    return "".join(parts) or '<p class="th-muted">Nothing nearby.</p>'


def stages(plan: StagePlan) -> str:
    rows = []
    for stage in plan.stages:
        color = STAGE_COLORS[(stage.index - 1) % len(STAGE_COLORS)]
        is_last = stage.index == len(plan.stages)
        fallback = "the finish" if is_last else "a bivouac (no shelter mapped)"
        end = stage.end_poi.name if stage.end_poi else fallback
        exits = ", ".join(dict.fromkeys(p.name for p in stage.bailouts)) or "none mapped"
        rows.append(
            f'<li class="th-stage" style="--th-stage-color:{color}">'
            f"<strong>Stage {stage.index}</strong> to {escape(end)}"
            f"<div>{fmt_km(stage.distance_m)} · +{stage.gain_m:.0f} / −{stage.loss_m:.0f} m · "
            f"{fmt_time(stage.time_s)}</div>"
            f'<div class="th-muted">Water: {len(stage.water)} mapped, longest dry stretch '
            f"{fmt_km(stage.longest_dry_m)}. Ways out: {escape(exits)}.</div></li>"
        )
    notes = "".join(alert(w, "warn") for w in plan.warnings)
    return f'{notes}<ol class="th-list">{"".join(rows)}</ol>'


def readiness(items: list[ReadinessItem]) -> str:
    badge = {"ok": ("ok", "Ready"), "warn": ("warn", "Check"), "missing": ("danger", "Missing")}
    rows = "".join(
        f'<li><span class="th-badge th-badge--{badge[i.status][0]}">{badge[i.status][1]}</span> '
        f"<strong>{escape(i.label)}</strong>{'' if i.required or '(optional)' in i.label else ' (optional)'}"
        f'<div class="th-muted">{escape(i.detail)}</div></li>'
        for i in items
    )
    head = (
        alert("Everything required is on this machine.", "ok")
        if is_ready(items)
        else alert("Not ready to go offline yet. See the items below.", "warn")
    )
    return f'{head}<ul class="th-list">{rows}</ul>'


def sos(lat: float, lon: float, ele: float | None, route: Route) -> str:
    refuges = sorted(
        (p for p in route.pois if p.type in SLEEP_TYPES or p.type in EXIT_TYPES),
        key=lambda p: haversine_m(lat, lon, p.lat, p.lon),
    )[:3]
    nearest = (
        "".join(
            f"<li>{escape(p.name)} ({escape(describe(p.type).label)}), "
            f"{fmt_km(haversine_m(lat, lon, p.lat, p.lon))} in a straight line</li>"
            for p in refuges
        )
        or "<li>No hut, shelter or phone is mapped on this route.</li>"
    )
    altitude = f"{ele:.0f} m" if ele is not None else "unknown"
    # UTM is not defined near the poles.
    utm = f"<li><code>UTM {format_utm(lat, lon)}</code></li>" if -80 <= lat <= 84 else ""
    return f"""
<div class="th-card">
  <p><strong>In Europe call 112.</strong> It works on any network, without credit.</p>
  <p>Read this out:</p>
  <ul class="th-list">
    <li><code>{format_decimal(lat, lon)}</code></li>
    <li><code>{format_dms(lat, lon)}</code></li>
    {utm}
    <li>Altitude: {altitude}</li>
  </ul>
  <p>Then say what happened, how many people are hurt, and what the weather is like.</p>
  <p><strong>No signal?</strong> Give the alpine distress signal: six whistle blasts or light
  flashes a minute, wait one minute, repeat. The answer is three a minute.</p>
  <p>Nearest places:</p><ul class="th-list">{nearest}</ul>
</div>"""


def checkpoints(route: Route, time_at: Callable[[float], float]) -> str:
    rows = [
        [
            c.name,
            fmt_km(c.dist_m),
            f"{c.ele:.0f} m" if route.has_elevation else "–",
            fmt_time(time_at(c.dist_m)),
        ]
        for c in route.checkpoints
    ]
    return table(["Checkpoint", "Distance", "Altitude", "Walking time"], rows, "No checkpoints.")


def _map_poi(poi: Poi) -> dict[str, Any]:
    kind = describe(poi.type)
    return {
        "id": poi.id,
        "lat": poi.lat,
        "lon": poi.lon,
        "type": poi.type,
        "name": poi.name,
        "offset_m": poi.offset_m,
        "source": poi.source,
        "icon": kind.icon,
        "color": kind.color,
        "label": kind.label,
    }


def map_route(route: Route, plan: StagePlan | None, basemap: dict[str, Any] | None) -> str:
    stage_lines = []
    for stage in plan.stages if plan and len(plan.stages) > 1 else ():
        stage_lines.append(
            {
                "index": stage.index,
                "color": STAGE_COLORS[(stage.index - 1) % len(STAGE_COLORS)],
                "label": f"Stage {stage.index}",
                "latlngs": stage.latlngs,
            }
        )
    return json.dumps(
        {
            "name": route.name,
            "points": [[p.lat, p.lon, p.ele] for p in route.points],
            "checkpoints": [
                {"name": c.name, "lat": c.lat, "lon": c.lon, "dist_m": c.dist_m, "ele": c.ele}
                for c in route.checkpoints
            ],
            "pois": [_map_poi(p) for p in route.pois],
            "stages": stage_lines,
            "basemap": basemap,
        }
    )


def map_hiker(update: NavUpdate) -> str:
    off = update.off_route.status == "off_route"
    match = update.hud.match
    return json.dumps(
        {
            "lat": update.lat,
            "lon": update.lon,
            "ele": update.hud.ele_m,
            "dist_m": update.hud.dist_m,
            "off_route": off,
            "snap": [match.lat, match.lon] if off else None,
            "accuracy_m": update.accuracy_m,
        }
    )


def clear_hiker() -> str:
    """Removes the marker. The number makes repeated messages differ, so each one is delivered."""
    return json.dumps({"clear": time.time_ns()})


def style_chart(fig: go.Figure, x_title: str, y_title: str, height: int) -> None:
    grid = {"gridcolor": "rgba(148,163,184,.15)", "zeroline": False}
    fig.update_layout(
        height=height,
        margin={"l": 56, "r": 12, "t": 12, "b": 44},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"color": "#cbd5e1"},
        showlegend=False,
        xaxis={"title": x_title, **grid},
        yaxis={"title": y_title, **grid},
    )


def elevation_chart(route: Route, plan: StagePlan | None, dist_m: float | None = None) -> go.Figure:
    fig = go.Figure()
    style_chart(fig, "Distance (km)", "Altitude (m)", height=230)
    if not route.has_elevation:
        fig.add_annotation(text="This route has no elevation data", showarrow=False)
        return fig
    spans = [(0.0, route.stats.distance_m, AMBER)]
    if plan and len(plan.stages) > 1:
        spans = [
            (s.start_m, s.end_m, STAGE_COLORS[(s.index - 1) % len(STAGE_COLORS)])
            for s in plan.stages
        ]
    dists = np.array([p.dist_m for p in route.points])
    eles = np.array([p.ele for p in route.points])
    for start, end, color in spans:
        inside = dists[(dists > start) & (dists < end)]
        if len(inside) > CHART_POINTS:
            inside = np.linspace(start, end, CHART_POINTS)[1:-1]
        x = np.concatenate(([start], inside, [end]))
        fig.add_scatter(
            x=(x / 1000).round(3).tolist(),
            y=np.interp(x, dists, eles).round(1).tolist(),
            mode="lines",
            fill="tozeroy",
            line={"color": color, "width": 2},
            hovertemplate="%{x:.2f} km · %{y:.0f} m<extra></extra>",
        )
    if dist_m is not None:
        fig.add_vline(x=dist_m / 1000, line={"color": "#ef4444", "width": 2})
    low, high = route.stats.min_ele_m, route.stats.max_ele_m
    margin = max(20.0, (high - low) * 0.1)
    fig.update_yaxes(range=[low - margin, high + margin])
    return fig
