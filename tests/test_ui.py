"""Interface logic without a browser: escaping, session isolation and page assembly."""

import dataclasses
import json

import pytest
from fastapi.testclient import TestClient

from trailhead.core.models import Poi
from trailhead.core.navigator import Navigator
from trailhead.core.stages import StageConfig, plan_stages
from trailhead.services.gpx_io import build_route
from trailhead.services.readiness import check_readiness
from trailhead.ui import render, tab_lab, tab_trek
from trailhead.ui.state import UserSession

EVIL = '<img src=x onerror="alert(1)">'


@pytest.fixture
def evil_route(trento_route):
    start = trento_route.points[0]
    poi = Poi("x", start.lat, start.lon, "alpine_hut", EVIL, source="osm")
    return dataclasses.replace(trento_route, name=EVIL, pois=(poi,), warnings=(EVIL,))


def test_names_from_files_and_osm_are_escaped(evil_route):
    start = evil_route.points[0]
    update = Navigator(evil_route).update(0, start.lat, start.lon)
    html = "".join(
        [
            render.route_summary(evil_route, 0),
            render.nav_alerts(update),
            render.stages(plan_stages(evil_route)),
            render.sos(start.lat, start.lon, None, evil_route),
            render.table([EVIL], [[EVIL]], ""),
            render.readiness(check_readiness(evil_route, llm_ready=False, asr_ready=False)),
        ]
    )
    assert "<img" not in html
    assert "&lt;img" in html


def test_waypoints_stay_with_their_visitor(trento_route):
    one, two = UserSession(), UserSession()
    for user in (one, two):
        user.open_route(trento_route, StageConfig())
    one.store.add_waypoint(46.07, 11.12, "shelter", "Mine")
    one.sync_waypoints()
    assert any(p.name == "Mine" for p in one.route.pois)
    assert not any(p.name == "Mine" for p in two.route.pois)
    assert not two.store.waypoints


def test_adding_a_place_does_not_interrupt_the_walk(trento_route):
    user = UserSession()
    user.open_route(trento_route, StageConfig())
    user.sim.step(600)
    before = user.nav
    user.store.add_waypoint(46.07, 11.12, "shelter", "Mine")
    user.sync_waypoints()
    user.refresh_plan(StageConfig())
    assert user.nav is before
    assert user.nav.last.hud.dist_m > 0


def test_map_payload_is_valid_json_with_the_whole_route(trento_route):
    payload = json.loads(render.map_route(trento_route, plan_stages(trento_route), None))
    assert payload["basemap"] is None
    assert len(payload["points"]) == len(trento_route.points)


def test_missing_elevation_is_not_shown_as_zero(trento_route):
    route = dataclasses.replace(trento_route, elevation_source="none")
    assert "unknown" in render.route_summary(route, 0)
    assert render.elevation_chart(route, None).data == ()


def test_lab_filter_beats_raw_gps():
    summary, figure = tab_lab.run("Open sky", 1)
    assert "Raw GPS" in summary
    assert [trace.name for trace in figure.data] == ["Raw GPS", "Filtered", "True path"]


def test_chart_is_small_and_reaches_both_ends_of_every_stage():
    coords = [(46.0, 11.0, 500.0), (46.4, 11.0, 900.0)]
    sparse = build_route("Sparse", coords)
    plan = plan_stages(sparse)
    assert len(plan.stages) > 1
    traces = render.elevation_chart(sparse, plan).data
    for trace, stage in zip(traces, plan.stages, strict=True):
        assert trace.x[0] == pytest.approx(stage.start_m / 1000, abs=0.001)
        assert trace.x[-1] == pytest.approx(stage.end_m / 1000, abs=0.001)
    dense = build_route("Dense", [(46 + k * 1e-5, 11.0, 500.0 + k % 9) for k in range(5000)])
    assert len(render.elevation_chart(dense, None).data[0].x) <= render.CHART_POINTS


def test_emergency_position_near_the_pole_leaves_out_utm(trento_route):
    html = render.sos(-85.0, 0.0, None, trento_route)
    assert "UTM" not in html
    assert "85" in html


def test_switching_to_gps_forgets_the_simulated_walk(trento_route):
    user = UserSession()
    user.open_route(trento_route, StageConfig())
    while not user.sim.finished:
        user.sim.step(300)
    user.use_source("gps")
    start = trento_route.points[0]
    assert user.nav.update(1.7e9, start.lat, start.lon).hud.progress < 0.05


def test_basemap_is_offered_only_when_it_covers_the_route(trento_route, tmp_path, monkeypatch):
    monkeypatch.setattr(tab_trek.config, "STATIC_DIR", tmp_path)
    assert tab_trek._basemap_for(trento_route) is None
    (tmp_path / "basemap").mkdir()
    manifest = {"file": "a.pmtiles", "minzoom": 0, "maxzoom": 14, "attribution": "OSM"}
    path = tmp_path / "basemap" / "manifest.json"
    path.write_text(json.dumps({**manifest, "bbox": [11.0, 46.0, 11.3, 46.2]}))
    assert tab_trek._basemap_for(trento_route)["url"] == "/trailhead-static/basemap/a.pmtiles"
    path.write_text(json.dumps({**manifest, "bbox": [0, 0, 1, 1]}))
    assert tab_trek._basemap_for(trento_route) is None


def test_page_and_assets_are_served():
    from app import app

    client = TestClient(app)
    page = client.get("/")
    assert page.status_code == 200
    assert "/trailhead-static/map.js" in page.text
    assert client.get("/trailhead-static/map.js").status_code == 200
    # Gradio's own files must stay reachable next to ours.
    assert client.get("/static/js/iframeResizer.contentWindow.min.js").status_code == 200
