"""Navigation benchmarks on SYNTHETIC GPS noise laid over a real route geometry.

Run: python -m benchmarks.bench_navigation

Noise is time-correlated (AR(1)) plus a white part and outlier spikes, because real GPS error is
not white. It is still a model, not recorded GPS error: the numbers compare methods, they do not
predict field accuracy. Filter and matcher parameters were set using seeds 0-19, not the seeds
reported here. The "none" scenario has no noise and shows the bias each method adds by itself.
"gates only" keeps the received positions of the accepted fixes, so compare RMSE against it.
"""

from __future__ import annotations

import json
import math
import platform
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from trailhead.config import OFF_ROUTE_ENTER_M, OFF_ROUTE_EXIT_M, ROUTES_DIR
from trailhead.core.filtering import FilterConfig, Fix, filter_track, track_distance_m
from trailhead.core.geo import LocalProjection, bearing_deg, haversine_m
from trailhead.core.matching import RouteMatcher
from trailhead.core.models import TrackPoint
from trailhead.core.offroute import OffRouteDetector
from trailhead.core.synthetic import (
    SCENARIOS,
    Noise,
    noisy_fixes,
    position_at,
    walk_distances,
)
from trailhead.services.gpx_io import load_gpx

ROUTE_PATH = ROUTES_DIR / "trento-loop.gpx"
RESULTS_PATH = Path(__file__).resolve().parent / "results" / "navigation.json"
SEEDS = tuple(range(100, 110))
STOP_S = 300


def make_route(latlon: Sequence[tuple[float, float]]) -> list[TrackPoint]:
    """Route points with cumulative distance; elevation is unused here and left at 0."""
    points, dist = [], 0.0
    for i, (lat, lon) in enumerate(latlon):
        if i:
            dist += haversine_m(*latlon[i - 1], lat, lon)
        points.append(TrackPoint(lat, lon, 0.0, dist))
    return points


def load_real_route() -> list[TrackPoint]:
    return list(load_gpx(ROUTE_PATH, fetch_missing_elevation=False, fetch_pois=False).points)


def out_and_back(route: Sequence[TrackPoint], turn_m: float) -> list[TrackPoint]:
    out = [(p.lat, p.lon) for p in route if p.dist_m <= turn_m]
    return make_route(out + out[-2::-1])


def _rmse_m(fixes: Sequence[Fix], truth: dict[float, tuple[float, float]]) -> float:
    return math.sqrt(np.mean([haversine_m(f.lat, f.lon, *truth[f.t_s]) ** 2 for f in fixes]))


def bench_filtering(route: list[TrackPoint]) -> dict:
    dist = walk_distances(route, 1.0, STOP_S)
    lat, lon = position_at(route, dist)
    # A stop is the run of identical true distances; its first tick is the arrival.
    stopped = np.flatnonzero(np.diff(dist) == 0)
    stop_from, stop_to = float(stopped[0]), float(stopped[-1] + 1)
    truth_m = track_distance_m(
        [Fix(k, a, b) for k, (a, b) in enumerate(zip(lat, lon, strict=True))]
    )
    truth = {float(k): (float(lat[k]), float(lon[k])) for k in range(len(dist))}
    variants = {
        "forward Kalman": (FilterConfig(), False),
        "Kalman + RTS": (FilterConfig(), True),
        "Kalman + RTS, no stop clamp": (FilterConfig(stop_min_s=math.inf), True),
    }

    def measure(fixes: Sequence[Fix]) -> dict[str, float]:
        stop = [f for f in fixes if stop_from <= f.t_s <= stop_to]
        return {
            "distance_error_pct": 100 * (track_distance_m(fixes) - truth_m) / truth_m,
            "rmse_m": _rmse_m(fixes, truth),
            "stop_phantom_m": track_distance_m(stop),
        }

    results = {}
    for scenario, noise in SCENARIOS.items():
        runs: dict[str, list[dict[str, float]]] = {}
        for seed in SEEDS:
            fixes = noisy_fixes(lat, lon, 1.0, noise, np.random.default_rng(seed))
            runs.setdefault("raw", []).append(measure(fixes))
            # Ablation: outlier rejection alone, positions left as received.
            kept = {f.t_s for f in filter_track(fixes).points}
            gated = [f for f in fixes if f.t_s in kept]
            runs.setdefault("gates only", []).append(measure(gated))
            for name, (config, smooth) in variants.items():
                result = filter_track(fixes, config, smooth)
                row = measure(result.points)
                row["rejected_pct"] = 100 * len(result.rejected) / len(fixes)
                runs.setdefault(name, []).append(row)
        results[scenario] = {name: summarise(rows) for name, rows in runs.items()}
    return {"truth_distance_m": truth_m, "stop_s": STOP_S, "scenarios": results}


def nearest_vertex(route: Sequence[TrackPoint], lat: float, lon: float) -> float:
    """The old prototype's snapping, kept only as a baseline."""
    return min(route, key=lambda p: haversine_m(lat, lon, p.lat, p.lon)).dist_m


