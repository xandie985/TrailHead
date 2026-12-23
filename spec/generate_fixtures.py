"""Write the golden fixtures in spec/fixtures/ from the Python reference implementation.

Run from the repository root: `python -m spec.generate_fixtures`.

`EVALUATORS` maps each case's "function" name to a call into trailhead. The generator uses it to
compute the expected values and tests/test_golden.py uses it on the committed inputs.
"""

from __future__ import annotations

import dataclasses
import itertools
import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from trailhead import config
from trailhead.ai import guide, retrieval
from trailhead.core import elevation, filtering, geo, matching, offroute, stages, timing
from trailhead.core.models import Poi, Route, RouteStats, TrackPoint
from trailhead.services import gpx_io

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures"

# Absolute tolerances for floating-point values, chosen by the key that holds them.
# Integers, strings, booleans and nulls must match exactly.
TOLERANCES = {
    "lat": 1e-8,
    "lon": 1e-8,
    "latlngs": 1e-8,
    "latlon": 1e-8,
    "_m": 1e-3,
    "_s": 1e-3,
    "_deg": 1e-6,
    "default": 1e-6,
}

Json = Any
Evaluator = Callable[[Json, Json], Json]


def tolerance_for(key: str, tolerances: dict[str, float]) -> float:
    if key in tolerances:
        return tolerances[key]
    for suffix in ("_m", "_s", "_deg"):
        if key.endswith(suffix):
            return tolerances[suffix]
    return tolerances["default"]


def current_constants() -> dict[str, Json]:
    """Every tunable the spec names, read from the live modules."""
    filter_defaults = dataclasses.asdict(filtering.FilterConfig())
    stage_defaults = dataclasses.asdict(stages.StageConfig())
    stage_defaults["stop_types"] = list(stage_defaults["stop_types"])
    return {
        "geometry": {"EARTH_RADIUS_M": geo.EARTH_RADIUS_M},
        "elevation": {
            "SMOOTHING_WINDOW_M": elevation.SMOOTHING_WINDOW_M,
            "GAIN_THRESHOLD_M": elevation.GAIN_THRESHOLD_M,
        },
        "gpx_stats": {
            "MIN_ELE_M": gpx_io.MIN_ELE_M,
            "MAX_ELE_M": gpx_io.MAX_ELE_M,
            "MAX_ROUTE_M": gpx_io.MAX_ROUTE_M,
            "CHECKPOINT_INTERVAL_M": config.CHECKPOINT_INTERVAL_M,
        },
        "timing": {
            "FLAT_SPEED_MPS": timing.FLAT_SPEED_MPS,
            "ASCENT_S_PER_M": timing.ASCENT_S_PER_M,
            "LANGMUIR_S_PER_M": timing.LANGMUIR_S_PER_M,
            "OFF_PATH_FACTOR": timing.OFF_PATH_FACTOR,
            "MAX_ABS_SLOPE": timing.MAX_ABS_SLOPE,
            "_WINDOW_S": timing._WINDOW_S,
            "_MIN_WINDOWS": timing._MIN_WINDOWS,
            "_PACE_BOUNDS": list(timing._PACE_BOUNDS),
        },
        "matching": {
            name: getattr(matching, name)
            for name in (
                "DEFAULT_SIGMA_M",
                "MIN_SIGMA_M",
                "MAX_SIGMA_M",
                "TRANSITION_BETA_M",
                "BACKWARD_FACTOR",
                "TRANSITION_CAP",
                "HEADING_WEIGHT",
                "AMBIGUITY_COST",
                "PASS_GAP_M",
                "PASS_SLACK_M",
            )
        },
        "offroute": {
            "OFF_ROUTE_ENTER_M": config.OFF_ROUTE_ENTER_M,
            "OFF_ROUTE_EXIT_M": config.OFF_ROUTE_EXIT_M,
            "OFF_ROUTE_DWELL_S": config.OFF_ROUTE_DWELL_S,
            "NOMINAL_ACCURACY_M": offroute.NOMINAL_ACCURACY_M,
            "UNUSABLE_ACCURACY_FACTOR": offroute.UNUSABLE_ACCURACY_FACTOR,
            "MAX_GAP_S": offroute.MAX_GAP_S,
        },
        "filtering": filter_defaults,
        "stages": {
            **stage_defaults,
            "_BIVOUAC_STEP_S": stages._BIVOUAC_STEP_S,
            "_EPS_S": stages._EPS_S,
            "_SPLIT_STOP_TOLERANCE_M": stages._SPLIT_STOP_TOLERANCE_M,
            "WATER_TYPES": sorted(stages.WATER_TYPES),
            "EXIT_TYPES": sorted(stages.EXIT_TYPES),
        },
        "retrieval": {
            **{
                name: getattr(retrieval, name)
                for name in (
                    "K1",
                    "B",
                    "MIN_SCORE",
                    "MIN_COVERAGE",
                    "FULL_MATCH_MIN_SCORE",
                    "RELATIVE_CUTOFF",
                    "TITLE_WEIGHT",
                    "RED_FLAG_WEIGHT",
                )
            },
            "stop_words": sorted(retrieval._STOP_WORDS),
            "synonyms": [[p.pattern, expansion] for p, expansion in retrieval._SYNONYMS],
            "red_flag_patterns": [p.pattern for p in guide._RED_FLAGS],
        },
    }


