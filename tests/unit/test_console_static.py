"""The console is served by the API and works offline: no CDN, no web fonts, no build step."""

import re
from pathlib import Path

from fastapi.testclient import TestClient

from callguard.api.app import STATIC, create_app

ROOT = Path(__file__).resolve().parents[2]
FILES = sorted(p for p in STATIC.rglob("*") if p.is_file())


def test_console_is_served() -> None:
    client = TestClient(
        create_app(ROOT / "policies", ROOT / "models" / "semantic_v1", ROOT / "data")
    )
    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-cache"
    assert client.get("/static/js/api.js").headers["cache-control"] == "no-cache"
    for asset in re.findall(r'(?:src|href)="(/static/[^"]+)"', page.text):
        assert client.get(asset).status_code == 200
    for module in sorted(STATIC.rglob("*.js")):
        path = "/static/" + module.relative_to(STATIC).as_posix()
        assert client.get(path).status_code == 200


def test_no_external_resources() -> None:
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        assert not re.search(
            r"https?://(?!localhost)", text.replace("http://www.w3.org/2000/svg", "")
        ), path
        assert "@import" not in text and "@font-face" not in text, path


def test_imports_resolve() -> None:
    for module in STATIC.rglob("*.js"):
        for target in re.findall(r'from "(\.[^"]+)"', module.read_text(encoding="utf-8")):
            assert (module.parent / target).resolve().exists(), (module.name, target)


def test_copy_follows_the_brief() -> None:
    """Sentence case, no arrows in buttons, no "A · B · C" strings."""
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        assert "→" not in text and " · " not in text, path
        assert "text-transform: uppercase" not in text, path
