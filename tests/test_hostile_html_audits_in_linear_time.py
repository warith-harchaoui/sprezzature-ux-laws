"""
Hostile HTML is audited in time proportional to its size.

The HTTP and MCP surfaces audit markup sent by anyone. On 2026-12-10, 200 000
``<`` characters took 39 s (one regular expression in the Miller rule backtracked
over them), 50 000 clock times on one line took 145 s (each looked back to the
start of the line for a tag), and a ``<nav>`` holding 2 000 links under 3 000
nested ``<div>`` took 7 s (every link walked every ancestor, for every nav).
Each now takes a fraction of a second. The test doubles each input and checks
that the CPU time does not quadruple: it tells a linear pass from a quadratic
one, not a fast machine from a slow one, nor an idle machine from a busy one.
"""

from __future__ import annotations

import time

import pytest

from sprezzature_ux_laws import audit_html

#: Each case at size ``n``. Measured at ``n`` and ``2n``: a linear pass about
#: doubles, a quadratic one quadruples.
CASES = {
    "angle brackets": lambda n: "<" * (200 * n),
    "times on one line": lambda n: "<p>" + "12:30 " * (50 * n) + "</p>",
    "deep nav": lambda n: "<nav>" + "<div>" * (3 * n) + "<a>x</a>" * (2 * n) + "</div>" * (3 * n) + "</nav>",
    "clickable divs": lambda n: '<div onclick="f()">x</div>\n' * (6 * n),
    "status spans": lambda n: "<div>" + '<span class="text-red-500">x</span>\n' * (6 * n) + "</div>",
}

#: Below this many CPU seconds at ``2n``, a case is fast whatever its growth:
#: the ratio of two tiny timings is noise.
_FAST_ENOUGH = 0.5


def _cpu_seconds(html: str) -> float:
    """The best of two audits, in CPU time: wall time measured the machine's load."""
    best = float("inf")
    for _ in range(2):
        started = time.process_time()
        audit_html(html)
        best = min(best, time.process_time() - started)
    return best


@pytest.mark.parametrize("name", sorted(CASES))
def test_hostile_html_audits_in_linear_time(name: str) -> None:
    make = CASES[name]
    single, double = _cpu_seconds(make(250)), _cpu_seconds(make(500))
    assert double < 10, f"{name}: {double:.1f} s of CPU at the larger size"
    if double < _FAST_ENOUGH:
        return
    assert double / single < 3, f"{name}: {single:.2f} s -> {double:.2f} s when the input doubled"
