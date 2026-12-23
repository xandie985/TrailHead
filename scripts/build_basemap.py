"""Cut the offline map for the example routes out of a daily Protomaps build.

    python scripts/build_basemap.py 20261223 --pmtiles /path/to/pmtiles

Needs the pmtiles command (https://github.com/protomaps/go-pmtiles/releases). Only the tiles in
the area are downloaded. Map data © OpenStreetMap contributors, ODbL.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trailhead import config
from trailhead.services.gpx_io import load_gpx, route_bbox

MARGIN_M = 1500.0
MAX_ZOOM = 15


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "build", help="build date, YYYYMMDD, as listed on maps.protomaps.com/builds"
    )
    parser.add_argument("--pmtiles", default="pmtiles", help="path of the pmtiles command")
    args = parser.parse_args()

    points = [
        point
        for path in config.ROUTES_DIR.glob("*.gpx")
        for point in load_gpx(path, fetch_missing_elevation=False, fetch_pois=False).points
    ]
    bbox = [round(edge, 4) for edge in route_bbox(points, MARGIN_M)]
    folder = config.STATIC_DIR / "basemap"
    folder.mkdir(exist_ok=True)
    target = folder / "area.pmtiles"
    subprocess.run(
        [
            args.pmtiles,
            "extract",
            f"https://build.protomaps.com/{args.build}.pmtiles",
            str(target),
            f"--bbox={','.join(map(str, bbox))}",
            f"--maxzoom={MAX_ZOOM}",
        ],
        check=True,
    )
    manifest = {
        "file": target.name,
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
        "bbox": bbox,
        "minzoom": 0,
        "maxzoom": MAX_ZOOM,
        "attribution": "© OpenStreetMap contributors, Protomaps",
        "build": args.build,
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
