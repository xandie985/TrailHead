"""Behaviour of trailhead/ui/static/map.js in a real browser."""

from __future__ import annotations

import re

import pytest
from sample_route import BBOX, route_payload

pytest.importorskip("playwright.sync_api")

MOUNT = """() => {
    const node = document.createElement("div");
    node.id = "map";
    document.getElementById("host").appendChild(node);
}"""
BASEMAP = {
    "url": "/fixtures/test.pmtiles",
    "bbox": list(BBOX),
    "minzoom": 0,
    "maxzoom": 14,
    "attribution": "© OpenStreetMap contributors, Protomaps",
}
EVIL = '<img src=x onerror="window.__xss=1">'


def show(page, payload=None, *, mount=True):
    page.evaluate("() => window.Trailhead.init('map')")
    if mount:
        page.evaluate(MOUNT)
    if payload is not None:
        page.evaluate("p => window.Trailhead.setRoute(p)", payload)
    page.wait_for_selector("#map .leaflet-map-pane", state="attached")


def set_hiker(page, lat, lon, **extra):
    hiker = {"lat": lat, "lon": lon, "ele": 700, "dist_m": 100, "off_route": False}
    hiker |= {"snap": None, "accuracy_m": 15} | extra
    page.evaluate("h => window.Trailhead.setHiker(JSON.stringify(h))", hiker)


def centre_offset(page, selector):
    """Pixel offset of an element's centre from the centre of the map."""
    box = page.locator(selector).first.bounding_box()
    frame = page.locator("#map").bounding_box()
    return (
        box["x"] + box["width"] / 2 - frame["x"] - frame["width"] / 2,
        box["y"] + box["height"] / 2 - frame["y"] - frame["height"] / 2,
    )


def position(page, selector):
    box = page.locator(selector).first.bounding_box()
    return round(box["x"]), round(box["y"])


def test_route_draws_offline_without_outside_requests(open_page):
    page = open_page()
    show(page, route_payload())
    page.wait_for_selector(".th-route-line")

    strokes = page.eval_on_selector_all(
        ".th-route-line", "n => n.map(p => p.getAttribute('stroke'))"
    )
    assert strokes == ["#f59e0b", "#22d3ee"]
    assert page.locator(".th-poi").count() == 4
    # Start and one checkpoint: on this loop the finish would cover the start.
    assert page.locator(".th-checkpoint").count() == 2
    assert page.locator(".th-map-badge").inner_text().lower() == "route only"
    assert page.locator(".th-graticule").count() > 0
    assert page.locator(".leaflet-control-scale").is_visible()
    assert page.external == []
    assert page.errors == []


def test_calls_before_the_container_exists_are_replayed(open_page):
    page = open_page()
    page.evaluate("p => window.Trailhead.setRoute(JSON.stringify(p))", route_payload())
    set_hiker(page, 46.07, 11.12)
    page.evaluate("() => window.Trailhead.init('map')")
    assert page.locator(".th-route-line").count() == 0

    page.evaluate(MOUNT)

    page.wait_for_selector(".th-route-line")
    page.wait_for_selector(".th-hiker")


def test_map_is_rebuilt_when_the_container_is_replaced(open_page):
    page = open_page()
    show(page, route_payload())

    page.evaluate("() => document.getElementById('map').remove()")
    page.evaluate(MOUNT)

    page.wait_for_selector("#map .th-route-line")


def test_untrusted_names_are_shown_as_text(open_page):
    page = open_page()
    payload = route_payload(name=EVIL)
    payload["pois"][0] |= {"name": EVIL, "label": EVIL, "icon": EVIL[:4]}
    payload["checkpoints"][1]["name"] = EVIL
    payload["stages"] = []
    show(page, payload)

    page.locator(".th-poi").first.press("Enter")
    assert EVIL in page.locator(".leaflet-popup-content").inner_text()
    assert page.locator(".leaflet-popup-content img").count() == 0
    page.keyboard.press("Escape")
    page.locator(".th-checkpoint").nth(1).press("Enter")
    page.wait_for_function("() => document.querySelector('.th-popup-title').textContent[0] === '<'")
    page.locator(".th-route-line").hover(force=True)

    assert page.evaluate("() => window.__xss") is None
    assert page.locator("#map img").count() == 0
    assert page.external == []


def test_popup_names_the_source(open_page):
    page = open_page()
    show(page, route_payload())

    page.locator(".th-poi-user").press("Enter")

    assert page.locator(".th-popup-source").inner_text().lower() == "you"
    assert "89 m from route" in page.locator(".th-popup").inner_text()


