"""
Hostile HTML is audited in time proportional to its size.

The HTTP and MCP surfaces audit markup sent by anyone. On 2026-12-10, 200 000
``<`` characters took 39 s (one regular expression in the Miller rule backtracked
over them), 50 000 clock times on one line took 145 s (each looked back to the
start of the line for a tag), and a ``<nav>`` holding 2 000 links under 3 000
nested ``<div>`` took 7 s (every link walked every ancestor, for every nav).
Each now takes a fraction of a second. The bound below is loose on purpose: it
tells a linear pass from a quadratic one, not a fast machine from a slow one.
"""

from __future__ import annotations

import time

import pytest

from sprezzature_ux_laws import audit_html

CASES = {
    "angle brackets": "<" * 200_000,
    "times on one line": "<p>" + "12:30 " * 50_000 + "</p>",
    "deep nav": "<nav>" + "<div>" * 3000 + "<a>x</a>" * 2000 + "</div>" * 3000 + "</nav>",
    "clickable divs": '<div onclick="f()">x</div>\n' * 6000,
    "status spans": "<div>" + '<span class="text-red-500">x</span>\n' * 6000 + "</div>",
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_hostile_html_audits_in_linear_time(name: str) -> None:
    started = time.perf_counter()
    audit_html(CASES[name])
    assert time.perf_counter() - started < 10, name
