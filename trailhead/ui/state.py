"""Everything one visitor owns. Held in gr.State, never in a global or on disk."""

from __future__ import annotations

from dataclasses import dataclass, field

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

    def open_route(self, route: Route, stage_config: StageConfig) -> None:
        self.base_route = route
        self.sync_waypoints()
        self.replan(stage_config)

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