# Evaluators ------------------------------------------------------------------------


def _points(rows: list[list[float]]) -> list[TrackPoint]:
    return [TrackPoint(*row) for row in rows]


def _haversine(inp: Json, _: Json) -> Json:
    return {"distance_m": geo.haversine_m(*inp["a"], *inp["b"])}


def _bearing(inp: Json, _: Json) -> Json:
    bearing = geo.bearing_deg(*inp["a"], *inp["b"])
    return {"bearing_deg": bearing, "compass": geo.compass_point(bearing)}


def _compass(inp: Json, _: Json) -> Json:
    return {"compass": [geo.compass_point(b) for b in inp["bearings_deg"]]}


def _projection(inp: Json, _: Json) -> Json:
    projection = geo.LocalProjection(*inp["origin"])
    xy = [list(projection.to_xy(lat, lon)) for lat, lon in inp["points"]]
    return {
        "xy_m": xy,
        "latlon": [list(projection.to_latlon(x, y)) for x, y in xy],
    }


def _smooth(inp: Json, _: Json) -> Json:
    window = {"window_m": inp["window_m"]} if "window_m" in inp else {}
    return {"ele_m": elevation.smooth_elevations(inp["dist_m"], inp["ele_m"], **window)}


def _gain_loss(inp: Json, _: Json) -> Json:
    gain, loss = elevation.gain_loss(inp["ele_m"])
    return {"gain_m": gain, "loss_m": loss}


def _build_route(inp: Json, _: Json) -> Json:
    pois = [Poi(source="gpx", **p) for p in inp.get("pois", [])]
    try:
        route = gpx_io.build_route("golden", inp["latlonele"], pois)
    except gpx_io.GpxError:
        return {"error": True}
    return {
        "dist_m": [p.dist_m for p in route.points],
        "ele_m": [p.ele for p in route.points],
        "stats": dataclasses.asdict(route.stats),
        "elevation_source": route.elevation_source,
        "warnings": list(route.warnings),
        "checkpoints": [dataclasses.asdict(c) for c in route.checkpoints],
        "pois": [{"id": p.id, "dist_m": p.dist_m, "offset_m": p.offset_m} for p in route.pois],
    }


def _tobler(inp: Json, _: Json) -> Json:
    return {
        "speed_mps": [timing.tobler_speed_mps(s, off_path=inp["off_path"]) for s in inp["slopes"]]
    }


def _leg_time(inp: Json, _: Json) -> Json:
    return {"time_s": [timing.leg_time_s(d, g, loss, inp["model"]) for d, g, loss in inp["legs"]]}


def _route_timer(inp: Json, _: Json) -> Json:
    timer = timing.RouteTimer(_points(inp["points"]), inp["model"], inp["pace_factor"])
    return {
        "ele_m": timer.ele_m.tolist(),
        "cumulative_s": timer.cumulative_s.tolist(),
        "time_at_s": [timer.time_at(d) for d in inp["time_at_m"]],
        "eta_s": [timer.eta_s(a, b) for a, b in inp["eta_m"]],
    }


def _calibrate(inp: Json, _: Json) -> Json:
    timer = timing.RouteTimer(_points(inp["points"]), "tobler", inp["pace_factor"])
    return {"pace_factor": timing.calibrate_pace(inp["observed"], timer)}


def _match_row(match: matching.RouteMatch) -> Json:
    return dataclasses.asdict(match)


def _match(inp: Json, _: Json) -> Json:
    matcher = matching.RouteMatcher(_points(inp["points"]))
    return {"matches": [_match_row(matcher.match(**q)) for q in inp["queries"]]}


def _pass_dists(inp: Json, _: Json) -> Json:
    matcher = matching.RouteMatcher(_points(inp["points"]))
    return {"dist_m": [list(matcher.passes(*place)) for place in inp["places"]]}


def _match_track(inp: Json, _: Json) -> Json:
    matcher = matching.RouteMatcher(_points(inp["points"]))
    previous = None
    rows = []
    for query in inp["queries"]:
        match = matcher.match(**query, prev_dist_m=previous)
        previous = match.dist_m
        rows.append(_match_row(match))
    return {"matches": rows}


def _off_route(inp: Json, _: Json) -> Json:
    detector = offroute.OffRouteDetector()
    return {"states": [dataclasses.asdict(detector.update(*u)) for u in inp["updates"]]}


def _return_guidance(inp: Json, _: Json) -> Json:
    lat, lon = inp["position"]
    match = matching.RouteMatcher(_points(inp["points"])).match(lat, lon)
    return dataclasses.asdict(offroute.return_guidance(lat, lon, match))


def _filter(inp: Json, _: Json) -> Json:
    fixes = [
        filtering.Fix(
            math.nan if t is None else t,
            math.nan if lat is None else lat,
            math.nan if lon is None else lon,
            None,
            accuracy,
        )
        for t, lat, lon, accuracy in inp["fixes"]
    ]
    result = filtering.filter_track(fixes, smooth=inp["smooth"])
    return {
        "points": [{"t_s": f.t_s, "lat": f.lat, "lon": f.lon} for f in result.points],
        "rejected": [list(r) for r in result.rejected],
        "raw_distance_m": result.raw_distance_m,
        "filtered_distance_m": result.filtered_distance_m,
    }


