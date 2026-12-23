"""Paths and tunables shared across the package. All distances in metres, times in seconds."""

from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
ROOT_DIR = PACKAGE_DIR.parent
DATA_DIR = PACKAGE_DIR / "data"
STATIC_DIR = PACKAGE_DIR / "ui" / "static"
ROUTES_DIR = DATA_DIR / "routes"
STATIC_URL = "/trailhead-static"
"""Not /static, which Gradio uses for its own files."""

USER_AGENT = "Trailhead/0.2 (+https://github.com/xandie985/TrailHead)"

# Upload limits: the demo runs on shared CPU hardware.
MAX_GPX_BYTES = 10 * 1024 * 1024
MAX_GPX_POINTS = 30_000

POI_BUFFER_M = 150.0
PROXIMITY_ALERT_M = 150.0
CHECKPOINT_INTERVAL_M = 1000.0
OFF_ROUTE_ENTER_M = 50.0
OFF_ROUTE_EXIT_M = 30.0
OFF_ROUTE_DWELL_S = 15.0
HIGH_ALTITUDE_M = 2400.0
