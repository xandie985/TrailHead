"""End to end: the real server, two visitors, no outside requests."""

import socket
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import pytest
import uvicorn

from trailhead.ui.app import create_app


@pytest.fixture(scope="module")
def app_url():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not server.started:
        assert time.monotonic() < deadline, "server did not start"
        time.sleep(0.1)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def visitor(browser, app_url):
    """Opens the app as a new visitor; fails the test on script errors or outside requests."""
    contexts, problems = [], []

    def open_app():
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        contexts.append(context)
        page = context.new_page()
        page.set_default_timeout(15_000)
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.on(
            "request",
            lambda request: (
                problems.append(request.url)
                if urlparse(request.url).hostname not in ("127.0.0.1", None)
                else None
            ),
        )
        page.goto(app_url)
        page.locator("#trailhead-map path.leaflet-interactive").first.wait_for(state="attached")
        return page

    yield open_app
    for context in contexts:
        context.close()
    assert problems == []


def test_wrong_turn_raises_an_alert_and_clears(visitor):
    page = visitor()
    page.get_by_role("button", name="Start walk").click()
    page.get_by_text("Remaining", exact=True).wait_for()
    page.get_by_role("button", name="Take a wrong turn").click()
    alerts = page.locator("#nav-alerts")
    alerts.get_by_text("Off route").wait_for(timeout=15_000)
    alerts.get_by_text("Off route").wait_for(state="hidden", timeout=20_000)


def test_wrong_turn_also_starts_the_walk(visitor):
    page = visitor()
    page.get_by_role("button", name="Take a wrong turn").click()
    page.locator("#nav-alerts").get_by_text("Off route").wait_for(timeout=15_000)
    assert not page.get_by_role("button", name="Start walk").is_visible()


@pytest.mark.parametrize("width", [360, 412])
def test_phone_shows_every_tab_and_fits(visitor, width):
    page = visitor()
    page.set_viewport_size({"width": width, "height": 800})
    for name in ("Plan", "First aid", "Journal", "GPS lab", "Walk"):
        page.get_by_role("tab", name=name).click()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    # The first action must not need scrolling.
    box = page.get_by_role("button", name="Start walk").bounding_box()
    assert box["y"] + box["height"] < 800


def test_gps_lab_has_a_result_when_opened(visitor):
    page = visitor()
    page.get_by_role("tab", name="GPS lab").click()
    page.locator(".th-compare").wait_for()


def test_journal_entries_are_private_to_a_visitor(visitor):
    first, second = visitor(), visitor()
    for page in (first, second):
        page.get_by_role("tab", name="Journal").click()
    first.get_by_label("Entry").first.fill("Secret camp by the lake")
    first.get_by_role("button", name="Save entry").click()
    first.get_by_text("Secret camp by the lake").wait_for()
    second.get_by_label("Entry").first.fill("Another note")
    second.get_by_role("button", name="Save entry").click()
    second.get_by_text("Another note").wait_for()
    assert second.get_by_text("Secret camp by the lake").count() == 0


def test_first_aid_answer_shows_steps_and_sources(visitor):
    page = visitor()
    page.get_by_role("tab", name="First aid").click()
    question = page.locator("textarea:visible").first
    question.fill("chest pain and trouble breathing")
    question.press("Enter")
    page.get_by_text("Call 112 / your local emergency number now.").wait_for()
    page.get_by_text("Sources", exact=True).last.wait_for()


def test_gps_box_unticks_when_location_is_refused(visitor):
    page = visitor()
    page.evaluate("window.Trailhead.gps.start = () => false")
    box = page.get_by_label("Use this device's GPS instead")
    box.click()
    page.wait_for_function("box => !box.checked", arg=box.element_handle())


def test_device_gps_moves_the_hiker(browser, app_url):
    context = browser.new_context(
        geolocation={"latitude": 46.0712, "longitude": 11.1335, "accuracy": 8},
        permissions=["geolocation"],
    )
    page = context.new_page()
    page.goto(app_url)
    page.locator("#trailhead-map path.leaflet-interactive").first.wait_for(state="attached")
    page.get_by_label("Use this device's GPS instead").click()
    page.get_by_text("Remaining", exact=True).wait_for()
    # Taking over from GPS works on the first click.
    page.get_by_role("button", name="Start walk").click()
    page.wait_for_function(
        "() => !document.querySelector('.th-trip__state').innerText.startsWith('0 %')",
        timeout=20_000,
    )
    context.close()


def start_walk(page):
    page.get_by_role("button", name="Start walk").click()
    page.get_by_text("Remaining", exact=True).wait_for()


def test_marked_place_appears_on_the_map(visitor):
    page = visitor()
    markers = page.locator("#trailhead-map .leaflet-marker-icon")
    before = markers.count()
    page.get_by_role("button", name="Mark a place").click()
    page.get_by_label("Name", exact=True).fill("Good camp")
    page.get_by_role("button", name="Add at my position").click()
    page.wait_for_function(
        "n => document.querySelectorAll('#trailhead-map .leaflet-marker-icon').length > n",
        arg=before,
    )


def test_pause_stops_the_walk_every_time(visitor):
    page = visitor()
    start_walk(page)
    stats = page.locator(".th-stats").first
    for _ in range(6):
        page.get_by_role("button", name="Pause").click()
        page.get_by_role("button", name="Continue").wait_for()
        page.wait_for_timeout(700)  # lets a tick that was already running finish
        paused = stats.inner_text()
        page.wait_for_timeout(1200)
        assert stats.inner_text() == paused
        page.get_by_role("button", name="Continue").click()
        page.wait_for_timeout(600)


def test_reset_removes_the_hiker(visitor):
    page = visitor()
    start_walk(page)
    page.locator(".th-hiker").first.wait_for(state="attached")
    page.get_by_role("button", name="Pause").click()
    page.get_by_role("button", name="Restart").click()
    page.locator(".th-hiker").first.wait_for(state="detached")


def test_journal_download_holds_the_latest_entry(visitor):
    page = visitor()
    page.get_by_role("tab", name="Journal").click()
    for note in ("First note", "Second note"):
        page.get_by_label("Entry").first.fill(note)
        page.get_by_role("button", name="Save entry").click()
        page.get_by_text(note).wait_for()
        with page.expect_download() as download:
            page.get_by_role("button", name="Download", exact=True).click()
        assert note in Path(download.value.path()).read_text()


def test_unusable_file_is_explained(visitor, tmp_path):
    page = visitor()
    broken = tmp_path / "broken.gpx"
    broken.write_text("<gpx><trk/></gpx>")
    page.locator("input[type=file]").first.set_input_files(broken)
    page.get_by_text("no track or route found").first.wait_for()


def test_map_works_when_its_script_arrives_late(browser, app_url):
    context = browser.new_context()
    page = context.new_page()

    def delay(route):
        time.sleep(1.5)
        route.continue_()

    page.route("**/map.js*", delay)
    page.goto(app_url)
    page.locator("#trailhead-map path.leaflet-interactive").first.wait_for(
        state="attached", timeout=15_000
    )
    context.close()