def _clamp(inp: Json, _: Json) -> Json:
    out = filtering._clamp_stops(
        np.array(inp["times_s"]), np.array(inp["xy_m"]), filtering.FilterConfig()
    )
    return {"xy_m": out.tolist()}


def _route(inp: Json) -> Route:
    points = tuple(_points(inp["points"]))
    return Route(
        name="golden",
        points=points,
        checkpoints=(),
        pois=tuple(Poi(source="gpx", name=p["id"], lat=0.0, lon=0.0, **p) for p in inp["pois"]),
        stats=RouteStats(points[-1].dist_m, 0.0, 0.0, 0.0, 0.0, 0.0),
        elevation_source="gpx" if inp["has_elevation"] else "none",
    )


def _plan(plan: stages.StagePlan) -> Json:
    rows = []
    for stage in plan.stages:
        row = dataclasses.asdict(stage)
        row["end_poi"] = stage.end_poi.id if stage.end_poi else None
        row["water"] = [p.id for p in stage.water]
        row["bailouts"] = [p.id for p in stage.bailouts]
        row["latlngs"] = [list(pair) for pair in stage.latlngs]
        rows.append(row)
    return {"stages": rows, "feasible": plan.feasible, "warnings": list(plan.warnings)}


def _plan_stages(inp: Json, shared: Json) -> Json:
    route = _route(shared["routes"][inp["route"]])
    return _plan(stages.plan_stages(route, stages.StageConfig(**inp["config"])))


def _split_stages(inp: Json, shared: Json) -> Json:
    route = _route(shared["routes"][inp["route"]])
    config_ = stages.StageConfig(**inp["config"])
    return _plan(stages.stages_from_splits(route, inp["split_dists_m"], config_))


def _best_split(inp: Json, _: Json) -> Json:
    nodes = [stages._Node(0.0, time_s, None, bivouac) for time_s, bivouac in inp["nodes"]]
    path = stages._best_split(nodes, inp["target_s"], inp["max_s"])
    return {"path": [next(i for i, n in enumerate(nodes) if n is chosen) for chosen in path]}


def _stem(inp: Json, _: Json) -> Json:
    return {"stems": [retrieval.stem(w) for w in inp["words"]]}


def _tokenize(inp: Json, _: Json) -> Json:
    return {
        "normalised": retrieval.normalise(inp["text"]),
        "tokens": retrieval.tokenize(inp["text"]),
        "expanded": retrieval.expand_query(inp["text"]),
    }


def _index(shared: Json) -> retrieval.Bm25Index:
    return retrieval.Bm25Index(
        [
            retrieval.GuideSection(
                s["id"], s["title"], s["text"], tuple(s["steps"]), tuple(s["red_flags"]), ()
            )
            for s in shared["sections"]
        ]
    )


def _search(inp: Json, shared: Json) -> Json:
    index = _index(shared)
    tokens = index._query_tokens(inp["query"])
    scores = [index._score(tokens, i) for i in range(len(index.sections))]
    top = max(range(len(scores)), key=lambda i: (scores[i], -i))
    return {
        "tokens": tokens,
        "scores": scores,
        "top_coverage": index._coverage(tokens, top) if tokens else 0.0,
        "hits": [{"id": h.section.id, "score": h.score} for h in index.search(inp["query"])],
        "red_flag": guide.is_red_flag(inp["query"]),
    }


EVALUATORS: dict[str, Evaluator] = {
    "haversine": _haversine,
    "bearing": _bearing,
    "compass_point": _compass,
    "local_projection": _projection,
    "smooth_elevations": _smooth,
    "gain_loss": _gain_loss,
    "build_route": _build_route,
    "tobler_speed": _tobler,
    "leg_time": _leg_time,
    "route_timer": _route_timer,
    "calibrate_pace": _calibrate,
    "match": _match,
    "passes": _pass_dists,
    "match_track": _match_track,
    "off_route": _off_route,
    "return_guidance": _return_guidance,
    "filter_track": _filter,
    "clamp_stops": _clamp,
    "plan_stages": _plan_stages,
    "stages_from_splits": _split_stages,
    "best_split": _best_split,
    "stem": _stem,
    "tokenize": _tokenize,
    "search": _search,
}


# Inputs ----------------------------------------------------------------------------

LAT0, LON0 = 46.0, 11.0
M_PER_DEG = math.radians(geo.EARTH_RADIUS_M)


def _latlon(x_m: float, y_m: float) -> list[float]:
    """Position x metres east and y metres north of the fixture origin."""
    lat = LAT0 + y_m / M_PER_DEG
    lon = LON0 + x_m / (M_PER_DEG * math.cos(math.radians(LAT0)))
    return [round(lat, 7), round(lon, 7)]


def _track(
    corners: list[tuple[float, float]], step_m: float, ele: Callable[[float], float]
) -> list[list[float]]:
    """[lat, lon, ele, dist_m] rows along straight legs between corners."""
    xy = [corners[0]]
    for (x0, y0), (x1, y1) in itertools.pairwise(corners):
        n = max(1, round(math.hypot(x1 - x0, y1 - y0) / step_m))
        xy += [(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n) for k in range(1, n + 1)]
    coords = [_latlon(x, y) for x, y in xy]
    dist = gpx_io._cumulative_m(coords)
    return [[*c, round(ele(d), 3), d] for c, d in zip(coords, dist, strict=True)]


