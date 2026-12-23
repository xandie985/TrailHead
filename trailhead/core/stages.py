"""Split a route into day stages that end at places where one can sleep.

The split minimises the sum of squared deviations of each day's walking time from the target,
subject to a daily maximum, by dynamic programming over candidate overnight stops. It is the
shortest-path formulation Knuth & Plass (1981) use for line breaking: greedy "walk as far as
you can" can leave a very short or very awkward last day, the global optimum does not.
Unlike their line breaking, the last stage is penalised like any other.

When a gap between stops is longer than the daily maximum, evenly timed bivouac positions are
added inside that gap only. The plan then uses as few bivouacs as possible first and balances
the days second. Optimality is over these candidate positions, spaced `_BIVOUAC_STEP_S` apart.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from trailhead.core.elevation import gain_loss
from trailhead.core.models import Poi, Route
from trailhead.core.taxonomy import EXIT_TYPES, SLEEP_TYPES, WATER_TYPES
from trailhead.core.timing import RouteTimer, TimeModel

_BIVOUAC_STEP_S = 900.0
_EPS_S = 1e-6
_SPLIT_STOP_TOLERANCE_M = 50.0


@dataclass(frozen=True, slots=True)
class StageConfig:
    target_hours: float = 6.0
    max_hours: float = 8.0
    pace_factor: float = 1.0
    model: TimeModel = "tobler"
    stop_types: tuple[str, ...] = tuple(sorted(SLEEP_TYPES))
    stop_offset_m: float = 500.0
    dry_warning_m: float = 8000.0

    def __post_init__(self) -> None:
        if not (0 < self.target_hours <= self.max_hours) or not math.isfinite(self.max_hours):
            raise ValueError("need 0 < target_hours <= max_hours")


@dataclass(frozen=True, slots=True)
class Stage:
    index: int
    start_m: float
    end_m: float
    end_poi: Poi | None
    """Known overnight stop at the end, if any."""
    distance_m: float
    gain_m: float
    loss_m: float
    time_s: float
    water: tuple[Poi, ...]
    bailouts: tuple[Poi, ...]
    longest_dry_m: float
    """Longest stretch without water, counting from the stage start and to its end."""
    latlngs: tuple[tuple[float, float], ...]


@dataclass(frozen=True, slots=True)
class StagePlan:
    stages: tuple[Stage, ...]
    feasible: bool
    """True when every day is within the maximum and ends at a known stop or the finish."""
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Node:
    dist_m: float
    time_s: float
    poi: Poi | None
    bivouac: bool = False


def _passes(
    route: Route, types: frozenset[str] | tuple[str, ...], offset_m: float
) -> list[tuple[float, Poi]]:
    """(distance along the route, POI) for every time the route goes by one, in order."""
    found = [
        (dist, p)
        for p in route.pois
        if p.type in types and p.offset_m <= offset_m
        for dist in p.route_dists_m
    ]
    return sorted(found, key=lambda item: (item[0], item[1].offset_m, item[1].id))


def _stop_nodes(route: Route, timer: RouteTimer, config: StageConfig) -> list[_Node]:
    """Start, one node per distinct stop location, finish."""
    length = route.points[-1].dist_m
    nodes = [_Node(0.0, 0.0, None)]
    end_poi = None
    for dist, poi in _passes(route, config.stop_types, config.stop_offset_m):
        if dist >= length - 1.0:
            if end_poi is None or poi.offset_m < end_poi.offset_m:
                end_poi = poi
        elif dist - nodes[-1].dist_m >= 1.0:
            nodes.append(_Node(dist, timer.time_at(dist), poi))
    nodes.append(_Node(length, timer.total_s, end_poi))
    return nodes


def _add_bivouacs(nodes: list[_Node], timer: RouteTimer, max_s: float) -> list[_Node]:
    """Insert bivouac candidates into gaps no single day can cover."""
    step_s = min(_BIVOUAC_STEP_S, max_s / 4)
    result = [nodes[0]]
    for before, after in itertools.pairwise(nodes):
        gap_s = after.time_s - before.time_s
        if gap_s > max_s + _EPS_S:
            count = math.ceil(gap_s / step_s)
            for time_s in np.linspace(before.time_s, after.time_s, count + 1)[1:-1]:
                dist = float(np.interp(time_s, timer.cumulative_s, timer.dist_m))
                result.append(_Node(dist, float(time_s), None, bivouac=True))
        result.append(after)
    return result


def _best_split(nodes: list[_Node], target_s: float, max_s: float) -> list[_Node]:
    """Cheapest path from the first to the last node; cost is (bivouacs, squared deviation)."""
    best: list[tuple[int, float]] = [(0, 0.0)]
    previous = [0]
    for j in range(1, len(nodes)):
        choice: tuple[tuple[int, float], int] | None = None
        for i in range(j - 1, -1, -1):
            day_s = nodes[j].time_s - nodes[i].time_s
            if day_s > max_s + _EPS_S:
                break
            bivouacs, cost = best[i]
            total = (bivouacs + nodes[j].bivouac, cost + (day_s - target_s) ** 2)
            if choice is None or total < choice[0]:
                choice = (total, i)
        if choice is None:
            raise ValueError("max_hours is shorter than a single step of the route")
        best.append(choice[0])
        previous.append(choice[1])

    path = [len(nodes) - 1]
    while path[-1] > 0:
        path.append(previous[path[-1]])
    return [nodes[i] for i in reversed(path)]


def _build_stage(
    index: int, route: Route, timer: RouteTimer, config: StageConfig, start: _Node, end: _Node
) -> Stage:
    a, b = start.dist_m, end.dist_m
    inside = (timer.dist_m > a) & (timer.dist_m < b)
    profile = [np.interp(a, timer.dist_m, timer.ele_m), *timer.ele_m[inside]]
    profile.append(np.interp(b, timer.dist_m, timer.ele_m))
    gain, loss = gain_loss(profile)

    lats = [p.lat for p in route.points]
    lons = [p.lon for p in route.points]
    dists = np.concatenate(([a], timer.dist_m[inside], [b]))
    latlngs = tuple(
        zip(
            np.interp(dists, timer.dist_m, lats).tolist(),
            np.interp(dists, timer.dist_m, lons).tolist(),
            strict=True,
        )
    )

    def on_stage(types: frozenset[str]) -> list[tuple[float, Poi]]:
        found = _passes(route, types, config.stop_offset_m)
        return [(dist, p) for dist, p in found if a <= dist <= b]

    def distinct(passes: list[tuple[float, Poi]]) -> tuple[Poi, ...]:
        return tuple(dict.fromkeys(p for _, p in passes))

    water = on_stage(WATER_TYPES)
    marks = [a, *(dist for dist, _ in water), b]
    return Stage(
        index=index,
        start_m=a,
        end_m=b,
        end_poi=end.poi,
        distance_m=b - a,
        gain_m=gain,
        loss_m=loss,
        time_s=end.time_s - start.time_s,
        water=distinct(water),
        bailouts=distinct(on_stage(EXIT_TYPES)),
        longest_dry_m=max(y - x for x, y in itertools.pairwise(marks)),
        latlngs=latlngs,
    )


def _assemble(
    route: Route, timer: RouteTimer, config: StageConfig, nodes: Sequence[_Node]
) -> StagePlan:
    stages = tuple(
        _build_stage(i, route, timer, config, a, b)
        for i, (a, b) in enumerate(itertools.pairwise(nodes), start=1)
    )
    warnings = []
    feasible = True
    if not route.has_elevation:
        warnings.append("No elevation data: times and climb ignore hills and are optimistic.")
    for stage in stages:
        if stage.time_s > config.max_hours * 3600 + _EPS_S:
            feasible = False
            warnings.append(
                f"Stage {stage.index} takes {stage.time_s / 3600:.1f} h, over the "
                f"{config.max_hours:g} h daily maximum."
            )
        if stage.index < len(stages) and stage.end_poi is None:
            feasible = False
            warnings.append(
                f"Stage {stage.index} ends at km {stage.end_m / 1000:.1f} with no known "
                "overnight stop: plan an unsupported bivouac and check that it is allowed."
            )
        if stage.longest_dry_m > config.dry_warning_m:
            warnings.append(
                f"Stage {stage.index} has {stage.longest_dry_m / 1000:.1f} km without a "
                "known water source."
            )
    return StagePlan(stages, feasible, tuple(warnings))


def _prepare(route: Route, config: StageConfig) -> RouteTimer:
    if not route.points:
        raise ValueError("cannot plan an empty route")
    return RouteTimer(route.points, config.model, config.pace_factor)


def _empty_plan() -> StagePlan:
    return StagePlan((), True, ("The route has no length, so there is nothing to split.",))


def plan_stages(route: Route, config: StageConfig | None = None) -> StagePlan:
    """Best day-by-day split of `route` (see the module docstring)."""
    config = config or StageConfig()
    timer = _prepare(route, config)
    if route.points[-1].dist_m <= 0:
        return _empty_plan()
    max_s = config.max_hours * 3600
    nodes = _add_bivouacs(_stop_nodes(route, timer, config), timer, max_s)
    path = _best_split(nodes, config.target_hours * 3600, max_s)
    return _assemble(route, timer, config, path)


def stages_from_splits(
    route: Route, split_dists_m: Sequence[float], config: StageConfig | None = None
) -> StagePlan:
    """Plan with user-chosen day boundaries (distances along the route, strictly inside it)."""
    config = config or StageConfig()
    timer = _prepare(route, config)
    length = route.points[-1].dist_m
    splits = sorted(set(split_dists_m))
    if any(not (0 < d < length) for d in splits):
        raise ValueError("split distances must lie strictly between the start and the finish")
    if length <= 0:
        return _empty_plan()

    stops = _passes(route, config.stop_types, config.stop_offset_m)

    def node(dist_m: float) -> _Node:
        close = [(abs(d - dist_m), p) for d, p in stops]
        close = [item for item in close if item[0] <= _SPLIT_STOP_TOLERANCE_M]
        _, poi = min(close, key=lambda item: item[0], default=(0.0, None))
        return _Node(dist_m, timer.time_at(dist_m), poi)

    nodes = [_Node(0.0, 0.0, None), *(node(d) for d in splits), node(length)]
    return _assemble(route, timer, config, nodes)
