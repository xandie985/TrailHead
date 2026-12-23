"""Geotagged journal and trek report."""

from __future__ import annotations

from typing import Any

import gradio as gr

from trailhead.ai import asr
from trailhead.ai.story import build_story
from trailhead.storage.session import SessionError
from trailhead.ui.files import write_download
from trailhead.ui.render import fmt_km
from trailhead.ui.state import UserSession

HEADERS = ["Time (UTC)", "Position", "Distance", "Entry"]


def _rows(user: UserSession) -> list[list[str]]:
    return [
        [
            entry.created_at[:16].replace("T", " "),
            f"{entry.lat:.5f}, {entry.lon:.5f}",
            fmt_km(entry.dist_m or 0.0),
            entry.text,
        ]
        for entry in user.store.journal
    ]


def build(session: gr.State) -> None:
    voice = asr.asr_available()
    with gr.Row():
        with gr.Column(min_width=320):
            gr.Markdown(
                "### Write or record\nEntries get your current position on the route. They live "
                "in this browser session only: nobody else can see them, and they are gone when "
                "you leave. Download them to keep them."
            )
            text = gr.Textbox(label="Entry", lines=3, max_length=2000)
            audio = gr.Audio(
                sources=["microphone"], type="filepath", label="Voice entry", visible=voice
            )
            if not voice:
                gr.Markdown(
                    "Voice entries need a speech model, which is not installed here "
                    "(see `requirements-ai.txt`)."
                )
            with gr.Row():
                save = gr.Button("Save entry", variant="primary", size="sm")
                clear = gr.Button("Clear journal", size="sm")
                export = gr.DownloadButton("Download my data", size="sm")
        with gr.Column(min_width=320):
            gr.Markdown("### Entries")
            table = gr.Dataframe(headers=HEADERS, interactive=False, wrap=True)
    gr.Markdown("### Trek report")
    with gr.Row():
        style = gr.Radio([("Summary", "summary"), ("Post", "post")], value="summary", label="Style")
        write = gr.Button("Write report", variant="primary", size="sm")
    story = gr.Markdown()

    def add_entry(note: str, recording: str | None, user: UserSession) -> tuple[Any, ...]:
        origin = "typed"
        if recording:
            try:
                note, origin = asr.transcribe(recording), "voice"
            except asr.AsrUnavailable as error:
                raise gr.Error(f"Could not transcribe the recording: {error}") from error
        last = user.nav.last
        here = last or user.route.points[0]
        try:
            user.store.add_journal(
                note,
                here.lat,
                here.lon,
                ele=last.hud.ele_m if last else None,
                dist_m=last.hud.dist_m if last else 0.0,
                origin=origin,
            )
        except SessionError as error:
            raise gr.Error(str(error)) from error
        return user, _rows(user), "", None

    def clear_entries(user: UserSession) -> tuple[Any, ...]:
        user.store.clear_journal()
        return user, []

    def export_data(user: UserSession) -> str:
        return write_download("trailhead-journal.json", user.store.to_json())

    def write_report(chosen: str, user: UserSession) -> str:
        return build_story(user.route, user.store.journal, chosen).markdown

    save.click(add_entry, [text, audio, session], [session, table, text, audio])
    clear.click(clear_entries, session, [session, table])
    export.click(export_data, session, export)
    write.click(write_report, [style, session], story)
