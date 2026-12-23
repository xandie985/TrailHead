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

INTRO = f"""### Why recorded hikes come out too long
Each GPS fix is a few metres off, so adding up the steps between fixes counts the jitter as
walking, even while you rest. This walks the first example route with **synthetic** GPS error and
a {STOP_S // 60}-minute rest halfway, then cleans the track: implausible fixes are rejected, a
Kalman filter and backward smoother estimate the path, and rests collapse to one point.

The error is simulated, so this shows how the method behaves, not how accurate it is outdoors."""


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
    summary = render.stats(
        [
            ("True distance", render.fmt_km(true_m)),
            ("Raw GPS", _with_error(result.raw_distance_m, true_m)),
            ("After filtering", _with_error(result.filtered_distance_m, true_m)),
            (f"Fixes rejected ({detail or 'none'})", f"{len(result.rejected)} of {len(raw)}"),
        ]
    )
    return summary, _figure(raw, result.points, truth)


def _with_error(value_m: float, true_m: float) -> str:
    return f"{render.fmt_km(value_m)} ({100 * (value_m - true_m) / true_m:+.0f} %)"


def _figure(raw: list[Fix], filtered: list[Fix], truth: list[Fix]) -> go.Figure:
    projection = LocalProjection(truth[0].lat, truth[0].lon)
    fig = go.Figure()
    for name, fixes, color, width in (
        ("Raw GPS", raw, "#f87171", 1),
        ("Filtered", filtered, "#38bdf8", 2.5),
        ("True path", truth, "#f3f4f6", 1.5),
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
    render.style_chart(fig, "metres east", "metres north", height=520)
    fig.update_yaxes(scaleanchor="x")
    fig.update_layout(showlegend=True, legend={"orientation": "h", "y": 1.08})
    return fig


def build() -> None:
    gr.Markdown(INTRO)
    with gr.Row():
        scenario = gr.Radio(list(SCENARIOS), value="Forest or gorge", label="Signal")
        seed = gr.Slider(1, 50, value=1, step=1, label="Random walk number")
        go_button = gr.Button("Run", variant="primary")
    summary = gr.HTML()
    plot = gr.Plot(show_label=False)
    go_button.click(run, [scenario, seed], [summary, plot])