def _hills(dist_m: float) -> float:
    return 800 + 250 * math.sin(dist_m / 1700) + 4 * math.sin(dist_m / 37) + 0.02 * dist_m


def _case(function: str, name: str, **inputs: Json) -> Json:
    return {"name": name, "function": function, "input": inputs}


def _geometry_cases() -> list[Json]:
    pairs = {
        "short_hop": ([46.0, 11.0], [46.0005, 11.0007]),
        "city_to_city": ([46.0679, 11.1211], [45.4642, 9.19]),
        "identical": ([46.0, 11.0], [46.0, 11.0]),
        "antimeridian": ([-17.0, 179.999], [-17.001, -179.999]),
        "antipodal": ([0.0, 0.0], [0.0, 180.0]),
        "due_west": ([0.0, 0.0], [0.0, -0.01]),
        "slightly_west_of_north": ([46.0, 11.0], [46.01, 10.9999999]),
    }
    cases = []
    for name, (a, b) in pairs.items():
        cases.append(_case("haversine", f"haversine_{name}", a=a, b=b))
        if name != "antipodal":
            cases.append(_case("bearing", f"bearing_{name}", a=a, b=b))
    cases.append(
        _case(
            "compass_point",
            "compass_boundaries",
            bearings_deg=[0, 11.24, 11.25, 33.75, 180, 348.74, 348.75, 359.99, -90, 720],
        )
    )
    cases.append(
        _case(
            "local_projection",
            "projection_round_trip",
            origin=[46.0, 11.0],
            points=[[46.0, 11.0], [46.02, 11.03], [45.97, 10.95]],
        )
    )
    cases.append(
        _case(
            "local_projection",
            "projection_antimeridian",
            origin=[-17.0, 179.999],
            points=[[-17.001, -179.999], [-16.999, 179.99]],
        )
    )
    return cases


def _elevation_cases() -> list[Json]:
    dist = [0, 7, 19, 30, 30, 30, 55, 90, 140, 141, 200, 260]
    ele = [500, 503, 499, 508, 510, 506, 511, 505, 520, 519, 530, 529]
    cases = [
        _case("smooth_elevations", "irregular_with_duplicates", dist_m=dist, ele_m=ele),
        _case(
            "smooth_elevations",
            "duplicate_distance_at_ends",
            dist_m=[0, 0, 20, 40, 60, 60],
            ele_m=[100, 104, 130, 110, 100, 108],
        ),
        _case("smooth_elevations", "two_samples", dist_m=[0, 100], ele_m=[10, 30]),
        _case("smooth_elevations", "stationary", dist_m=[5, 5, 5], ele_m=[10, 30, 20]),
        _case("smooth_elevations", "window_zero", dist_m=[0, 10, 20], ele_m=[1, 9, 2], window_m=0),
        _case("smooth_elevations", "wide_window", dist_m=dist, ele_m=ele, window_m=200),
    ]
    profiles = {
        "empty": [],
        "single": [100],
        "below_threshold": [100, 102.9, 100, 102.9],
        "exactly_threshold": [100, 103, 100],
        "small_steps_add_up": [100, 101, 102, 103, 104, 105, 104, 103, 106],
        "descend_first": [200, 198, 195, 190, 192, 191, 196, 180],
        "noise_then_climb": [100, 102, 99, 101, 98, 100.5, 101, 110],
    }
    cases += [_case("gain_loss", name, ele_m=values) for name, values in profiles.items()]
    return cases


def _gpx_cases() -> list[Json]:
    _, segments, waypoints, _ = gpx_io._parse_document(
        (config.ROUTES_DIR / "trento-loop.gpx").read_bytes()
    )
    trento = [list(p) for segment in segments for p in segment]
    pois = [{"id": p.id, "lat": p.lat, "lon": p.lon, "type": p.type, "name": p.name}
            for p in waypoints]  # fmt: skip
    hill = _track([(0, 0), (2500, 0), (2500, 900)], 80, _hills)
    base = [row[:3] for row in hill]
    gaps = [list(row) for row in base]
    for i in (0, 1, 10, 11, 12, len(gaps) - 1):
        gaps[i][2] = None
    gaps[20][2] = 12000.0
    gaps[21][2] = -600.0
    return [
        _case("build_route", "bundled_trento_loop", latlonele=trento, pois=pois),
        _case("build_route", "missing_and_out_of_range_elevation", latlonele=gaps),
        _case("build_route", "no_elevation", latlonele=[[a, b, None] for a, b, _ in base]),
        _case(
            "build_route",
            "finish_just_past_a_kilometre",
            latlonele=[[*_latlon(x, 0), 100.0] for x in (0, 500, 1050)],
        ),
        _case(
            "build_route",
            "elevation_limits",
            latlonele=[
                [*_latlon(100 * k, 0), e] for k, e in enumerate((-501, -499, 0, 9499, 9501, 10))
            ],
        ),
        _case(
            "build_route",
            "longer_than_the_limit_is_an_error",
            latlonele=[[0.0, 0.0, None], [0.0, 55.0, None]],
        ),
        _case("build_route", "one_point_is_an_error", latlonele=[[46.0, 11.0, 100.0]]),
    ]


