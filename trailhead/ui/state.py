"""Everything one visitor owns. Held in gr.State, never in a global or on disk."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Literal

from trailhead.core.models import Route
from trailhead.core.navigator import Navigator, SimulatedHiker
from trailhead.core.stages import StageConfig, StagePlan, plan_stages
from trailhead.storage.session import SessionStore


@dataclass
class UserSession:
    store: SessionStore = field(default_factory=SessionStore)
    base_route: Route | None = None
    """The route as loaded, without the visitor's own waypoints."""
    route: Route | None = None
    plan: StagePlan | None = None
    nav: Navigator | None = None
    sim: SimulatedHiker | None = None
    source: Literal["simulation", "gps"] = "simulation"
    chart_dist_m: float | None = None
    """Position last drawn on the elevation chart."""
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)
    """A visitor's events can overlap, e.g. a timer tick with a route change."""

    def open_route(self, route: Route, stage_config: StageConfig) -> None:
        self.base_route = route
        self.sync_waypoints()
        self.replan(stage_config)

    def use_source(self, source: Literal["simulation", "gps"]) -> None:
        """Forget progress made by the other source: a simulated walk is not a real one."""
        assert self.nav is not None
        if source != self.source:
            self.nav.reset()
            self.source = source

    def restart_walk(self) -> None:
        assert self.nav is not None
        self.nav.reset()
        self.sim = SimulatedHiker(self.nav)

    def replan(self, stage_config: StageConfig) -> None:
        """Recompute stages and restart navigation at the new pace."""
        self.refresh_plan(stage_config)
        assert self.route is not None
        self.nav = Navigator(self.route, stage_config.model, stage_config.pace_factor)
        self.sim = SimulatedHiker(self.nav)

    def refresh_plan(self, stage_config: StageConfig) -> None:
        """Recompute stages after places changed, without interrupting a walk."""
        assert self.route is not None
        self.plan = plan_stages(self.route, stage_config)

    def sync_waypoints(self) -> None:
        """Merge the visitor's waypoints into the route's POIs."""
        assert self.base_route is not None
        own = self.store.waypoint_pois(self.base_route.points)
        self.route = self.base_route.with_pois((*self.base_route.pois, *own))
        if self.nav:
            self.nav.route = self.route
