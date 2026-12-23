"""Route, map, stage planner and navigation."""

from __future__ import annotations

import json
import logging
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import gradio as gr

from trailhead import config
from trailhead.ai import asr, llm
from trailhead.core.models import Route
from trailhead.core.navigator import NavUpdate
from trailhead.core.stages import StageConfig
from trailhead.core.taxonomy import POI_TYPES
from trailhead.services.gpx_io import GpxError, load_gpx, route_to_gpx
from trailhead.services.readiness import check_readiness
from trailhead.ui import render
from trailhead.ui.files import write_download
from trailhead.ui.state import UserSession

log = logging.getLogger(__name__)

TICK_S = 0.5
MODELS = {
    "Tobler (slope-aware)": "tobler",
    "Naismith": "naismith",
    "Naismith + Langmuir descent": "langmuir",
}
WAYPOINT_TYPES = ["drinking_water", "spring", "shelter", "camp_site", "viewpoint", "hazard"]
MAP_ID = "trailhead-map"

# The style is dark only, so Gradio must not follow a light system theme.
INIT_JS = f"() => {{ document.body.classList.add('dark'); window.Trailhead.init('{MAP_ID}'); }}"
SET_ROUTE_JS = "(json) => { if (json) window.Trailhead.setRoute(json); }"
SET_HIKER_JS = "(json) => { if (json) window.Trailhead.setHiker(json); }"
SET_SPEECH_JS = "(json) => { if (json) window.Trailhead.setSpeech(json); }"
# Passes each fix to Python through a hidden textbox, the only channel Gradio offers.
TOGGLE_GPS_JS = """(on) => {
  if (!on) { window.Trailhead.gps.stop(); return on; }
  window.Trailhead.gps.start((fix) => {
    const box = document.querySelector('#gps-fix textarea, #gps-fix input');
    if (!box) return;
    box.value = JSON.stringify(fix);
    box.dispatchEvent(new Event('input', { bubbles: true }));
  });
  return on;
}"""


@lru_cache(maxsize=1)
def bundled_routes() -> dict[str, Route]:
    routes = [
        load_gpx(path, fetch_missing_elevation=False, fetch_pois=False)
        for path in sorted(config.ROUTES_DIR.glob("*.gpx"))
    ]
    return {r.name: r for r in routes}


def _basemap_for(route: Route) -> dict[str, Any] | None:
    """The bundled map, if it covers the whole route."""
    manifest = config.STATIC_DIR / "basemap" / "manifest.json"
    if not manifest.exists():
        return None
    data = json.loads(manifest.read_text())
    west, south, east, north = data["bbox"]
    if not all(south <= p.lat <= north and west <= p.lon <= east for p in route.points):
        return None
    return {
        "url": f"/static/basemap/{data['file']}",
        "bbox": data["bbox"],
        "minzoom": data["minzoom"],
        "maxzoom": data["maxzoom"],
        "attribution": data["attribution"],
    }


def _stage_config(hours: float, pace: float, model: str) -> StageConfig:
    return StageConfig(
        target_hours=hours,
        max_hours=hours + 2,
        pace_factor=pace,
        model=MODELS[model],
    )