def _timing_cases() -> list[Json]:
    slopes = [-2.0, -1.0, -0.5, -0.2, -0.05, 0.0, 0.1, 0.4, 1.0, 3.0]
    deg = {a: 1000 * math.tan(math.radians(a)) for a in (4.99, 5.01, 11.99, 12.01)}
    legs = [
        [1000, 0, 0],
        [1000, 100, 0],
        [1000, 0, 50],
        *([1000, 0, round(loss, 4)] for loss in deg.values()),
        [1000, 80, 150],
        [100, 500, 0],
        [100, 0, 500],
        [0, 10, 10],
    ]
    cases = [
        _case("tobler_speed", "on_path", slopes=slopes, off_path=False),
        _case("tobler_speed", "off_path", slopes=slopes, off_path=True),
    ]
    cases += [
        _case("leg_time", f"legs_{model}", model=model, legs=legs)
        for model in ("naismith", "langmuir", "tobler")
    ]
    points = _track([(0, 0), (1800, 0), (1800, 1200)], 60, _hills)
    # A repeated point gives a zero-length segment.
    points.insert(5, list(points[5]))
    length = points[-1][3]
    for model, pace in (("tobler", 1.0), ("naismith", 1.0), ("langmuir", 1.3)):
        cases.append(
            _case(
                "route_timer",
                f"timer_{model}",
                points=points,
                model=model,
                pace_factor=pace,
                time_at_m=[-10, 0, 333.3, length / 2, length, length + 100],
                eta_m=[[0, length], [1000, 500], [500, 1000]],
            )
        )
    flat = _track([(0, 0), (4000, 0)], 100, lambda d: 100.0)
    timer = timing.RouteTimer(_points(flat))

    def observed(ratio: float, n: int, rest_at: int = -1) -> list[list[float]]:
        rows = []
        t = 0.0
        for k in range(n):
            d = k * 80.0
            if k:
                t += ratio * timer.eta_s(d - 80, d) + (900 if k == rest_at else 0)
            rows.append([d, round(t, 3)])
        return rows

    walks = {
        "slow_with_rest": (observed(1.4, 30, rest_at=8), 1.0),
        "too_few_windows": (observed(1.4, 5), 1.2),
        "clamped_fast": (observed(0.2, 30), 1.0),
        "clamped_slow": (observed(5.0, 30), 1.0),
        "walked_back": (observed(1.2, 10) + [[0.0, 2000.0]] + [
            [d, t + 2100] for d, t in observed(1.6, 20)
        ], 1.0),
    }  # fmt: skip
    uneven = [[0.0, 0.0]]
    for k in range(1, 22):
        d = k * 30.0
        step_s = (1.0 + 0.05 * k) * timer.eta_s(d - 30, d)
        uneven.append([d, round(uneven[-1][1] + step_s, 3)])
    walks["three_uneven_windows"] = (uneven, 1.0)
    cases += [
        _case("calibrate_pace", name, points=flat, pace_factor=pace, observed=rows)
        for name, (rows, pace) in walks.items()
    ]
    return cases


def _query(x_m: float, y_m: float, **extra: Json) -> Json:
    lat, lon = _latlon(x_m, y_m)
    return {"lat": lat, "lon": lon, **extra}


def _matching_cases() -> list[Json]:
    def flat(d: float) -> float:
        return 100 + d / 100

    loop = _track([(0, 0), (600, 0), (600, 600), (0, 600), (0, 0)], 100, flat)
    out_back = _track([(0, 0), (1000, 0), (0, 0)], 100, flat)
    cross = _track([(0, 0), (600, 600), (600, 0), (0, 600)], 90, flat)
    length = loop[-1][3]
    return [
        _case(
            "match",
            "loop_start_without_history_is_zero",
            points=loop,
            queries=[_query(0, 0), _query(3, -4), _query(0, 0, prev_dist_m=length - 20)],
        ),
        _case(
            "passes",
            "places_met_once_and_twice",
            points=out_back,
            places=[list(_latlon(250, 5)), list(_latlon(1000, 40))],
        ),
        _case("passes", "loop_start_is_also_its_end", points=loop, places=[list(_latlon(3, -4))]),
        _case(
            "match",
            "heading_and_accuracy",
            points=out_back,
            queries=[
                _query(530, 6),
                _query(530, 6, heading_deg=90),
                _query(530, 6, heading_deg=270),
                _query(530, 6, accuracy_m=1),
                _query(530, 40, accuracy_m=500),
                _query(530, 6, prev_dist_m=480),
                _query(530, 6, prev_dist_m=1520),
                _query(300, 0, prev_dist_m=1000),
                _query(1030, 0, prev_dist_m=980),
                _query(100, 0, prev_dist_m=1500, accuracy_m=None),
            ],
        ),
        _case(
            "match_track",
            "out_and_back_walk",
            points=out_back,
            queries=[
                _query(x, y)
                for x, y in [
                    (2, 3),
                    (250, -5),
                    (600, 8),
                    (940, 4),
                    (998, -3),
                    (930, 2),
                    (600, -6),
                    (640, 0),
                    (200, 5),
                    (4, 2),
                ]
            ],
        ),
        _case(
            "match_track",
            "loop_walk_with_gap",
            points=loop,
            queries=[
                _query(x, y)
                for x, y in [(0, 1), (300, 4), (600, 20), (590, 400), (20, 590), (-5, 100), (0, 0)]
            ],
        ),
        _case(
            "match",
            "self_crossing",
            points=cross,
            queries=[
                _query(300, 300),
                _query(300, 300, heading_deg=45),
                _query(300, 300, heading_deg=315),
                _query(300, 300, prev_dist_m=300),
                _query(300, 300, prev_dist_m=1800),
            ],
        ),
        *_threshold_cases(),
        _case("match", "single_point_route", points=loop[:1], queries=[_query(30, 40)]),
        _case(
            "match",
            "zero_length_segment_with_heading",
            points=[loop[0], loop[1], list(loop[1]), loop[2]],
            queries=[_query(95, 5, heading_deg=90), _query(95, 5, heading_deg=270)],
        ),
    ]


