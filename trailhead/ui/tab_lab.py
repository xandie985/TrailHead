"""Shows what the GPS filter does, on synthetic error with a known true path."""

from __future__ import annotations

from collections import Counter

import gradio as gr
import numpy as np
import plotly.graph_objects as go

from trailhead.core import synthetic
from trailhead.core.filtering import Fix, filter_track, track_distance_m
from trailhead.core.geo import LocalProjection
from trailhead.ui import render
from trailhead.ui.tab_trek import bundled_routes

STOP_S = 300
SCENARIOS = {"Open sky": "nominal", "Forest or gorge": "poor"}

INTRO = f"""## Why recorded hikes come out too long
Every GPS fix is a few metres off. Adding up the steps between fixes counts that jitter as walking,
even while you rest. Here a hiker walks the example route with **simulated** GPS error and a
{STOP_S // 60}-minute rest. The filter rejects impossible fixes, smooths the rest and collapses the
stop."""
CAVEAT = "The error is simulated: this shows how the method behaves, not its accuracy outdoors."
TRUE_COLOR, RAW_COLOR, FILTERED_COLOR = "#18221d", "#d9826a", "#0b63ce"


def run(scenario: str, seed: float) -> tuple[str, go.Figure]:
    route = next(iter(bundled_routes().values()))
    dist = synthetic.walk_distances(route.points, 1.0, STOP_S)
    lat, lon = synthetic.position_at(route.points, dist)
    rng = np.random.default_rng(int(seed))
    raw = synthetic.noisy_fixes(lat, lon, 1.0, synthetic.SCENARIOS[SCENARIOS[scenario]], rng)
    truth = [Fix(k, a, b) for k, (a, b) in enumerate(zip(lat, lon, strict=True))]
    result = filter_track(raw)

    true_m = track_distance_m(truth)
    rejected = Counter(reason for _, reason in result.rejected)
    detail = ", ".join(f"{count} by {reason}" for reason, count in rejected.most_common())
    summary = render.compare_bars(
        [
            ("True distance", true_m, render.fmt_km(true_m), TRUE_COLOR),
            (
                "Raw GPS",
                result.raw_distance_m,
                _with_error(result.raw_distance_m, true_m),
                RAW_COLOR,
            ),
            (
                "Filtered",
                result.filtered_distance_m,
                _with_error(result.filtered_distance_m, true_m),
                FILTERED_COLOR,
            ),
        ]
    )
    summary += (
        f'<p class="th-muted">{len(result.rejected)} of {len(raw)} fixes rejected'
        f"{f' ({detail})' if detail else ''}.</p>"
    )
    return summary, _figure(raw, result.points, truth)


def _with_error(value_m: float, true_m: float) -> str:
    return f"{render.fmt_km(value_m)} ({100 * (value_m - true_m) / true_m:+.0f} %)"


def _figure(raw: list[Fix], filtered: list[Fix], truth: list[Fix]) -> go.Figure:
    projection = LocalProjection(truth[0].lat, truth[0].lon)
    fig = go.Figure()
    for name, fixes, color, width in (
        ("Raw GPS", raw, RAW_COLOR, 1),
        ("Filtered", filtered, FILTERED_COLOR, 3),
        ("True path", truth, TRUE_COLOR, 1.5),
    ):
        xy = [projection.to_xy(f.lat, f.lon) for f in fixes]
        fig.add_scatter(
            x=[p[0] for p in xy],
            y=[p[1] for p in xy],
            name=name,
            mode="lines",
            line={"color": color, "width": width},
            hoverinfo="skip",
        )
    render.style_chart(fig, "m", "m", height=480)
    fig.update_yaxes(scaleanchor="x")
    fig.update_layout(showlegend=True, legend={"orientation": "h", "y": 1.08})
    return fig


def build(tab: gr.Tab) -> None:
    gr.Markdown(INTRO)
    with gr.Row(elem_classes="th-controls"):
        scenario = gr.Radio(
            list(SCENARIOS), value="Forest or gorge", show_label=False, container=False
        )
        again = gr.Button("Try another walk", min_width=150)
    seed = gr.State(1)
    summary = gr.HTML(padding=False)
    plot = gr.Plot(show_label=False, elem_classes="th-chart")
    gr.Markdown(CAVEAT, elem_classes="th-note")
    outputs = [summary, plot]
    # Runs when the tab is first opened, so nobody meets an empty chart.
    tab.select(run, [scenario, seed], outputs)
    scenario.change(run, [scenario, seed], outputs)
    again.click(lambda n: n % 50 + 1, seed, seed).then(run, [scenario, seed], outputs)
