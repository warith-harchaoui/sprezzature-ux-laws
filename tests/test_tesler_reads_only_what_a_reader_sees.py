"""
Tesler's rule asks a timezone of clock times a reader sees, nothing else.

It read every raw line: the ternary ``narrow?20:22`` in an inline script, the
``1:22`` of a court docket number in a URL, and a lecture timestamp such as
``48:00`` were all reported as clock times missing a timezone (297 warnings
over 509 real pages on 2026-12-10, most of them none of those).
"""

from __future__ import annotations

import pytest

from sprezzature_ux_laws import audit_html


@pytest.mark.parametrize(
    "html",
    [
        "<script>var fs = narrow?20:22;</script>",
        "<style>a{grid-area:1/2}</style><p>x</p>",
        '<a href="https://example.org/docket/1:22-cv-01461/">docket</a>',
        "<p>Case 1:22-cv-01461 was filed.</p>",
        "<p>The talk turns at 48:00 and ends at 59:59.</p>",
        "<pre><code>sleep 10:30</code></pre>",
        '<div data-at="14:30">x</div>',
        "<!-- 14:30 -->",
        "<p>A screen ratio of 16:9.</p>",
        "<p>Between 2:45 and 2:47 p.m. Chicago time.</p>",
        "<p>At 14:14 universal time.</p>",
        "<p>Ouverture à 9:30, heure de Paris.</p>",
        '<input aria-label="Seek" type="range" aria-valuetext="0:00">',
    ],
)
def test_tesler_leaves_what_is_no_clock_time(html: str) -> None:
    assert not audit_html(html, {"tesler"}), html


@pytest.mark.parametrize(
    "html",
    [
        "<p>Meeting at 14:30.</p>",
        "<p>Opens 9:00-17:00</p>",
        "<p>At <b>14:30</b>, on the dot</p>",
        '<span title="Next departure 14:30">Departure</span>',
    ],
)
def test_tesler_still_asks_a_clock_time_for_its_zone(html: str) -> None:
    assert audit_html(html, {"tesler"}), html


def test_tesler_reports_the_line_the_time_is_on() -> None:
    findings = audit_html("<p>\nfirst\n</p>\n<p>at 14:30</p>\n", {"tesler"})
    assert [f.line for f in findings] == [4]