def _threshold_cases() -> list[Json]:
    """Queries just either side of the points where a matching constant changes the answer."""

    def legs(apart_m: float) -> list[list[float]]:
        """Out along y = 0 and back along y = apart_m, one segment per side."""
        corners = [(0, 0), (1000, 0), (1000, apart_m), (0, apart_m)]
        return _track(corners, 2000, lambda d: 0.0)

    groups = {
        "ambiguity_radius": (30, [_query(500, y) for y in (7, 10, 20.8, 22.5)]),
        "accuracy_floor": (30, [_query(500, y, accuracy_m=1) for y in (12.5, 13.8)]),
        "accuracy_ceiling": (300, [_query(500, y, accuracy_m=500) for y in (75, 95)]),
        "transition_backward": (
            30,
            [_query(500, 15, prev_dist_m=p) for p in (600, 630)]
            + [_query(500, 5, prev_dist_m=p) for p in (623, 626)],
        ),
        "transition_cap": (30, [_query(500, 5, prev_dist_m=p) for p in (1230, 1290)]),
        "heading_weight": (
            30,
            [_query(500, 5, prev_dist_m=765, heading_deg=h) for h in (222, 235)],
        ),
        "pass_gap": (12, [_query(x, 2) for x in (978, 983)]),
    }
    return [
        _case("match", name, points=legs(apart), queries=queries)
        for name, (apart, queries) in groups.items()
    ]


def _offroute_cases() -> list[Json]:
    sequences = {
        "enter_and_return": [
            [0, 5, None], [5, 60, None], [10, 70, None], [19.9, 70, None], [20, 70, None],
            [25, 40, None], [30, 31, None], [35, 30, None],
        ],
        "noise_band_keeps_suspect": [
            [0, 51, None], [5, 45, None], [30, 45, None], [31, 55, None], [40, 20, None],
        ],
        "exactly_on_thresholds": [[0, 50, None], [20, 50, 10], [40, 50.001, 5], [55, 50.001, 5]],
        "poor_accuracy_widens_entry": [
            [0, 75, 40], [20, 79, 40], [40, 81, 40], [56, 81, 40], [60, 25, 100],
        ],
        "unusable_accuracy_ignored": [
            [0, 200, None], [10, 5, 101], [20, 200, 500], [30, 200, None], [40, 5, 101],
        ],
        "gap_restarts_dwell": [[0, 80, None], [61, 80, None], [70, 80, None], [76, 80, None]],
        "silence_shorter_than_max_gap": [[0, 80, None], [55, 80, None]],
        "gap_keeps_off_route": [[0, 80, None], [15, 80, None], [200, 80, None], [400, 2, None]],
    }  # fmt: skip
    cases = [_case("off_route", name, updates=rows) for name, rows in sequences.items()]
    line = _track([(0, 0), (500, 0)], 100, lambda d: 0.0)
    for name, (x, y) in {"north_of_route": (200, 120), "south_east": (560, -80)}.items():
        cases.append(_case("return_guidance", name, points=line, position=_latlon(x, y)))
    return cases


def _fix(t: float, x_m: float, y_m: float, accuracy: float | None = 8.0) -> list:
    return [t, *_latlon(x_m, y_m), accuracy]


def _jitter(k: int) -> tuple[float, float]:
    return 3.0 * math.sin(2.3 * k) + 1.5 * math.sin(7.1 * k), 3.0 * math.cos(3.7 * k)


def _walk(times: list[float], speed: float = 1.2) -> list[list]:
    rows = []
    for k, t in enumerate(times):
        dx, dy = _jitter(k)
        rows.append(_fix(t, speed * t + dx, dy))
    return rows


