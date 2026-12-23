"""Planning engine benchmarks: `python -m benchmarks.bench_planning`.

Prints a markdown report and writes `benchmarks/results/planning.json`. The elevation and
timing numbers come from the bundled Trento loop; the stage-split comparison uses
seeded synthetic routes. Neither has ground truth, so this measures consistency between
methods, not accuracy.
"""

from __future__ import annotations

import json
import random
import statistics
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np

from trailhead.core.elevation import gain_loss, smooth_elevations
from trailhead.core.models import Poi, Route, RouteStats, TrackPoint
from trailhead.core.stages import StageConfig, plan_stages
from trailhead.core.timing import RouteTimer, leg_time_s
from trailhead.services.gpx_io import load_gpx

ROOT = Path(__file__).resolve().parent.parent
# The original track has no elevation; this is the same track with the elevation-API values
# the prototype cached, which it had already 5-point averaged once.
GPX_PATH = ROOT / "trailhead" / "data" / "routes" / "trento-loop.gpx"
RESULTS_PATH = ROOT / "benchmarks" / "results" / "planning.json"
SPACINGS_M = (2.0, 5.0, 10.0, 20.0, 30.0)
SYNTHETIC_ROUTES = 200
HOUR_M = 5000.0  # flat ground under Naismith


def load_profile(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Distance and elevation of the recorded track."""
    route = load_gpx(path, fetch_missing_elevation=False, fetch_pois=False)
    if not route.has_elevation:
        raise ValueError(f"{path} needs elevation")
    return np.array([p.dist_m for p in route.points]), np.array([p.ele for p in route.points])


def old_gain_loss(ele: Sequence[float]) -> tuple[float, float]:
    """The prototype's method: 5-point moving average, then a 2 m step threshold."""
    values = list(ele)
    smoothed = [statistics.fmean(values[max(0, i - 2) : i + 3]) for i in range(len(values))]
    gain = loss = 0.0
    last = smoothed[0]
    for value in smoothed[1:]:
        diff = value - last
        if abs(diff) >= 2.0:
            gain, loss, last = gain + max(diff, 0), loss + max(-diff, 0), value
    return gain, loss


def resample(dist: np.ndarray, ele: np.ndarray, spacing_m: float) -> tuple[np.ndarray, ...]:
    """Sample the same piecewise-linear profile every `spacing_m` metres."""
    new_dist = np.append(np.arange(0.0, dist[-1], spacing_m), dist[-1])
    return new_dist, np.interp(new_dist, dist, ele)


def spread(values: Sequence[float]) -> dict[str, float]:
    return {
        "min": min(values),
        "max": max(values),
        "spread_pct_of_median": 100 * (max(values) - min(values)) / statistics.median(values),
    }


def bench_elevation(dist: np.ndarray, ele: np.ndarray) -> dict:
    samplings = [("recorded", dist, ele)]
    samplings += [(f"{s:g} m", *resample(dist, ele, s)) for s in SPACINGS_M]
    rows = []
    for label, d, e in samplings:
        old_gain, old_loss = old_gain_loss(e)
        new_gain, new_loss = gain_loss(smooth_elevations(d, e))
        rows.append(
            {
                "sampling": label,
                "points": len(d),
                "old_gain_m": old_gain,
                "old_loss_m": old_loss,
                "new_gain_m": new_gain,
                "new_loss_m": new_loss,
            }
        )
    return {
        "rows": rows,
        "old_gain_spread": spread([r["old_gain_m"] for r in rows]),
        "new_gain_spread": spread([r["new_gain_m"] for r in rows]),
    }


def bench_timing(dist: np.ndarray, ele: np.ndarray) -> dict:
    points = [TrackPoint(0.0, 0.0, e, d) for d, e in zip(dist, ele, strict=True)]
    hours = {
        f"{model}, per segment": RouteTimer(points, model).total_s / 3600
        for model in ("naismith", "langmuir", "tobler")
    }
    gain, loss = gain_loss(smooth_elevations(dist, ele))
    hours["naismith, route totals"] = leg_time_s(float(dist[-1]), gain, loss, "naismith") / 3600
    return {"distance_km": float(dist[-1]) / 1000, "gain_m": gain, "hours": hours}


def synthetic_route(rng: random.Random) -> Route:
    """Flat route of 2-6 days with randomly placed huts no more than 7 h apart."""
    length = rng.uniform(12, 36) * HOUR_M
    huts: list[float] = []
    at = 0.0
    while (at := at + rng.uniform(1, 7) * HOUR_M) < length:
        huts.append(at)
    points = tuple(
        TrackPoint(46.0 + d / 111_195, 11.0, 0.0, d)
        for d in np.append(np.arange(0.0, length, 1000.0), length).tolist()
    )
    pois = tuple(Poi(str(i), 46.0, 11.0, "alpine_hut", "hut", "osm", 0, d) for i, d in
                 enumerate(huts))  # fmt: skip
    return Route("synthetic", points, (), pois, RouteStats(length, 0, 0, 0, 0, 0))


Pick = Callable[[list[float], float], float]


def greedy_cost(stops_h: list[float], total_h: float, pick: Pick, max_h: float) -> float:
    """Squared-deviation cost of choosing one day at a time."""
    cost, start = 0.0, 0.0
    while total_h - start > max_h + 1e-9:
        reachable = [t for t in stops_h if start < t <= start + max_h + 1e-9]
        end = pick(reachable, start)
        cost += (end - start - StageConfig().target_hours) ** 2
        start = end
    return cost + (total_h - start - StageConfig().target_hours) ** 2


def bench_stages() -> dict:
    config = StageConfig(model="naismith")
    target, max_h = config.target_hours, config.max_hours
    strategies: dict[str, Pick] = {
        "greedy_farthest": lambda stops, _: max(stops),
        "greedy_nearest_target": lambda stops, start: min(
            stops, key=lambda t: abs(t - start - target)
        ),
    }
    costs: dict[str, list[float]] = {name: [] for name in ("dynamic_programming", *strategies)}
    rng = random.Random(0)
    for _ in range(SYNTHETIC_ROUTES):
        route = synthetic_route(rng)
        plan = plan_stages(route, config)
        if not plan.feasible:
            raise RuntimeError("synthetic routes are built to need no bivouac")
        costs["dynamic_programming"].append(
            sum((s.time_s / 3600 - target) ** 2 for s in plan.stages)
        )
        timer = RouteTimer(route.points, "naismith")
        stops = [timer.time_at(p.dist_m) / 3600 for p in route.pois]
        for name, pick in strategies.items():
            costs[name].append(greedy_cost(stops, timer.total_s / 3600, pick, max_h))

    best = costs["dynamic_programming"]
    summary = {}
    for name, values in costs.items():
        summary[name] = {
            "mean_cost_h2": statistics.fmean(values),
            "median_cost_h2": statistics.median(values),
            "routes_worse_than_dp": sum(v > b + 1e-6 for v, b in zip(values, best, strict=True)),
            "routes_better_than_dp": sum(v < b - 1e-6 for v, b in zip(values, best, strict=True)),
        }
    return {
        "data": "synthetic",
        "routes": SYNTHETIC_ROUTES,
        "seed": 0,
        "target_h": target,
        "max_h": max_h,
        "strategies": summary,
    }


def report(results: dict) -> str:
    elevation, timing, stages = results["elevation"], results["timing"], results["stages"]
    lines = [
        "## Planning engine benchmarks",
        "",
        f"### Ascent vs sampling density (recorded route, {timing['distance_km']:.2f} km)",
        "",
        "| Sampling | Points | Old gain / loss (m) | New gain / loss (m) |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {r['sampling']} | {r['points']} | {r['old_gain_m']:.0f} / {r['old_loss_m']:.0f} "
        f"| {r['new_gain_m']:.0f} / {r['new_loss_m']:.0f} |"
        for r in elevation["rows"]
    ]
    old, new = elevation["old_gain_spread"], elevation["new_gain_spread"]
    spread_line = (
        f"Gain spread across samplings: old {old['spread_pct_of_median']:.1f}%, "
        f"new {new['spread_pct_of_median']:.1f}% of the median."
    )
    caveat = (
        "Rows resample one recorded profile. Its elevations were already 5-point averaged by "
        "the prototype, and there is no surveyed ground truth."
    )
    lines += [
        "",
        spread_line,
        caveat,
        "",
        "### Walking time (recorded route, no rests)",
        "",
        "| Model | Hours |",
        "|---|---|",
    ]
    lines += [f"| {name} | {hours:.2f} |" for name, hours in timing["hours"].items()]
    cost_line = (
        f"Cost is the sum of squared deviations from {stages['target_h']:g} h per day "
        f"(maximum {stages['max_h']:g} h); lower is better."
    )
    lines += [
        "",
        f"### Stage split cost ({stages['routes']} SYNTHETIC flat routes, seed {stages['seed']})",
        "",
        cost_line,
        "",
        "| Strategy | Mean cost (h^2) | Median | Routes worse than DP | Better than DP |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {name} | {s['mean_cost_h2']:.1f} | {s['median_cost_h2']:.1f} "
        f"| {s['routes_worse_than_dp']} | {s['routes_better_than_dp']} |"
        for name, s in stages["strategies"].items()
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    dist, ele = load_profile(GPX_PATH)
    results = {
        "route": GPX_PATH.name,
        "elevation": bench_elevation(dist, ele),
        "timing": bench_timing(dist, ele),
        "stages": bench_stages(),
    }
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write(report(results))


if __name__ == "__main__":
    main()
