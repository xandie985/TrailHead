"""First-aid lookup and chat."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import gradio as gr

from trailhead.ai import guide, llm, retrieval

EXAMPLES = [
    "My friend twisted her ankle and it is swollen",
    "Headache and nausea at 3,200 m",
    "Shivering a lot and slurring words after rain",
    "He was stung and his throat feels tight",
]


def _reply(message: str, history: list[Any], summarise: bool = False) -> Iterator[str]:
    yield from guide.stream_reply(message, history, generate=summarise)


def build() -> None:
    sections = {s.title: s for s in retrieval.load_guide().sections}
    with_model = llm.default_backend().available()
    gr.HTML(
        '<div class="th-alert th-alert--danger"><strong>Is someone in danger? Call '
        '<a href="tel:112">112</a> first.</strong> Your coordinates are on the Walk tab, under '
        "Emergency position.</div>",
        padding=False,
    )
    with gr.Row(elem_classes="th-columns"):
        with gr.Column(scale=5, min_width=320):
            gr.Markdown(
                "## Ask the first-aid guide\nAnswers are quoted word for word from a sourced guide. "
                "If nothing in it matches, you get no answer instead of a guess."
            )
            summarise = gr.Checkbox(
                label="Add a summary by the on-device language model", visible=with_model
            )
            gr.ChatInterface(
                _reply,
                # Extra inputs turn the example buttons into a table, so add them only if useful.
                additional_inputs=[summarise] if with_model else None,
                examples=[[text, False] for text in EXAMPLES] if with_model else EXAMPLES,
                chatbot=gr.Chatbot(
                    show_label=False, height=420, autoscroll=False, buttons=["copy"]
                ),
                textbox=gr.Textbox(
                    placeholder="What happened?",
                    show_label=False,
                    max_length=guide.MAX_QUERY_CHARS,
                ),
            )
        with gr.Column(scale=3, min_width=300):
            gr.Markdown("## Browse the guide")
            first = next(iter(sections))
            topic = gr.Dropdown(list(sections), label="Topic", value=first)
            page = gr.Markdown(guide.render_section(sections[first]), elem_classes="th-page")
            topic.change(
                lambda title: guide.render_section(sections[title]) if title else "", topic, page
            )