def _filtering_cases() -> list[Json]:
    steady = _walk([5 * k for k in range(30)])

    outlier = _walk([5 * k for k in range(30)])
    outlier[8] = _fix(40, 48, 150)
    outlier[15] = _fix(75, 90, 0, 80.0)
    outlier[16] = [80, None, None, 8.0]
    outlier[17] = _fix(70, 100, 0)
    outlier[18] = _fix(90, 108, 25, 4.0)
    outlier[19] = _fix(95, 114, 0, None)
    outlier[20] = _fix(100, 120, 0, 50.0)

    # Walk, rest for two minutes, walk on.
    rest = _walk([5 * k for k in range(12)])
    for k in range(12, 36):
        dx, dy = _jitter(k)
        rest.append(_fix(5 * k, 66 + 0.6 * dx, 0.6 * dy))
    for k in range(36, 48):
        dx, dy = _jitter(k)
        rest.append(_fix(5 * k, 66 + 6 * (k - 35) + dx, dy))

    bad_first = [_fix(0, 0, 500), *_walk([5 * k for k in range(1, 14)])]
    relocation = _walk([5 * k for k in range(8)])
    relocation += [_fix(5 * k, 600 + 6 * k, 400) for k in range(8, 18)]
    gap = _walk([0, 5, 10, 15, 75, 80, 141, 146])

    def jump(metres: float) -> list[list]:
        rows = [_fix(t, 1.2 * t, 0) for t in range(12)]
        return [*rows, _fix(12, 13.2 + metres, 0), _fix(13, 15.6, 0)]

    cases = {
        "jump_13_m": jump(13),
        "jump_15_m": jump(15),
        "no_accuracy": [[*row[:3], None] for row in steady],
        "steady_walk": steady,
        "outlier_and_rejections": outlier,
        "rest_is_clamped": rest,
        "bad_first_fix": bad_first,
        "receiver_insists": relocation,
        "gaps_split_tracks": gap,
        "empty": [],
        "all_invalid": [[None, 46.0, 11.0, 5.0], [1.0, None, 11.0, 5.0]],
        "all_inaccurate": [_fix(0, 0, 0, 60.0), _fix(5, 6, 0, 70.0)],
    }
    out = [
        _case("filter_track", f"{name}_smoothed", fixes=rows, smooth=True)
        for name, rows in cases.items()
    ]
    out += [
        _case("filter_track", f"{name}_causal", fixes=cases[name], smooth=False)
        for name in ("steady_walk", "outlier_and_rejections", "rest_is_clamped")
    ]
    return out


def _clamp_cases() -> list[Json]:
    def case(name: str, xs: list[float], step_s: float = 5) -> Json:
        times = [step_s * k for k in range(len(xs))]
        return _case("clamp_stops", name, times_s=times, xy_m=[[x, 0.0] for x in xs])

    return [
        case("stop_of_40_s_is_kept", [0, 50, *[100 + k % 2 for k in range(9)], 150]),
        case("stop_of_50_s_is_clamped", [0, 50, *[100 + k % 2 for k in range(11)], 150]),
        # Each fix is compared with the running centre, so the first ends far from the final one.
        case(
            "centre_moves_past_first_fix",
            [0, 7.9, 11.85, 14.48, 16.46, 18.04, 19.35, 20.48, 21.47, 22.34],
        ),
        case("radius_boundary", [0, *[7.9] * 12, 40, *[48.1] * 12]),
    ]


def _stage_fixture() -> tuple[list[Json], Json]:
    def poi(ident: str, type_: str, dist_m: float, offset_m: float = 20.0) -> Json:
        return {"id": ident, "type": type_, "dist_m": dist_m, "offset_m": offset_m}

    long_points = _track([(0, 0), (30000, 0), (30000, 12000)], 600, _hills)
    length = long_points[-1][3]
    huts = [
        poi("start-hut", "alpine_hut", 0.5),
        poi("hut-a", "alpine_hut", 9000),
        poi("hut-a-twin", "shelter", 9000.5, 5),
        poi("hut-b", "wilderness_hut", 17000),
        poi("far-hut", "alpine_hut", 21000, 600),
        poi("hut-c", "camp_site", 24000, 500),
        poi("hut-d", "shelter", 33000),
        poi("end-far", "alpine_hut", length - 0.8, 90),
        poi("end-near", "alpine_hut", length - 0.2, 10),
        poi("tap", "drinking_water", 4000),
        poi("spring", "spring", 24000),
        poi("bus", "bus_stop", 17000),
        poi("parking", "parking", 39000),
    ]
    regular = [
        poi(f"hut-{i}", "alpine_hut", km * 1000)
        for i, km in enumerate(
            [4.6, 9.9, 14.1, 20.3, 24.8, 30.6, 35.2, 40.9, 45.1, 50.7, 56, 60.2, 65.9, 70.1, 75.3]
        )
    ]
    sparse = [poi("hut-a", "alpine_hut", 8000), poi("tap", "fountain", 30000)]
    flat_points = [[a, b, 0.0, d] for a, b, _, d in long_points]
    routes = {
        "huts": {"points": long_points, "pois": huts, "has_elevation": True},
        "sparse": {"points": long_points, "pois": sparse, "has_elevation": True},
        "regular": {
            "points": _track([(0, 0), (80000, 0)], 1900, lambda d: 0.0),
            "pois": regular,
            "has_elevation": True,
        },
        "short": {
            "points": _track([(0, 0), (7000, 0)], 520, lambda d: 0.0),
            "pois": [],
            "has_elevation": True,
        },
        "flat": {"points": flat_points, "pois": huts, "has_elevation": False},
        "stationary": {"points": long_points[:1], "pois": [], "has_elevation": True},
    }
    cases = [
        _case("plan_stages", "huts_default", route="huts", config={}),
        _case(
            "plan_stages",
            "huts_naismith_slow_short_days",
            route="huts",
            config={"target_hours": 3, "max_hours": 5, "model": "naismith", "pace_factor": 1.2},
        ),
        _case("plan_stages", "infeasible_needs_bivouac", route="sparse", config={}),
        _case(
            "plan_stages",
            "short_days_shrink_bivouac_step",
            route="short",
            config={"target_hours": 0.5, "max_hours": 0.75},
        ),
        _case("plan_stages", "regular_huts", route="regular", config={}),
        _case("plan_stages", "no_elevation", route="flat", config={}),
        _case("plan_stages", "zero_length", route="stationary", config={}),
        _case(
            "stages_from_splits",
            "user_splits",
            route="huts",
            config={},
            split_dists_m=[24040, 9050.6, 9050.6],
        ),
        _case("best_split", "tie_keeps_latest_predecessor",
              nodes=[[0, False], [3600, False], [7200, False], [10800, False]],
              target_s=5400, max_s=7200),
        _case("best_split", "fewer_bivouacs_beats_balance",
              nodes=[[0, False], [14400, True], [18000, False], [32400, False], [36000, False]],
              target_s=14400, max_s=19000),
    ]  # fmt: skip
    return cases, {"routes": routes}