def bench_matching(route: list[TrackPoint]) -> dict:
    dt_s = 5.0
    noise = Noise(6.0, 60.0, 2.0, 0.0)
    routes = {"loop": route, "out-and-back": out_and_back(route, 1200.0)}
    results = {}
    for route_name, points in routes.items():
        matcher = RouteMatcher(points)
        dist = walk_distances(points, dt_s)
        lat, lon = position_at(points, dist)
        heading = true_headings(points, matcher, lat, lon, dist)
        runs: dict[str, list[dict[str, float]]] = {}
        for seed in SEEDS:
            rng = np.random.default_rng(seed)
            fixes = noisy_fixes(lat, lon, dt_s, noise, rng)
            noisy_heading = heading + rng.normal(0, 30, len(heading))
            estimates = {
                "nearest vertex (old)": [nearest_vertex(points, f.lat, f.lon) for f in fixes],
                "segment + continuity": _track_matches(matcher, fixes, None),
                "segment + continuity + heading": _track_matches(matcher, fixes, noisy_heading),
            }
            for name, estimate in estimates.items():
                error = np.abs(np.array(estimate) - dist)
                jumps = np.abs(np.diff(estimate)) / points[-1].dist_m
                runs.setdefault(name, []).append(
                    {
                        "mean_abs_error_m": float(error.mean()),
                        "max_jump_pct": 100 * float(jumps.max()),
                        "jumps_over_25pct": float((jumps > 0.25).sum()),
                    }
                )
        results[route_name] = {name: summarise(rows) for name, rows in runs.items()}
    return results


def true_headings(
    route: Sequence[TrackPoint],
    matcher: RouteMatcher,
    lat: np.ndarray,
    lon: np.ndarray,
    dist: np.ndarray,
) -> np.ndarray:
    """Course of the segment being walked at each true position."""
    out = []
    for a, b, d in zip(lat, lon, dist, strict=True):
        k = matcher.match(a, b, prev_dist_m=d).segment_index
        p, q = route[k], route[k + 1]
        out.append(bearing_deg(p.lat, p.lon, q.lat, q.lon))
    return np.array(out)


def _track_matches(
    matcher: RouteMatcher, fixes: Sequence[Fix], headings: np.ndarray | None
) -> list[float]:
    prev, out = None, []
    for k, fix in enumerate(fixes):
        match = matcher.match(
            fix.lat,
            fix.lon,
            prev_dist_m=prev,
            accuracy_m=fix.accuracy_m,
            heading_deg=None if headings is None else float(headings[k]),
        )
        prev = match.dist_m
        out.append(prev)
    return out


