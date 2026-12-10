"""
The repair half of the loop reaches the HTTP and MCP surfaces too.

``--fix`` existed on the command line and in ``fix_file``; an agent or a
service holding markup could audit it and not repair it. ``fix_html`` is the
engine both now call, and ``POST /v1/fix`` (MCP tool ``fix_interface``)
returns the repaired markup without writing anything.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sprezzature_ux_laws import fix_file, fix_html

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from sprezzature_ux_laws.api import app  # noqa: E402

PAGE = (
    '<div class="px-4 bg-blue-600"><button class="p-2">Go</button></div>\n'
    '<form><div onclick="go()" class="p-2">Send</div></form>\n'
    "<p>Order 123456789</p>\n"
)


def test_fix_html_and_fix_file_agree(tmp_path: Path) -> None:
    page = tmp_path / "p.html"
    page.write_text(PAGE, encoding="utf-8")
    applied, unfixable, remaining = fix_file(page)
    html, applied2, unfixable2, remaining2 = fix_html(PAGE)
    assert page.read_text(encoding="utf-8") == html
    assert (applied, unfixable, len(remaining)) == (applied2, unfixable2, len(remaining2))


def test_the_api_returns_the_repaired_markup() -> None:
    client = TestClient(app)
    answer = client.post("/v1/fix", json={"html": PAGE}).json()
    assert answer["html"] == fix_html(PAGE)[0]
    assert '<button type="button" onclick="go()"' in answer["html"]
    assert answer["applied"] > 0


def test_the_fix_route_refuses_an_unknown_law() -> None:
    client = TestClient(app)
    assert client.post("/v1/fix", json={"html": PAGE, "laws": ["nope"]}).status_code == 400


def test_the_fix_route_is_an_mcp_tool() -> None:
    mcp = pytest.importorskip("sprezzature_ux_laws.mcp")
    assert "fix_interface" in {t.name for t in mcp.mcp.tools}
