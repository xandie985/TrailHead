"""Assembles the interface and the web server."""

from __future__ import annotations

import os

import gradio as gr
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from trailhead import __version__, config
from trailhead.services.gpx_io import CACHE_DIR
from trailhead.ui import tab_first_aid, tab_journal, tab_lab, tab_trek
from trailhead.ui.files import UPLOAD_DIR, start_cleaner
from trailhead.ui.guard import RequestGuard
from trailhead.ui.state import UserSession

REPO_URL = "https://github.com/xandie985/TrailHead"
LOGO = """<svg viewBox="0 0 48 48" width="36" height="36" aria-hidden="true">
<path d="M4 38 18 13l7 10 5-7 14 22Z" fill="#eef0e8"/>
<path d="M23 38c9-5-7-8 0-12.5S21 20 18 13" fill="none" stroke="#e2571c" stroke-width="2.6"
 stroke-linecap="round"/><circle cx="18" cy="13" r="3" fill="#ffb020"/></svg>"""
HEADER = f"""
<header class="th-header">
  <div class="th-brand">{LOGO}<div><h1>Trailhead</h1>
  <p>Trail guidance that works without a signal</p></div></div>
  <nav aria-label="Project">
    <a href="{REPO_URL}/tree/main/app">Android app</a>
    <a href="{REPO_URL}/blob/main/docs/RESEARCH.md">Research</a>
    <a href="{REPO_URL}">Source code</a>
  </nav>
</header>"""


FOOTER = f"""
<footer class="th-footer">
  <p><strong>Not a safety device.</strong> Carry a map and know how to call for help.</p>
  <p>Places © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>.
  Heights by <a href="https://open-meteo.com/">Open-Meteo</a> (CC BY 4.0). Version {__version__}.</p>
</footer>"""


def _head() -> str:
    """Local assets only, so the page needs no other host. The version busts browser caches."""
    v = f"?v={__version__}"
    static = config.STATIC_URL
    vendor = f"{static}/vendor"
    return (
        f'<link rel="stylesheet" href="{vendor}/leaflet/leaflet.css{v}">'
        f'<link rel="stylesheet" href="{static}/app.css{v}">'
        f'<script src="{vendor}/leaflet/leaflet.js{v}"></script>'
        f'<script src="{vendor}/protomaps-leaflet/protomaps-leaflet.js{v}"></script>'
        f'<script src="{static}/map.js{v}"></script>'
    )


def build_blocks() -> gr.Blocks:
    with gr.Blocks(title="Trailhead", analytics_enabled=False) as blocks:
        # Built per visitor on load: a default instance here would be a shared template.
        session = gr.State(None)
        gr.HTML(HEADER, padding=False)
        with gr.Tabs():
            trek = tab_trek.build(session)
            with gr.Tab("First aid"):
                tab_first_aid.build()
            with gr.Tab("Journal"):
                tab_journal.build(session)
            with gr.Tab("GPS lab") as lab:
                tab_lab.build(lab)
        gr.HTML(FOOTER, padding=False)
        fn, inputs, outputs = trek["load"]
        blocks.load(UserSession, None, session).then(fn, inputs, outputs)
        blocks.load(None, None, None, js=tab_trek.INIT_JS)
    return blocks


def create_app() -> FastAPI:
    # A folder of our own, so that cleaning it cannot touch another app's files.
    os.environ["GRADIO_TEMP_DIR"] = str(UPLOAD_DIR)
    start_cleaner((UPLOAD_DIR, CACHE_DIR))
    app = FastAPI(title="Trailhead", docs_url=None, redoc_url=None)
    app.add_middleware(RequestGuard)
    app.mount(config.STATIC_URL, StaticFiles(directory=config.STATIC_DIR), name="static")
    return gr.mount_gradio_app(
        app,
        build_blocks().queue(default_concurrency_limit=8, max_size=100),
        path="/",
        head=_head(),
        max_file_size=config.MAX_GPX_BYTES,
        ssr_mode=False,
        show_error=False,
        footer_links=[],
    )
