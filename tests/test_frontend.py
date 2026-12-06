"""Static checks on the frontend (no browser needed).

Catches the usual breakages: JS looking up an element id that the HTML no
longer has, or importing a name a module doesn't export.
"""

import re
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "static"
PAGES = {"play.js": "play.html", "host.js": "host.html"}


def html_ids(page: str) -> set[str]:
    return set(re.findall(r'\bid="([^"]+)"', (STATIC / page).read_text()))


@pytest.mark.parametrize(("script", "page"), PAGES.items())
def test_every_id_used_in_js_exists_in_html(script, page):
    js = (STATIC / "js" / script).read_text()
    used = set(re.findall(r"""["'`]#([A-Za-z][\w-]*)""", js))
    missing = used - html_ids(page) - {"toast"}  # toast is created on demand
    assert not missing, f"{script} uses ids missing from {page}: {sorted(missing)}"


def test_js_imports_match_exports():
    for script in (STATIC / "js").glob("*.js"):
        for names, module in re.findall(
            r"import\s*\{([^}]*)\}\s*from\s*\"\./([\w.]+)\"", script.read_text()
        ):
            source = (STATIC / "js" / module).read_text()
            exported = set(
                re.findall(r"export\s+(?:async\s+)?(?:function|class|const|let)\s+([\w$]+)", source)
            )
            wanted = {n.strip() for n in names.split(",") if n.strip()}
            assert wanted <= exported, f"{script.name} imports {wanted - exported} from {module}"


def test_pages_reference_existing_assets():
    for page in STATIC.glob("*.html"):
        for asset in re.findall(r'(?:src|href)="/static/([^"]+)"', page.read_text()):
            assert (STATIC / asset).exists(), f"{page.name} references missing {asset}"
