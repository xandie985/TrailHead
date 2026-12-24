"""Geotagged journal and trek report."""

from __future__ import annotations

from typing import Any

import gradio as gr

from trailhead.ai import asr
from trailhead.ai.story import build_story
from trailhead.storage.session import SessionError
from trailhead.ui import render
from trailhead.ui.files import save_js
from trailhead.ui.state import UserSession

HEADERS = ["Time (UTC)", "Position", "Distance", "Entry"]


def _entries(user: UserSession | None) -> str:
    rows = [
        [
            entry.created_at[:16].replace("T", " "),
            f"{entry.lat:.5f}, {entry.lon:.5f}",
            render.fmt_km(entry.dist_m or 0.0),
            entry.text,
        ]
        for entry in (user.store.journal if user else ())
    ]
    return render.table(
        HEADERS, rows, "No entries yet. Write the first one and it gets your position on the route."
    )


def build(session: gr.State) -> None:
    voice = asr.asr_available()
    with gr.Row(elem_classes="th-columns"):
        with gr.Column(scale=3, min_width=320):
            gr.Markdown(
                "## Trail journal\nOnly you can see your entries. They are lost when you leave, so "
                "download them to keep them."
            )
            text = gr.Textbox(
                label="Entry",
                lines=4,
                max_length=2000,
                placeholder="What did you see, eat or get wrong?",
            )
            audio = gr.Audio(
                sources=["microphone"], type="filepath", label="Voice entry", visible=voice
            )
            if not voice:
                gr.Markdown(
                    "Voice entries are off here. They need the optional speech model.",
                    elem_classes="th-note",
                )
            with gr.Row():
                save = gr.Button("Save entry", variant="primary", min_width=110)
                clear = gr.Button("Clear", min_width=70)
                export = gr.Button("Download", min_width=100)
            data_text = gr.Textbox(elem_classes="th-hidden", show_label=False)
        with gr.Column(scale=5, min_width=320):
            gr.Markdown("## Entries")
            table = gr.HTML(_entries(None), padding=False)
            gr.Markdown("## Trek report\nBuilt from your route and entries.")
            with gr.Row(elem_classes="th-controls"):
                style = gr.Radio(
                    [("Summary", "summary"), ("Post", "post")],
                    value="summary",
                    show_label=False,
                    container=False,
                )
                write = gr.Button("Write report", min_width=130)
            story = gr.Markdown(elem_classes="th-page")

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
        return user, _entries(user), "", None

    def clear_entries(user: UserSession) -> tuple[Any, ...]:
        user.store.clear_journal()
        return user, _entries(user)

    def export_data(user: UserSession) -> str:
        return user.store.to_json()

    def write_report(chosen: str, user: UserSession) -> str:
        return build_story(user.route, user.store.journal, chosen).markdown

    save.click(add_entry, [text, audio, session], [session, table, text, audio])
    clear.click(clear_entries, session, [session, table])
    export.click(export_data, session, data_text).success(
        None, data_text, None, js=save_js("trailhead-journal.json", "application/json")
    )
    write.click(write_report, [style, session], story)
