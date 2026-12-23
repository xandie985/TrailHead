"""Localhost server and browser for the map tests. Nothing here touches the network."""

from __future__ import annotations

import base64
import re
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from pmtiles_fixture import build_pmtiles
from sample_route import BBOX

ROOT = Path(__file__).resolve().parents[2]
BLANK_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M/wHwAEBgIApD5fRAAAAABJRU5ErkJggg=="
)


class _Handler(SimpleHTTPRequestHandler):
    """Static files plus the single-range requests that PMTiles needs."""

    basemap = b""

    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        if self.path != "/fixtures/test.pmtiles":
            super().do_GET()
            return
        match = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range", ""))
        body = self.basemap
        if match:
            start, end = int(match[1]), min(int(match[2]), len(body) - 1)
            body = body[start : end + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(self.basemap)}")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="session")
def base_url():
    _Handler.basemap = build_pmtiles(BBOX)
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Handler, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def _chromium_path() -> str | None:
    preferred = Path("/opt/pw-browsers/chromium")
    if preferred.is_file():
        return str(preferred)
    found = sorted(Path("/opt/pw-browsers").glob("chromium-*/chrome-linux*/chrome"))
    return str(found[-1]) if found else None


@pytest.fixture(scope="session")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        try:
            chromium = playwright.chromium.launch(executable_path=_chromium_path())
        except sync_api.Error as error:
            pytest.skip(f"no usable Chromium: {error}")
        yield chromium
        chromium.close()


@pytest.fixture
def open_page(browser, base_url):
    """Factory for a harness page that records, and never performs, outside requests."""
    contexts = []

    def _open(**context_options):
        context = browser.new_context(
            **{"viewport": {"width": 1000, "height": 700}, **context_options}
        )
        contexts.append(context)
        page = context.new_page()
        page.set_default_timeout(8000)
        page.external = []
        page.errors = []
        page.on("pageerror", lambda error: page.errors.append(str(error)))

        def guard(route):
            url = route.request.url
            if url.startswith(base_url):
                route.continue_()
                return
            page.external.append(url)
            if url.startswith("https://tile.openstreetmap.org/"):
                route.fulfill(body=BLANK_PNG, content_type="image/png")
            else:
                route.abort()

        context.route(re.compile(r"^https?://"), guard)
        page.goto(f"{base_url}/tests/browser/harness.html")
        return page

    yield _open
    for context in contexts:
        context.close()
