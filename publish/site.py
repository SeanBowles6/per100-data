"""Assemble the GitHub Pages site in _site/ (not committed).

    site/                 HTML, CSS, JS, vendored libraries (Leaflet, marked)
    outputs/      ->  _site/data/      the JSON the pages read (same files the Per100 site uses)
    docs/*.md     ->  _site/docs/      rendered in the browser by doc.html
    analysis/figures/*.png -> _site/figures/

Usage: python -m publish.site    (then: python -m http.server -d _site 8000)
"""

from __future__ import annotations

import shutil
from pathlib import Path

# Standard library only, so the Pages workflow needs no pip install.
REPO_ROOT = Path(__file__).resolve().parents[1]

OUT = REPO_ROOT / "_site"
DOCS = ["findings", "methodology", "fatigue_index", "json_format", "automation", "data_dictionary", "known_issues"]


def build() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(REPO_ROOT / "site", OUT)
    shutil.copytree(REPO_ROOT / "outputs", OUT / "data", ignore=shutil.ignore_patterns(".gitkeep"))
    (OUT / "docs").mkdir()
    for d in DOCS:
        shutil.copy(REPO_ROOT / "docs" / f"{d}.md", OUT / "docs" / f"{d}.md")
    shutil.copytree(REPO_ROOT / "analysis" / "figures", OUT / "figures")
    (OUT / ".nojekyll").write_text("")
    print(f"built {OUT} ({sum(f.stat().st_size for f in OUT.rglob('*') if f.is_file()) / 1e6:.1f} MB)")


if __name__ == "__main__":
    build()