def excursion(
    route: list[TrackPoint], matcher: RouteMatcher, start_frac: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Walk the route, leaving it outwards to 120 m for a minute. Returns lat, lon, true offset."""
    dist = walk_distances(route, 1.0)
    lat, lon = position_at(route, dist)
    projection = LocalProjection(float(lat.mean()), float(lon.mean()))
    x, y = projection.to_xy(lat, lon)
    start = int(start_frac * len(dist))
    outward = np.array([x[start + 120], y[start + 120]])
    outward /= np.linalg.norm(outward)
    k = np.arange(len(dist)) - start
    lateral = np.clip(np.minimum(k, 300 - k) * 1.0, 0.0, 120.0)
    lat, lon = projection.to_latlon(x + lateral * outward[0], y + lateral * outward[1])
    offset = np.array([matcher.match(a, b).offset_m for a, b in zip(lat, lon, strict=True)])
    return lat, lon, offset


def bench_offroute(route: list[TrackPoint]) -> dict:
    matcher = RouteMatcher(route)
    results = {}
    for scenario in ("nominal", "poor"):
        runs: dict[str, list[dict[str, float]]] = {}
        for seed in SEEDS:
            rng = np.random.default_rng(seed)
            lat, lon, truth = excursion(route, matcher, float(rng.uniform(0.15, 0.7)))
            if truth.max() <= OFF_ROUTE_ENTER_M:
                raise RuntimeError(f"seed {seed}: excursion never leaves the route")
            fixes = noisy_fixes(lat, lon, 1.0, SCENARIOS[scenario], rng)
            detector = OffRouteDetector()
            prev = None
            alarms: dict[str, list[bool]] = {"threshold only": [], "hysteresis + dwell": []}
            for fix in fixes:
                match = matcher.match(fix.lat, fix.lon, prev_dist_m=prev, accuracy_m=fix.accuracy_m)
                prev = match.dist_m
                alarms["threshold only"].append(match.offset_m > OFF_ROUTE_ENTER_M)
                state = detector.update(fix.t_s, match.offset_m, fix.accuracy_m)
                alarms["hysteresis + dwell"].append(state.status == "off_route")
            for name, series in alarms.items():
                runs.setdefault(name, []).append(score_alarms(np.array(series), truth))
        results[scenario] = {name: summarise(rows) for name, rows in runs.items()}
    return results


def score_alarms(alarm: np.ndarray, truth_offset: np.ndarray) -> dict[str, float]:
    """1 Hz series. Delay counts from the first true crossing of the entry threshold."""
    crossed = int(np.argmax(truth_offset > OFF_ROUTE_ENTER_M))
    onsets = np.flatnonzero(alarm & ~np.roll(alarm, 1))
    after = np.flatnonzero(alarm[crossed:] & (truth_offset[crossed:] > OFF_ROUTE_EXIT_M))
    row = {
        "missed": float(after.size == 0),
        "false_alarms": float((truth_offset[onsets] <= OFF_ROUTE_EXIT_M).sum()),
        "alarm_episodes": float(onsets.size),
    }
    if after.size:
        row["delay_s"] = float(after[0])
    return row


def bench_latency(queries: int = 1000) -> dict:
    """Wall-clock cost per query on a 10k-point synthetic trail (hardware dependent)."""
    rng = np.random.default_rng(SEEDS[0])
    heading = np.cumsum(rng.normal(0, 0.3, 10_000))
    projection = LocalProjection(46.0, 11.0)
    lat, lon = projection.to_latlon(np.cumsum(5 * np.sin(heading)), np.cumsum(5 * np.cos(heading)))
    route = make_route(list(zip(lat.tolist(), lon.tolist(), strict=True)))
    matcher = RouteMatcher(route)
    picks = rng.integers(0, len(route), queries)

    def timed(run, items) -> dict[str, float]:
        times = []
        for i in items:
            start = time.perf_counter()
            run(route[i])
            times.append(1000 * (time.perf_counter() - start))
        return {
            "p50_ms": float(np.percentile(times, 50)),
            "p95_ms": float(np.percentile(times, 95)),
        }

    return {
        "route_points": len(route),
        "segment + continuity": timed(
            lambda p: matcher.match(p.lat + 1e-4, p.lon, prev_dist_m=p.dist_m), picks
        ),
        "nearest vertex (old)": timed(
            lambda p: nearest_vertex(route, p.lat + 1e-4, p.lon), picks[:50]
        ),
    }


def summarise(rows: list[dict[str, float]]) -> dict[str, dict[str, float]]:
    out = {}
    for key in sorted({k for row in rows for k in row}):
        values = np.array([row[key] for row in rows if key in row])
        out[key] = {
            "mean": float(values.mean()),
            "sd": float(values.std(ddof=1)) if values.size > 1 else 0.0,
            "min": float(values.min()),
            "max": float(values.max()),
            "n": int(values.size),
        }
    return out


def _table(title: str, columns: dict[str, str], rows: dict[str, dict]) -> str:
    lines = [
        f"\n### {title}\n",
        "| method | " + " | ".join(columns.values()) + " |",
        "|---" * (len(columns) + 1) + "|",
    ]
    for name, stats in rows.items():
        cells = [
            f"{stats[key]['mean']:.1f} ± {stats[key]['sd']:.1f}" if key in stats else "-"
            for key in columns
        ]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def markdown(results: dict) -> str:
    blocks = [
        f"SYNTHETIC noise over {ROUTE_PATH.name}; mean ± sd over {len(SEEDS)} seeds.",
    ]
    filtering = results["filtering"]
    for scenario, rows in filtering["scenarios"].items():
        blocks.append(
            _table(
                f"Filtering, {scenario} noise (1 Hz, {filtering['stop_s']} s stop, "
                f"true length {filtering['truth_distance_m']:.0f} m)",
                {
                    "distance_error_pct": "distance error %",
                    "rmse_m": "RMSE m",
                    "stop_phantom_m": "distance while stopped m",
                    "rejected_pct": "rejected %",
                },
                rows,
            )
        )
    for route_name, rows in results["matching"].items():
        blocks.append(
            _table(
                f"Progress along the route, {route_name} (one fix per 5 s)",
                {
                    "mean_abs_error_m": "mean abs error m",
                    "max_jump_pct": "max jump % of route",
                    "jumps_over_25pct": "jumps > 25 %",
                },
                rows,
            )
        )
    for scenario, rows in results["offroute"].items():
        blocks.append(
            _table(
                f"Off-route detection, {scenario} noise",
                {
                    "delay_s": "delay s",
                    "false_alarms": "false alarms",
                    "alarm_episodes": "alarm episodes (ideal 1)",
                    "missed": "missed (fraction)",
                },
                rows,
            )
        )
    latency = results["latency"]
    blocks.append(f"\n### Match latency, {latency['route_points']} points\n")
    blocks.append("| method | p50 ms | p95 ms |\n|---|---|---|")
    for name, stats in latency.items():
        if name != "route_points":
            blocks.append(f"| {name} | {stats['p50_ms']:.2f} | {stats['p95_ms']:.2f} |")
    return "\n".join(blocks)


def main() -> None:
    route = load_real_route()
    results = {
        "data": "synthetic noise over real route geometry",
        "route": ROUTE_PATH.name,
        "seeds": list(SEEDS),
        "python": platform.python_version(),
        "noise_models": {name: vars(noise) for name, noise in SCENARIOS.items()},
        "filtering": bench_filtering(route),
        "matching": bench_matching(route),
        "offroute": bench_offroute(route),
        "latency": bench_latency(),
    }
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write(markdown(results) + "\n")


if __name__ == "__main__":
    main()