def test_hiker_updates_do_not_override_the_users_view(open_page):
    page = open_page(reduced_motion="reduce")
    show(page, route_payload())
    set_hiker(page, 46.07, 11.12)
    for _ in range(2):
        page.locator(".leaflet-control-zoom-in").click()
    frame = page.locator("#map").bounding_box()
    x, y = frame["x"] + 200, frame["y"] + 200
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 180, y + 120, steps=8)
    page.mouse.up()
    before = position(page, ".th-checkpoint")

    set_hiker(page, 46.10, 11.16)
    set_hiker(page, 46.09, 11.15)

    assert position(page, ".th-checkpoint") == before
    recentre = page.locator(".th-map-recentre")
    assert "th-paused" in recentre.get_attribute("class")
    recentre.click()
    assert centre_offset(page, ".th-hiker") == pytest.approx((0, 0), abs=3)


def test_follow_keeps_an_on_screen_hiker_still_and_chases_a_distant_one(open_page):
    page = open_page(reduced_motion="reduce")
    show(page, route_payload())
    before = position(page, ".th-checkpoint")

    set_hiker(page, 46.07, 11.12)
    assert position(page, ".th-checkpoint") == before

    set_hiker(page, 46.30, 11.40)
    assert centre_offset(page, ".th-hiker") == pytest.approx((0, 0), abs=3)


def test_resending_the_same_route_keeps_the_view(open_page):
    page = open_page(reduced_motion="reduce")
    payload = route_payload()
    show(page, payload)
    page.locator(".leaflet-control-zoom-in").click()
    before = position(page, ".th-checkpoint")

    payload["pois"] = payload["pois"][:2]
    page.evaluate("p => window.Trailhead.setRoute(p)", payload)

    assert page.locator(".th-poi").count() == 2
    assert position(page, ".th-checkpoint") == before


def test_off_route_draws_a_line_back_to_the_route(open_page):
    page = open_page()
    show(page, route_payload())

    set_hiker(page, 46.075, 11.12, off_route=True, snap=[46.07, 11.1452])
    assert page.locator(".th-offroute-line").get_attribute("stroke-dasharray")
    assert page.locator(".th-hiker-off").count() == 1
    assert page.locator(".th-accuracy").count() == 1

    set_hiker(page, 46.07, 11.12, accuracy_m=None)
    assert page.locator(".th-offroute-line").count() == 0
    assert page.locator(".th-accuracy").count() == 0


def test_gps_fixes_are_throttled_and_stop_ends_them(open_page):
    page = open_page(
        permissions=["geolocation"],
        geolocation={"latitude": 46.07, "longitude": 11.12, "accuracy": 8},
    )
    show(page)
    page.evaluate("() => { window.fixes = []; window.Trailhead.gps.start(f => fixes.push(f)); }")
    page.wait_for_function("() => window.fixes.length === 1")
    fix = page.evaluate("() => window.fixes[0]")
    assert (fix["lat"], fix["lon"], fix["acc"]) == (46.07, 11.12, 8)
    assert fix["ele"] is None and fix["heading"] is None and fix["t"] > 0

    page.context.set_geolocation({"latitude": 46.071, "longitude": 11.12})
    page.wait_for_timeout(150)
    assert page.evaluate("() => window.fixes.length") == 1, "second fix within 1 s is dropped"
    page.wait_for_timeout(1000)
    page.context.set_geolocation({"latitude": 46.072, "longitude": 11.12})
    page.wait_for_function("() => window.fixes.length === 2")

    assert page.evaluate("() => window.Trailhead.gps.active")
    page.evaluate("() => window.Trailhead.gps.stop()")
    assert not page.evaluate("() => window.Trailhead.gps.active")
    page.wait_for_timeout(1100)
    page.context.set_geolocation({"latitude": 46.08, "longitude": 11.12})
    page.wait_for_timeout(200)
    assert page.evaluate("() => window.fixes.length") == 2


def test_gps_denied_is_reported_without_dialogs(open_page):
    page = open_page()
    dialogs = []
    page.on("dialog", dialogs.append)
    show(page)

    page.evaluate(
        """() => {
            window.addEventListener("trailhead:gps-error", e => window.gpsError = e.detail);
            window.Trailhead.gps.start(() => {});
        }"""
    )

    page.wait_for_function("() => window.gpsError")
    assert page.evaluate("() => window.gpsError.code") == "permission_denied"
    assert "permission denied" in page.get_by_role("status").inner_text()
    assert not page.evaluate("() => window.Trailhead.gps.active")
    assert dialogs == []


