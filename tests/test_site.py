"""The Pages build only needs files that exist in the repo, and every page links to real assets."""
import re

from publish import site


def test_listed_docs_exist():
    for d in site.DOCS:
        assert (site.REPO_ROOT / "docs" / f"{d}.md").exists(), d


def test_page_assets_exist():
    root = site.REPO_ROOT / "site"
    for page in root.glob("*.html"):
        for ref in re.findall(r'(?:src|href)="((?:assets|vendor)/[^"]+)"', page.read_text()):
            assert (root / ref).exists(), f"{page.name}: {ref}"
