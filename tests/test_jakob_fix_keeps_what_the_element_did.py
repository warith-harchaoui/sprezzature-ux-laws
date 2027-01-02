"""
Jakob's fixer turns a fake button into a real one and changes nothing else.

Two ways it changed more, found on 2026-12-10. A ``<button>`` with no
``type`` inside a ``<form>`` is a submit button, so the rewritten
``<div onclick>`` submitted the form it sat in. A clickable card holding a
``<p>`` or a ``<div>`` became a ``<button>`` around block content, which HTML
does not allow there. A third, in the check: an ``onclick`` container whose
real controls sit deeper than its direct children was reported as a fake
button, though it is event delegation over real controls.
"""

from __future__ import annotations

from pathlib import Path

from sprezzature_ux_laws import audit_html, fix_file


def _fix(tmp_path: Path, html: str) -> str:
    page = tmp_path / "p.html"
    page.write_text(html, encoding="utf-8")
    fix_file(page, {"jakob"})
    return page.read_text(encoding="utf-8")


def test_jakob_fix_writes_a_button_that_does_not_submit(tmp_path: Path) -> None:
    out = _fix(tmp_path, '<form><div onclick="go()">Go</div></form>\n')
    assert out == '<form><button type="button" onclick="go()">Go</button></form>\n'


def test_jakob_fix_keeps_a_type_already_written(tmp_path: Path) -> None:
    out = _fix(tmp_path, '<form><span role="button" type="submit">Go</span></form>\n')
    assert out == '<form><button type="submit">Go</button></form>\n'


def test_jakob_fix_leaves_a_card_with_block_content(tmp_path: Path) -> None:
    html = '<div onclick="open()"><p>Card</p><div>more</div></div>\n'
    assert _fix(tmp_path, html) == html
    assert audit_html(html, {"jakob"})


def test_jakob_does_not_flag_a_container_of_real_controls() -> None:
    html = '<div onclick="pick(event)"><ul><li><button>A</button></li></ul></div>'
    assert not audit_html(html, {"jakob"})


def test_no_fixer_writes_into_the_text_of_a_textarea(tmp_path: Path) -> None:
    """A textarea's content is what the user typed, on every Python version."""
    html = (
        '<div class="px-4 bg-blue-600"><textarea class="min-h-11 focus-visible:ring-2">'
        '<button class="p-2">x</button><div onclick="a()">y</div></textarea></div>\n'
    )
    page = tmp_path / "p.html"
    page.write_text(html, encoding="utf-8")
    fix_file(page, {"fitts", "aesthetic-usability", "jakob", "miller"})
    assert page.read_text(encoding="utf-8") == html


def test_jakob_fix_rewrites_the_element_the_finding_is_about(tmp_path: Path) -> None:
    """The styled span of a labelled checkbox became a button, which no longer ticks the box."""
    skin = '<label><input type="checkbox"><span class="cursor-pointer">Style</span></label>'
    out = _fix(tmp_path, skin + '<div onclick="a()">Menu</div>\n')
    assert out == skin + '<button type="button" onclick="a()">Menu</button>\n'


def test_jakob_fix_rewrites_every_fake_button_of_a_line(tmp_path: Path) -> None:
    out = _fix(tmp_path, '<div onclick="a()">A</div><p>é</p><span role="button">B</span>\n')
    assert out == '<button type="button" onclick="a()">A</button><p>é</p><button type="button">B</button>\n'