def test_speech_is_opt_in_and_spoken_once_per_id(open_page):
    page = open_page()
    page.evaluate(
        """() => {
            window.spoken = [];
            speechSynthesis.speak = u => window.spoken.push(u.text);
        }"""
    )
    show(page)
    say = "s => window.Trailhead.setSpeech(s)"

    page.evaluate(say, {"id": 1, "text": "muted"})
    page.locator(".th-map-sound").click()
    page.evaluate(say, {"id": 1, "text": "muted"})
    page.evaluate(say, {"id": 2, "text": "Off route"})
    page.evaluate(say, '{"id": 2, "text": "Off route"}')

    assert page.evaluate("() => window.spoken") == ["Off route"]


def test_online_tiles_are_requested_only_after_the_click(open_page):
    page = open_page()
    show(page, route_payload())
    page.wait_for_timeout(200)
    assert page.external == []

    page.locator(".th-map-online").click()
    page.wait_for_selector("img.leaflet-tile-loaded")

    assert page.external
    assert all(u.startswith("https://tile.openstreetmap.org/") for u in page.external)
    assert page.locator(".th-map-badge").inner_text().lower() == "online map"
    assert "OpenStreetMap" in page.locator(".leaflet-control-attribution").inner_text()
    assert page.locator(".th-graticule").count() == 0
    assert not page.locator(".th-map-online").is_visible()


def test_bundled_pmtiles_basemap_is_painted_without_outside_requests(open_page):
    page = open_page()
    show(page, route_payload(basemap=BASEMAP))
    page.wait_for_selector("canvas.leaflet-tile-loaded")

    # A painted tile has several colours: land, lake and road.
    page.wait_for_function(
        """() => {
            const colours = new Set();
            for (const c of document.querySelectorAll("canvas.leaflet-tile")) {
                const data = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
                for (let i = 0; i < data.length; i += 4 * 97) {
                    colours.add(`${data[i]},${data[i + 1]},${data[i + 2]}`);
                }
            }
            return colours.size >= 3;
        }"""
    )
    assert page.locator(".th-map-badge").inner_text().lower() == "offline map"
    assert "Protomaps" in page.locator(".leaflet-control-attribution").inner_text()
    assert not page.locator(".th-map-online").is_visible()
    assert page.external == []
    assert page.errors == []


@pytest.mark.parametrize("url", ["/fixtures/missing.pmtiles", "https://example.com/a.pmtiles"])
def test_unusable_basemap_falls_back_to_route_only(open_page, url):
    page = open_page()
    show(page, route_payload(basemap=BASEMAP | {"url": url}))

    page.wait_for_selector("text=Offline map could not be loaded")

    assert page.locator(".th-map-badge").inner_text().lower() == "route only"
    assert page.locator(".th-map-online").is_visible()
    assert page.external == []


def test_hidden_container_is_fitted_once_it_is_shown(open_page):
    page = open_page()
    page.evaluate("() => document.getElementById('host').style.display = 'none'")
    page.evaluate("() => window.Trailhead.init('map')")
    page.evaluate(MOUNT)
    page.evaluate("p => window.Trailhead.setRoute(p)", route_payload())
    page.wait_for_selector("#map .leaflet-map-pane", state="attached")

    page.evaluate("() => document.getElementById('host').style.display = ''")

    page.wait_for_function(
        """() => {
            const lines = [...document.querySelectorAll(".th-route-line")].map(
                (line) => line.getBoundingClientRect());
            const map = document.getElementById("map").getBoundingClientRect();
            const top = Math.min(...lines.map((line) => line.top));
            const bottom = Math.max(...lines.map((line) => line.bottom));
            return lines.length && bottom - top > map.height / 3
                && top >= map.top && bottom <= map.bottom;
        }"""
    )


def test_height_profile_links_to_the_route(open_page):
    page = open_page()
    show(page, route_payload())
    strip = page.locator(".th-profile")
    share = strip.bounding_box()["height"] / page.locator("#map").bounding_box()["height"]
    assert 0.15 <= share <= 0.25
    assert "300 to 900 m" in strip.inner_text()
    # The route is fitted into the part of the map that the strip leaves free.
    top = strip.bounding_box()["y"]
    for line in page.locator(".th-route-line").all():
        box = line.bounding_box()
        assert box["y"] + box["height"] <= top

    strip.hover()
    assert page.locator(".th-profile-spot").count() == 1
    assert re.search(r"at (6\.9|7\.0) km", strip.inner_text())
    page.mouse.move(5, 5)
    assert page.locator(".th-profile-spot").count() == 0

    set_hiker(page, 46.07, 11.12, dist_m=3475)
    assert "900 m high at 3.5 km" in strip.inner_text()


def test_no_height_profile_without_heights(open_page):
    page = open_page()
    payload = route_payload()
    payload["points"] = [[lat, lon, None, dist] for lat, lon, _, dist in payload["points"]]
    show(page, payload)
    page.wait_for_selector(".th-route-line")
    assert not page.locator(".th-profile").is_visible()
