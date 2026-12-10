"""
The HTTP surface reads a bounded document.

``POST /v1/audit`` took an ``html`` string of any length from anyone the
server answers, and the audit holds the whole document in memory several
times over. A body above ``MAX_HTML_CHARS`` is refused with 422 before any
check runs.
"""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from sprezzature_ux_laws import api  # noqa: E402


def test_api_refuses_an_unbounded_body() -> None:
    client = TestClient(api.app)
    over = "x" * (api.MAX_HTML_CHARS + 1)
    assert client.post("/v1/audit", json={"html": over}).status_code == 422


def test_api_reads_a_body_at_the_bound() -> None:
    client = TestClient(api.app)
    page = "<p>x</p>"
    assert len(page) <= api.MAX_HTML_CHARS
    assert client.post("/v1/audit", json={"html": page}).status_code == 200