def _retrieval_fixture() -> tuple[list[Json], Json]:
    sections = [
        {
            "id": s.id,
            "title": s.title,
            "text": s.text,
            "steps": list(s.steps),
            "red_flags": list(s.red_flags),
        }
        for s in retrieval.load_guide().sections
    ]
    cases = [
        _case(
            "stem",
            "suffix_rules",
            words=[
                "injuries",
                "ties",
                "cuts",
                "glass",
                "virus",
                "tennis",
                "gas",
                "bleeding",
                "bleed",
                "feeding",
                "running",
                "falling",
                "stopped",
                "used",
                "red",
                "sing",
                "bite",
                "eye",
                "burned",
                "freezing",
                "swollen",
                "dizzy",
                "112",
            ],
        ),
        _case(
            "tokenize",
            "normalisation",
            text="  I CAN'T  stop the bleeding at 3,500 m - my friend’s leg; 2.000ft a x\u00e9y ",
        ),
    ]
    queries = {
        "plain_bleeding": "my friend has a deep cut that is bleeding a lot",
        "synonym_snake": "I was bitten by an adder",
        "synonym_altitude": "headache and nausea at 3500 m",
        "single_word_full_match": "tourniquet",
        "sprain": "I twisted my ankle on the way down",
        "cold": "she is shivering and her teeth are chattering",
        "water": "can I drink from a stream",
        "lightning": "thunder is getting closer what do we do",
        "heat_stroke_not_stroke": "I think he has heat stroke",
        "red_flag_cardiac": "he is not breathing and has no pulse",
        "red_flag_chest": "crushing chest pain going into the arm",
        "red_flag_without_match": "my pal collapsed",
        "negated_red_flag": "no chest pain",
        "abstain_off_topic": "what is the best recipe for risotto",
        "abstain_weak": "my phone battery is nearly empty",
        "abstain_stop_words_only": "what should I do",
        "abstain_empty": "",
    }
    # Unknown words lower the coverage without changing the score, to bracket the thresholds.
    unknown = ["zzqa", "zzqb", "zzqc", "zzqd", "zzqe", "zzqf", "zzqg"]
    queries |= {
        f"coverage_with_{n}_unknown": " ".join(["frostbite", *unknown[:n]]) for n in (5, 6, 7)
    }
    queries["partial_match_near_min_score"] = "blisters zzqa"
    queries["single_word_too_weak"] = "back"
    cases += [_case("search", name, query=query) for name, query in queries.items()]
    return cases, {"sections": sections}


# Output ----------------------------------------------------------------------------


def _rounded(value: Json) -> Json:
    if isinstance(value, float):
        return round(value, 10)
    if isinstance(value, dict):
        return {k: _rounded(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_rounded(v) for v in value]
    return value


def _dump(value: Json) -> str:
    return json.dumps(value, separators=(",", ":"), allow_nan=False)


def _write(area: str, cases: list[Json], shared: Json) -> int:
    # Evaluate on the inputs exactly as they will be read back.
    shared = json.loads(_dump(shared))
    lines = []
    for case in cases:
        case = json.loads(_dump(case))
        case["expected"] = _rounded(EVALUATORS[case["function"]](case["input"], shared))
        lines.append(_dump(case))
    head = {
        "area": area,
        "generated_by": "python -m spec.generate_fixtures",
        "tolerances": TOLERANCES,
        "constants": current_constants()[area],
        "shared": shared,
    }
    body = ",\n".join(lines)
    text = f'{_dump(head)[:-1]},"cases":[\n{body}\n]}}\n'
    (FIXTURE_DIR / f"{area}.json").write_text(text, encoding="utf-8")
    return len(text.encode())


def main() -> None:
    stage_cases, stage_shared = _stage_fixture()
    retrieval_cases, retrieval_shared = _retrieval_fixture()
    areas = {
        "geometry": (_geometry_cases(), {}),
        "elevation": (_elevation_cases(), {}),
        "gpx_stats": (_gpx_cases(), {}),
        "timing": (_timing_cases(), {}),
        "matching": (_matching_cases(), {}),
        "offroute": (_offroute_cases(), {}),
        "filtering": (_filtering_cases() + _clamp_cases(), {}),
        "stages": (stage_cases, stage_shared),
        "retrieval": (retrieval_cases, retrieval_shared),
    }
    FIXTURE_DIR.mkdir(exist_ok=True)
    total = 0
    for area, (cases, shared) in areas.items():
        size = _write(area, cases, shared)
        total += size
        print(f"{area}.json: {len(cases)} cases, {size} bytes")
    print(f"total: {total} bytes")


if __name__ == "__main__":
    main()
