"""The project page in site/ has no build step, so check its links here."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
HTML = (SITE / "index.html").read_text(encoding="utf-8")
REPO_FILE = "https://github.com/xandie985/TrailHead/blob/main/"
LINKS = sorted(set(re.findall(r'(?:src|href)="([^"]+)"', HTML)))


@pytest.mark.parametrize("link", LINKS)
def test_link_has_a_target(link):
    if link.startswith("#"):
        assert HTML.count(f'id="{link[1:]}"') == 1
    elif link.startswith(REPO_FILE):
        assert (ROOT / link.removeprefix(REPO_FILE)).is_file()
    elif not link.startswith(("https://", "data:")):
        assert (SITE / link).is_file()


def test_fonts_and_ids():
    css = (SITE / "style.css").read_text(encoding="utf-8")
    for font in re.findall(r"url\(([^)]+)\)", css):
        assert (SITE / font).is_file()
    ids = re.findall(r'\bid="([^"]+)"', HTML)
    assert len(ids) == len(set(ids))
