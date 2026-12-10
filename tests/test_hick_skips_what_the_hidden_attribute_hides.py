"""
Hick's rule counts what a screen shows, and ``hidden`` shows nothing.

The rule read Tailwind's ``hidden`` class and not the HTML ``hidden``
attribute, so a sub-menu that a script reveals on demand was charged to the
reader as if every entry were on screen at once.
"""

from __future__ import annotations

from sprezzature_ux_laws import audit_html


def test_hick_skips_links_under_the_hidden_attribute() -> None:
    links = "".join(f'<a href="/{i}">{i}</a>' for i in range(10))
    html = f'<nav><a href="/">Home</a><button>More</button><div hidden>{links}</div></nav>'
    assert not audit_html(html, {"hick"})


def test_hick_still_counts_links_on_screen() -> None:
    links = "".join(f'<a href="/{i}">{i}</a>' for i in range(10))
    assert audit_html(f"<nav>{links}</nav>", {"hick"})
