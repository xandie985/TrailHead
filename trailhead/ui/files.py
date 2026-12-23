"""Downloads built in the browser, and removal of what visitors upload."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from collections.abc import Iterable
from pathlib import Path

log = logging.getLogger(__name__)

UPLOAD_DIR = Path(tempfile.gettempdir()) / f"trailhead-uploads-{getattr(os, 'getuid', lambda: 0)()}"
MAX_AGE_S = 3600
SWEEP_EVERY_S = 600


def save_js(filename: str, mime: str) -> str:
    """JavaScript that saves its text argument as a file, so no copy is made on the server."""
    return f"""(text) => {{
  if (!text) return;
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([text], {{ type: {json.dumps(mime)} }}));
  link.download = {json.dumps(filename)};
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}}"""


def remove_old_files(folders: Iterable[Path], max_age_s: float = MAX_AGE_S) -> None:
    oldest = time.time() - max_age_s
    for folder in folders:
        for path in sorted(folder.rglob("*"), reverse=True):  # children before their folder
            try:
                if path.lstat().st_mtime >= oldest:
                    continue
                if path.is_dir() and not path.is_symlink():
                    if not any(path.iterdir()):
                        path.rmdir()
                else:
                    path.unlink()
            except FileNotFoundError:
                continue
            except OSError as error:
                log.warning("could not remove an old upload: %s", error)


def start_cleaner(folders: tuple[Path, ...]) -> None:
    """Remove old uploads for as long as the server runs."""

    def run() -> None:
        while True:
            remove_old_files(folders)
            time.sleep(SWEEP_EVERY_S)

    threading.Thread(target=run, name="upload-cleaner", daemon=True).start()
