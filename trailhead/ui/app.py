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
HEADER = f"""
<header class="th-header">
  <h1>Trailhead</h1>
  <p>Plan a hike, walk it with live guidance, and look up first aid. Everything is
  computed by this app: no accounts and no cloud AI.</p>
  <nav><a href="{REPO_URL}">Source</a> ·
  <a href="{REPO_URL}/blob/main/docs/RESEARCH.md">Research behind it</a> · v{__version__}</nav>
</header>"""


FOOTER = """
<footer class="th-note">Places © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap
contributors</a>. Heights by <a href="https://open-meteo.com/">Open-Meteo</a> (CC BY 4.0).
Not a safety device: carry a map and know how to call for help.</footer>"""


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
        gr.HTML(HEADER)
        with gr.Tabs():
            with gr.Tab("Map & route"):
                trek = tab_trek.build(session)
            with gr.Tab("First aid"):
                tab_first_aid.build()
            with gr.Tab("Journal"):
                tab_journal.build(session)
            with gr.Tab("GPS lab"):
                tab_lab.build()
        gr.HTML(FOOTER)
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
