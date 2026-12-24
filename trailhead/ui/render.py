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

ROUTE_COLOR = "#d2430b"
# More would not be visible, and the chart is sent again as the hiker moves.
CHART_POINTS = 600
# Neighbouring stages stay apart for colour-blind readers too, also where the cycle restarts.
STAGE_COLORS = ("#d2430b", "#6d3fc0", "#c98500", "#0b7f9e")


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
    return f'<div class="th-alert{modifier}">{escape(text)}</div>'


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


def trip(name: str, state: str, progress: float, cells: Iterable[tuple[str, str]]) -> str:
    """The route's headline figures. It keeps its height when a walk starts, so nothing jumps."""
    return (
        f'<section class="th-trip"><div class="th-trip__head"><h2>{escape(name)}</h2>'
        f'<span class="th-trip__state">{escape(state)}</span></div>'
        f'<div class="th-bar"><span style="width:{100 * progress:.1f}%"></span></div>'
        f"{stats(cells)}</section>"
    )


def route_summary(route: Route, moving_time_s: float) -> str:
    s = route.stats
    climb, descent = (
        (f"{s.gain_m:.0f} m", f"{s.loss_m:.0f} m") if route.has_elevation else ("unknown",) * 2
    )
    cells = [
        ("Distance", fmt_km(s.distance_m)),
        ("Climb", climb),
        ("Descent", descent),
        ("Walking time", fmt_time(moving_time_s)),
    ]
    warnings = "".join(alert(w, "warn") for w in route.warnings)
    return trip(route.name, "Not started", 0, cells) + warnings


def hud(update: NavUpdate, route: Route) -> str:
    h = update.hud
    cells = [
        ("Remaining", fmt_km(h.remaining_m)),
        ("Finish in", fmt_time(h.eta_finish_s)),
        ("Next water", fmt_km(h.next_water_m) if h.next_water_m is not None else "none"),
        ("Altitude", f"{h.ele_m:.0f} m" if h.ele_m is not None else "unknown"),
    ]
    return trip(route.name, f"{h.progress * 100:.0f} % done", h.progress, cells)


IDLE = (
    '<div class="th-alert">Press <strong>Start walk</strong>, then <strong>Take a wrong turn'
    "</strong> to see the off-route alert.</div>"
)


def nav_alerts(update: NavUpdate) -> str:
    h, off, extra = update.hud, update.off_route, ""
    if update.guidance:
        g = update.guidance
        text = f"The trail is {g.distance_m:.0f} m to the {g.compass} ({g.bearing_deg:.0f}°)."
        main = (
            '<div class="th-alert th-alert--danger" role="alert">'
            f"<strong>Off route.</strong> {escape(text)}</div>"
        )
    elif off.status == "suspect":
        main = alert(f"Drifting from the route ({off.offset_m:.0f} m).", "warn")
    elif h.at_checkpoint:
        main = alert(f"On route, at checkpoint {h.at_checkpoint.name}.", "ok")
    elif h.eta_checkpoint_s is not None:
        main = alert(f"On route. Next checkpoint in {fmt_time(h.eta_checkpoint_s)}.", "ok")
    else:
        main = alert("On route.", "ok")
    if h.high_altitude:
        extra = alert(
            f"Above {config.HIGH_ALTITUDE_M:.0f} m: watch for headache, nausea or dizziness.",
            "warn",
        )
    chips = "".join(
        f"<li>{describe(near.poi.type).icon} {escape(near.poi.name)}, {near.distance_m:.0f} m</li>"
        for near in h.nearby[:3]
    )
    nearby = chips or '<li class="th-muted">No places nearby</li>'
    return f'{main}{extra}<ul class="th-chips" aria-label="Nearby places">{nearby}</ul>'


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
            f'<div class="th-stage__figures">{fmt_km(stage.distance_m)} · {fmt_time(stage.time_s)}'
            f" · {stage.gain_m:.0f} m up, {stage.loss_m:.0f} m down</div>"
            f'<div class="th-muted">Water: {len(stage.water)} mapped, longest dry stretch '
            f"{fmt_km(stage.longest_dry_m)}. Ways out: {escape(exits)}.</div></li>"
        )
    notes = "".join(alert(w, "warn") for w in plan.warnings)
    return f'{notes}<ol class="th-list">{"".join(rows)}</ol>'


def readiness(items: list[ReadinessItem]) -> str:
    badge = {"ok": ("ok", "Ready"), "warn": ("warn", "Check"), "missing": ("danger", "Missing")}
    rows = ""
    for i in items:
        label = i.label.removesuffix(" (optional)")
        # An add-on that is not installed is not something to check before a hike.
        add_on = label != i.label and i.status != "ok"
        kind, text = ("off", "Optional") if add_on else badge[i.status]
        rows += (
            f'<li class="th-check"><div><strong>{escape(label)}</strong>'
            f'<div class="th-muted">{escape(i.detail)}</div></div>'
            f'<span class="th-badge th-badge--{kind}">{text}</span></li>'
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
  <p><strong>In Europe call <a href="tel:112">112</a>.</strong> It works on any network, without
  credit.</p>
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


def style_chart(fig: go.Figure, x_unit: str, y_unit: str, height: int) -> None:
    grid = {"gridcolor": "#e1e6de", "zeroline": False, "fixedrange": True}
    fig.update_layout(
        height=height,
        margin={"l": 52, "r": 16, "t": 12, "b": 32},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"color": "#55625a", "family": "Outfit, system-ui, sans-serif", "size": 13},
        dragmode=False,
        showlegend=False,
        xaxis={"ticksuffix": f" {x_unit}", "nticks": 6, **grid},
        yaxis={"ticksuffix": f" {y_unit}", "nticks": 5, **grid},
    )


def _tint(color: str) -> str:
    r, g, b = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},.12)"


def compare_bars(items: Iterable[tuple[str, float, str, str]]) -> str:
    """Horizontal bars on one scale, from (label, value, text, colour)."""
    items = list(items)
    longest = max(value for _, value, _, _ in items)
    rows = "".join(
        f'<li><span class="th-compare__label">{escape(label)}</span>'
        f'<span class="th-compare__track"><span style="width:{100 * value / longest:.1f}%;'
        f'background:{color}"></span></span><strong>{escape(text)}</strong></li>'
        for label, value, text, color in items
    )
    return f'<ul class="th-compare">{rows}</ul>'


def elevation_chart(route: Route, plan: StagePlan | None, dist_m: float | None = None) -> go.Figure:
    fig = go.Figure()
    style_chart(fig, "km", "m", height=190)
    if not route.has_elevation:
        fig.add_annotation(text="This route has no elevation data", showarrow=False)
        return fig
    spans = [(0.0, route.stats.distance_m, ROUTE_COLOR)]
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
            fillcolor=_tint(color),
            hovertemplate="%{x:.2f} km · %{y:.0f} m<extra></extra>",
        )
    if dist_m is not None:
        fig.add_vline(x=dist_m / 1000, line={"color": "#0b63ce", "width": 2.5})
    low, high = route.stats.min_ele_m, route.stats.max_ele_m
    margin = max(20.0, (high - low) * 0.1)
    fig.update_yaxes(range=[low - margin, high + margin])
    return fig
