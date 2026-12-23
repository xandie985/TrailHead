"""End to end: the real server, two visitors, no outside requests."""

import socket
import threading
import time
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
    page.get_by_role("button", name="Simulate").click()
    page.get_by_text("Progress", exact=True).wait_for()
    page.get_by_role("button", name="Take a wrong turn").click()
    alerts = page.locator("#nav-alerts")
    alerts.get_by_text("Off route").wait_for(timeout=15_000)
    alerts.get_by_text("Off route").wait_for(state="hidden", timeout=20_000)


def test_journal_entries_are_private_to_a_visitor(visitor):
    first, second = visitor(), visitor()
    for page in (first, second):
        page.get_by_role("tab", name="Journal").click()
    first.get_by_label("Entry").first.fill("Secret camp by the lake")
    first.get_by_role("button", name="Save entry").click()
    # The table also renders each cell in a hidden row to measure widths.
    first.get_by_text("Secret camp by the lake").filter(visible=True).first.wait_for()
    second.get_by_label("Entry").first.fill("Another note")
    second.get_by_role("button", name="Save entry").click()
    second.get_by_text("Another note").filter(visible=True).first.wait_for()
    assert second.get_by_text("Secret camp by the lake").count() == 0


def test_first_aid_answer_shows_steps_and_sources(visitor):
    page = visitor()
    page.get_by_role("tab", name="First aid").click()
    question = page.locator("textarea:visible").first
    question.fill("chest pain and trouble breathing")
    question.press("Enter")
    page.get_by_text("Call 112 / your local emergency number now.").wait_for()
    page.get_by_text("Sources", exact=True).last.wait_for()
