"""Short-lived download files, one private directory per request."""

from __future__ import annotations

import shutil
import tempfile
import time
from pathlib import Path

_BASE = Path(tempfile.gettempdir()) / "trailhead-downloads"
_MAX_AGE_S = 3600


def write_download(filename: str, text: str) -> str:
    """Write text to a fresh directory, so concurrent visitors never share a path."""
    _BASE.mkdir(mode=0o700, exist_ok=True)
    for old in _BASE.iterdir():
        if time.time() - old.stat().st_mtime > _MAX_AGE_S:
            shutil.rmtree(old, ignore_errors=True)
    path = Path(tempfile.mkdtemp(dir=_BASE)) / filename
    path.write_text(text, encoding="utf-8")
    return str(path)