def build(session: gr.State) -> dict[str, Any]:
    """Create the tab. Returns what other tabs need."""
    names = list(bundled_routes())
    route_json = gr.Textbox(elem_id="route-json", elem_classes="th-hidden", show_label=False)
    hiker_json = gr.Textbox(elem_id="hiker-json", elem_classes="th-hidden", show_label=False)
    speech_json = gr.Textbox(elem_id="speech-json", elem_classes="th-hidden", show_label=False)
    gps_fix = gr.Textbox(elem_id="gps-fix", elem_classes="th-hidden", show_label=False)
    route_json.change(None, route_json, None, js=SET_ROUTE_JS)
    hiker_json.change(None, hiker_json, None, js=SET_HIKER_JS)
    speech_json.change(None, speech_json, None, js=SET_SPEECH_JS)
    timer = gr.Timer(TICK_S, active=False)

    with gr.Row():
        with gr.Column(scale=2, min_width=320):
            stats = gr.HTML()
            alerts = gr.HTML(elem_id="nav-alerts")
            gr.HTML(f'<div id="{MAP_ID}" class="th-map"></div>')
            chart = gr.Plot(show_label=False)
        with gr.Column(scale=1, min_width=300):
            with gr.Accordion("Route", open=True):
                picker = gr.Dropdown(names, value=names[0], label="Example route")
                upload = gr.File(label="Or upload a GPX file", file_types=[".gpx"])
                gr.Markdown(
                    "Uploading looks up water and shelter near the route on OpenStreetMap, and "
                    "heights on Open-Meteo if the file has none.",
                    elem_classes="th-note",
                )
                export = gr.DownloadButton("Export GPX with places", size="sm")
            with gr.Accordion("Walk it", open=True):
                with gr.Row():
                    start = gr.Button("Simulate", variant="primary", size="sm")
                    pause = gr.Button("Pause", size="sm")
                    reset = gr.Button("Reset", size="sm")
                speed = gr.Slider(10, 600, value=60, step=10, label="Speed (× real time)")
                detour = gr.Button("Take a wrong turn", size="sm")
                gps = gr.Checkbox(
                    label="Use this device's GPS instead",
                    info="Your position is sent to this server to be computed, and not stored.",
                )
            with gr.Accordion("Plan stages", open=False):
                hours = gr.Slider(2, 10, value=6, step=0.5, label="Walking hours per day")
                pace = gr.Slider(
                    0.6, 1.8, value=1.0, step=0.05, label="Pace (above 1 is slower than standard)"
                )
                model = gr.Radio(list(MODELS), value=next(iter(MODELS)), label="Time model")
            with gr.Accordion("Mark a place", open=False):
                wp_type = gr.Dropdown(
                    [(POI_TYPES[t].label, t) for t in WAYPOINT_TYPES],
                    value=WAYPOINT_TYPES[0],
                    label="Type",
                )
                wp_name = gr.Textbox(label="Name", max_length=80)
                with gr.Row():
                    wp_add = gr.Button("Add at my position", size="sm")
                    wp_clear = gr.Button("Clear my places", size="sm")
            with gr.Accordion("Emergency position", open=False):
                sos = gr.HTML()

    with gr.Row():
        with gr.Column(min_width=320):
            gr.Markdown("### Stages")
            stages = gr.HTML()
        with gr.Column(min_width=320):
            gr.Markdown("### Ready to go offline?")
            ready = gr.HTML()
    with gr.Accordion("Checkpoints", open=False):
        checkpoints = gr.Dataframe(
            headers=["Checkpoint", "Distance", "Altitude", "Walking time"], interactive=False
        )

    plan_inputs = [hours, pace, model]
    route_views = [
        session, stats, route_json, chart, alerts, stages, ready, checkpoints, sos, timer,
    ]  # fmt: skip
    nav_views = [session, stats, alerts, hiker_json, speech_json, sos, chart]

    def show_route(user: UserSession) -> tuple[Any, ...]:
        """Everything that depends on the route, its plan or its places."""
        route, plan, nav = user.route, user.plan, user.nav
        first = route.points[0]
        return (
            user,
            render.route_summary(route, nav.timer.total_s),
            render.map_route(route, plan, _basemap_for(route)),
            render.elevation_chart(route, plan),
            '<p class="th-muted">Press Simulate, or turn on GPS.</p>',
            render.stages(plan),
            render.readiness(
                check_readiness(
                    route,
                    llm_ready=llm.default_backend().available(),
                    asr_ready=asr.asr_available(),
                )
            ),
            render.checkpoint_rows(route, nav.timer.time_at),
            render.sos(first.lat, first.lon, first.ele if route.has_elevation else None, route),
            gr.Timer(active=False),
        )

    def show_nav(user: UserSession, update: NavUpdate, redraw_chart: bool) -> tuple[Any, ...]:
        cue = update.cue
        return (
            user,
            render.hud(update),
            render.nav_alerts(update),
            render.map_hiker(update),
            json.dumps({"id": f"{time.time_ns()}-{cue.id}", "text": cue.text})
            if cue
            else gr.skip(),
            render.sos(update.lat, update.lon, update.hud.ele_m, user.route),
            render.elevation_chart(user.route, user.plan, update.hud.dist_m)
            if redraw_chart
            else gr.skip(),
        )

    def open_bundled(name: str, user: UserSession, *plan_args: Any) -> tuple[Any, ...]:
        user.open_route(bundled_routes()[name], _stage_config(*plan_args))
        return show_route(user)

    def open_upload(path: str | None, user: UserSession, *plan_args: Any) -> tuple[Any, ...]:
        if path is None:
            return tuple(gr.skip() for _ in route_views)
        try:
            route = load_gpx(Path(path))
        except GpxError as error:
            raise gr.Error(str(error)) from error
        user.open_route(route, _stage_config(*plan_args))
        return show_route(user)

    def replan(user: UserSession, *plan_args: Any) -> tuple[Any, ...]:
        user.replan(_stage_config(*plan_args))
        return show_route(user)

    def tick(user: UserSession, speed_factor: float) -> tuple[Any, ...]:
        if not user.sim:
            return (*(gr.skip() for _ in nav_views), gr.Timer(active=False))
        update = user.sim.step(TICK_S * speed_factor)
        done = user.sim.finished
        return (*show_nav(user, update, redraw_chart=True), gr.Timer(active=not done))

    def on_fix(raw: str, user: UserSession) -> tuple[Any, ...]:
        try:
            fix = json.loads(raw)
            lat, lon, t_s = float(fix["lat"]), float(fix["lon"]), float(fix["t"]) / 1000
        except (ValueError, KeyError, TypeError):
            log.warning("Ignoring malformed GPS message")
            return tuple(gr.skip() for _ in nav_views)
        update = user.nav.update(
            t_s,
            lat,
            lon,
            ele=fix.get("ele"),
            accuracy_m=fix.get("acc"),
            heading_deg=fix.get("heading"),
        )
        return show_nav(user, update, redraw_chart=True)

    def rewind(user: UserSession) -> tuple[Any, ...]:
        user.nav.reset()
        user.sim = type(user.sim)(user.nav)
        return show_route(user)

    def wrong_turn(user: UserSession) -> UserSession:
        user.sim.start_detour()
        gr.Info("Leaving the trail. Watch the alerts.")
        return user

    def add_place(kind: str, name: str, user: UserSession, *plan_args: Any) -> tuple[Any, ...]:
        if not name.strip():
            raise gr.Error("Give the place a name first.")
        last = user.nav.last
        here = last or user.route.points[0]
        user.store.add_waypoint(
            here.lat, here.lon, last.hud.ele_m if last else here.ele, kind, name
        )
        user.sync_waypoints()
        return (*_refresh_places(user, plan_args), "")

    def clear_places(user: UserSession, *plan_args: Any) -> tuple[Any, ...]:
        user.store.clear_waypoints()
        user.sync_waypoints()
        return _refresh_places(user, plan_args)

    def _refresh_places(user: UserSession, plan_args: tuple[Any, ...]) -> tuple[Any, ...]:
        """Update map and stages without interrupting a walk in progress."""
        user.refresh_plan(_stage_config(*plan_args))
        return (
            user,
            render.map_route(user.route, user.plan, _basemap_for(user.route)),
            render.stages(user.plan),
        )

    def export_gpx(user: UserSession) -> str:
        return write_download("trailhead-route.gpx", route_to_gpx(user.route))

    picker.change(open_bundled, [picker, session, *plan_inputs], route_views)
    upload.upload(open_upload, [upload, session, *plan_inputs], route_views)
    for control in (hours.release, pace.release, model.change):
        control(replan, [session, *plan_inputs], route_views)
    export.click(export_gpx, session, export)

    start.click(lambda: (gr.Timer(active=True), False), None, [timer, gps])
    pause.click(lambda: gr.Timer(active=False), None, timer)
    reset.click(rewind, session, route_views)
    detour.click(wrong_turn, session, session)
    timer.tick(tick, [session, speed], [*nav_views, timer], show_progress="hidden")
    gps.change(lambda on: gr.Timer(active=False), gps, timer, js=TOGGLE_GPS_JS)
    gps_fix.input(on_fix, [gps_fix, session], nav_views, show_progress="hidden")

    place_views = [session, route_json, stages]
    wp_add.click(add_place, [wp_type, wp_name, session, *plan_inputs], [*place_views, wp_name])
    wp_clear.click(clear_places, [session, *plan_inputs], place_views)

    return {
        "load": (open_bundled, [picker, session, *plan_inputs], route_views),
    }
