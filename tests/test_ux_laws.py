"""Tests for sprezzature_ux_laws and its core auditor script."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from sprezzature_ux_laws import LAW_REGISTRY, audit_html, fix_file

# The script uses sys.path insertion at import time; mirror that for tests.
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))


def test_package_imports() -> None:
    """sprezzature_ux_laws is importable with correct metadata."""
    import sprezzature_ux_laws

    # The version itself is checked against pyproject.toml and the
    # CHANGELOG in test_release_consistency.py. Asserting the literal
    # here only made the next release a red build.
    assert sprezzature_ux_laws.__version__
    assert sprezzature_ux_laws.__author__ == "Warith HARCHAOUI"


def test_law_registry_keys() -> None:
    """The registry exposes the expected law slugs."""
    from audit_laws_of_ux import LAW_REGISTRY

    assert "fitts" in LAW_REGISTRY
    assert "hick" in LAW_REGISTRY
    assert len(LAW_REGISTRY) >= 8


def test_fitts_flags_small_button(tmp_path: Path) -> None:
    """A button with no 44 px hit-area class raises a Fitts finding."""
    from audit_laws_of_ux import audit_file

    page = tmp_path / "page.html"
    page.write_text(
        '<!DOCTYPE html><html><body>'
        '<button class="px-4">Go</button>'
        '</body></html>',
        encoding="utf-8",
    )
    findings = audit_file(page, {"fitts"})
    assert any(f.law == "fitts" for f in findings)


def test_clean_button_passes_fitts(tmp_path: Path) -> None:
    """A button with min-h-11 (44 px) produces no Fitts finding."""
    from audit_laws_of_ux import audit_file

    page = tmp_path / "ok.html"
    page.write_text(
        '<!DOCTYPE html><html><body>'
        '<button class="min-h-11 px-4">Go</button>'
        '</body></html>',
        encoding="utf-8",
    )
    findings = audit_file(page, {"fitts"})
    assert not [f for f in findings if f.law == "fitts"]


def test_format_json_is_valid_json() -> None:
    """format_json emits parseable JSON for an empty finding list."""
    from audit_laws_of_ux import format_json

    assert json.loads(format_json([])) == []


def test_discover_finds_html(tmp_path: Path) -> None:
    """discover() collects .html files under a directory target."""
    from audit_laws_of_ux import discover

    (tmp_path / "a.html").write_text("<html></html>", encoding="utf-8")
    (tmp_path / "b.txt").write_text("nope", encoding="utf-8")
    found = discover([tmp_path])
    names = {p.name for p in found}
    assert "a.html" in names
    assert "b.txt" not in names


# ── Hick's Law ──────────────────────────────────────────────────────────────


def test_hick_flags_overcrowded_nav(tmp_path: Path) -> None:
    """A <nav> with 8 top-level links raises a Hick finding (> 7 threshold)."""
    from audit_laws_of_ux import audit_file

    links = "".join(f'<a href="/p{i}">Item {i}</a>' for i in range(8))
    page = tmp_path / "nav.html"
    page.write_text(
        f"<!DOCTYPE html><html><body><nav>{links}</nav></body></html>",
        encoding="utf-8",
    )
    findings = audit_file(page, {"hick"})
    hick = [f for f in findings if f.law == "hick"]
    assert len(hick) == 1
    assert hick[0].severity == "error"


def test_hick_allows_seven_item_nav(tmp_path: Path) -> None:
    """A <nav> with exactly 7 top-level links stays under the threshold."""
    from audit_laws_of_ux import audit_file

    links = "".join(f'<a href="/p{i}">Item {i}</a>' for i in range(7))
    page = tmp_path / "nav_ok.html"
    page.write_text(
        f"<!DOCTYPE html><html><body><nav>{links}</nav></body></html>",
        encoding="utf-8",
    )
    findings = audit_file(page, {"hick"})
    assert not [f for f in findings if f.law == "hick"]


def test_hick_counts_breakpoints_apart_not_together(tmp_path: Path) -> None:
    """
    A responsive header is counted per breakpoint, not as a union.

    Six links marked ``hidden sm:inline`` and a hamburger marked
    ``sm:hidden`` never paint together: desktop shows seven choices with
    the logo, a phone shows two. Adding both sets gives eight and a false
    error, which is what this guards against.
    """
    from audit_laws_of_ux import audit_file

    links = "".join(
        f'<a href="/p{i}" class="hidden sm:inline">Item {i}</a>' for i in range(6)
    )
    page = tmp_path / "responsive_nav.html"
    page.write_text(
        "<!DOCTYPE html><html><body><nav>"
        f'<a href="/" class="flex">Home</a>{links}'
        '<button class="sm:hidden">Menu</button>'
        "</nav></body></html>",
        encoding="utf-8",
    )
    assert not [f for f in audit_file(page, {"hick"}) if f.law == "hick"]


def test_hick_still_flags_a_crowded_desktop_row(tmp_path: Path) -> None:
    """Eight links visible at the same breakpoint are still eight choices."""
    from audit_laws_of_ux import audit_file

    links = "".join(
        f'<a href="/p{i}" class="hidden sm:inline">Item {i}</a>' for i in range(8)
    )
    page = tmp_path / "crowded_nav.html"
    page.write_text(
        "<!DOCTYPE html><html><body><nav>"
        f'{links}<button class="sm:hidden">Menu</button>'
        "</nav></body></html>",
        encoding="utf-8",
    )
    hick = [f for f in audit_file(page, {"hick"}) if f.law == "hick"]
    assert len(hick) == 1
    assert "on desktop" in hick[0].message


def test_hick_skips_a_control_hidden_at_every_width(tmp_path: Path) -> None:
    """A bare ``hidden`` with nothing to unhide it is not a choice at all."""
    from audit_laws_of_ux import audit_file

    links = "".join(f'<a href="/p{i}" class="flex">Item {i}</a>' for i in range(7))
    page = tmp_path / "hidden_extra.html"
    page.write_text(
        "<!DOCTYPE html><html><body><nav>"
        f'{links}<a href="/secret" class="hidden">Never shown</a>'
        "</nav></body></html>",
        encoding="utf-8",
    )
    assert not [f for f in audit_file(page, {"hick"}) if f.law == "hick"]


# ── Miller's Law ────────────────────────────────────────────────────────────


def test_miller_leaves_an_acronym_with_a_number_alone(tmp_path: Path) -> None:
    """
    ``GMTED2010`` is a dataset name, not a code to chunk.

    The fixer used to rewrite it as ``G MTED 2010`` with two non-breaking
    spaces inside the word, and that reached the published site.
    """
    from audit_laws_of_ux import audit_file

    page = tmp_path / "acronym.html"
    page.write_text(
        "<!DOCTYPE html><html><body><p>Relief from real GMTED2010 elevation.</p>"
        "</body></html>",
        encoding="utf-8",
    )
    assert not [f for f in audit_file(page, {"miller"}) if f.law == "miller"]


def test_miller_still_flags_a_long_digit_run(tmp_path: Path) -> None:
    """A card-number-shaped run is still worth chunking."""
    from audit_laws_of_ux import audit_file

    page = tmp_path / "card.html"
    page.write_text(
        "<!DOCTYPE html><html><body><p>Card 4111111111111111 on file.</p>"
        "</body></html>",
        encoding="utf-8",
    )
    assert [f for f in audit_file(page, {"miller"}) if f.law == "miller"]



def test_miller_flags_long_digit_bearing_run(tmp_path: Path) -> None:
    """An unbroken run of >= 8 alphanumerics with a digit raises a Miller finding."""
    from audit_laws_of_ux import audit_file

    page = tmp_path / "miller.html"
    page.write_text(
        "<!DOCTYPE html><html><body>"
        "<p>Your order reference is AB1234567X, keep it safe.</p>"
        "</body></html>",
        encoding="utf-8",
    )
    findings = audit_file(page, {"miller"})
    miller = [f for f in findings if f.law == "miller"]
    assert len(miller) == 1
    assert "AB1234567X" in miller[0].message


def test_miller_ignores_pure_alphabetic_word(tmp_path: Path) -> None:
    """A long pure-alphabetic word (ordinary English) is not flagged."""
    from audit_laws_of_ux import audit_file

    page = tmp_path / "miller_ok.html"
    page.write_text(
        "<!DOCTYPE html><html><body>"
        "<p>Our collaborators appreciate the implementation.</p>"
        "</body></html>",
        encoding="utf-8",
    )
    findings = audit_file(page, {"miller"})
    assert not [f for f in findings if f.law == "miller"]


# ── Choice Overload ─────────────────────────────────────────────────────────


def test_choice_overload_flags_wide_pricing_grid(tmp_path: Path) -> None:
    """A pricing grid with 5 column children raises a Choice-Overload finding."""
    from audit_laws_of_ux import audit_file

    cols = "".join(f'<article>Plan {i}</article>' for i in range(5))
    page = tmp_path / "pricing.html"
    page.write_text(
        f'<!DOCTYPE html><html><body>'
        f'<section class="pricing grid grid-cols-5">{cols}</section>'
        f"</body></html>",
        encoding="utf-8",
    )
    findings = audit_file(page, {"choice-overload"})
    co = [f for f in findings if f.law == "choice-overload"]
    assert len(co) == 1
    assert co[0].severity == "warning"


def test_choice_overload_allows_four_column_grid(tmp_path: Path) -> None:
    """A pricing grid with exactly 4 columns stays under the threshold."""
    from audit_laws_of_ux import audit_file

    cols = "".join(f'<article>Plan {i}</article>' for i in range(4))
    page = tmp_path / "pricing_ok.html"
    page.write_text(
        f'<!DOCTYPE html><html><body>'
        f'<section class="pricing grid grid-cols-4">{cols}</section>'
        f"</body></html>",
        encoding="utf-8",
    )
    findings = audit_file(page, {"choice-overload"})
    assert not [f for f in findings if f.law == "choice-overload"]


# ── Selective Attention ─────────────────────────────────────────────────────


def test_selective_attention_flags_colour_only_status(tmp_path: Path) -> None:
    """A status <span> using colour alone (no word, no icon) raises a finding."""
    from audit_laws_of_ux import audit_file

    page = tmp_path / "status.html"
    page.write_text(
        '<!DOCTYPE html><html><body>'
        '<span class="text-red-700">3.2</span>'
        "</body></html>",
        encoding="utf-8",
    )
    findings = audit_file(page, {"selective-attention"})
    sel = [f for f in findings if f.law == "selective-attention"]
    assert len(sel) == 1
    assert sel[0].severity == "warning"


def test_selective_attention_allows_status_word(tmp_path: Path) -> None:
    """A status <span> whose text names the status is not flagged."""
    from audit_laws_of_ux import audit_file

    page = tmp_path / "status_ok.html"
    page.write_text(
        '<!DOCTYPE html><html><body>'
        '<span class="text-red-700">Error</span>'
        "</body></html>",
        encoding="utf-8",
    )
    findings = audit_file(page, {"selective-attention"})
    assert not [f for f in findings if f.law == "selective-attention"]


def test_selective_attention_allows_icon_child(tmp_path: Path) -> None:
    """A status <span> that wraps an <svg> icon has a second channel."""
    from audit_laws_of_ux import audit_file

    page = tmp_path / "status_icon.html"
    page.write_text(
        '<!DOCTYPE html><html><body>'
        '<span class="text-red-700"><svg></svg>3.2</span>'
        "</body></html>",
        encoding="utf-8",
    )
    findings = audit_file(page, {"selective-attention"})
    assert not [f for f in findings if f.law == "selective-attention"]


# ── Tesler's Law ─────────────────────────────────────────────────────────────


def test_tesler_flags_bare_time(tmp_path: Path) -> None:
    """A plain HH:MM with no timezone token nearby raises a Tesler finding."""
    from audit_laws_of_ux import audit_file

    page = tmp_path / "time.html"
    page.write_text(
        "<!DOCTYPE html><html><body>"
        "<p>The meeting starts at 14:30 sharp.</p>"
        "</body></html>",
        encoding="utf-8",
    )
    findings = audit_file(page, {"tesler"})
    tesler = [f for f in findings if f.law == "tesler"]
    assert len(tesler) == 1


def test_tesler_allows_time_with_named_zone(tmp_path: Path) -> None:
    """A HH:MM with a UTC token nearby is not flagged."""
    from audit_laws_of_ux import audit_file

    page = tmp_path / "time_ok.html"
    page.write_text(
        "<!DOCTYPE html><html><body>"
        "<p>The meeting starts at 14:30 UTC sharp.</p>"
        "</body></html>",
        encoding="utf-8",
    )
    findings = audit_file(page, {"tesler"})
    assert not [f for f in findings if f.law == "tesler"]


def test_tesler_allows_compact_zulu_suffix(tmp_path: Path) -> None:
    """Regression: 12:34Z (Zulu glued to the timestamp) must not be flagged.

    RE_TZ_TOKEN's ``\\bZ\\b`` alternative never matches here because ``4``
    and ``Z`` are both word characters, so no ``\\b`` boundary exists
    between them; the ``(?<=\\d)Z\\b`` alternative added alongside it
    covers exactly this compact ISO-8601 form.
    """
    from audit_laws_of_ux import audit_file

    page = tmp_path / "time_zulu.html"
    page.write_text(
        "<!DOCTYPE html><html><body>"
        "<p>Deploy window opens at 12:34Z sharp.</p>"
        "</body></html>",
        encoding="utf-8",
    )
    findings = audit_file(page, {"tesler"})
    assert not [f for f in findings if f.law == "tesler"]


# ── --fix mode ────────────────────────────────────────────────────────────


def test_fix_mode_applies_fitts_and_au_and_is_sane(tmp_path: Path) -> None:
    """--fix (via fix_file) repairs Fitts + Aesthetic-Usability findings.

    Builds a button with neither a 44px hit-area class nor a focus ring,
    runs the live fixer, and asserts: (1) at least one edit was applied,
    (2) re-auditing the fixed file shows no more Fitts/AU findings, and
    (3) the output HTML is still well-formed enough to keep the button
    text intact (a sanity check that the fixer didn't mangle the markup).
    """
    from audit_laws_of_ux import audit_file, fix_file

    page = tmp_path / "fixme.html"
    page.write_text(
        '<!DOCTYPE html><html><body>'
        '<button class="px-4 bg-blue-600">Go</button>'
        "</body></html>",
        encoding="utf-8",
    )
    applied, skipped, remaining = fix_file(
        page, {"fitts", "aesthetic-usability"}
    )
    assert applied >= 2  # min-h-11 + the three focus-ring tokens
    assert skipped == 0
    assert not remaining

    fixed_text = page.read_text(encoding="utf-8")
    assert "Go</button>" in fixed_text
    assert "min-h-11" in fixed_text
    assert "focus-visible:ring-2" in fixed_text

    # Re-auditing directly (not just trusting fix_file's own return value)
    # confirms the write actually landed on disk.
    post_findings = audit_file(page, {"fitts", "aesthetic-usability"})
    assert not post_findings


def test_fix_mode_is_idempotent(tmp_path: Path) -> None:
    """A second --fix pass on an already-fixed file applies zero edits."""
    from audit_laws_of_ux import fix_file

    page = tmp_path / "fixme_twice.html"
    page.write_text(
        '<!DOCTYPE html><html><body>'
        '<button class="px-4 bg-blue-600">Go</button>'
        "</body></html>",
        encoding="utf-8",
    )
    fix_file(page, {"fitts", "aesthetic-usability"})
    applied_again, _, remaining_again = fix_file(
        page, {"fitts", "aesthetic-usability"}
    )
    assert applied_again == 0
    assert not remaining_again


def test_miller_fix_leaves_the_markup_alone(tmp_path: Path) -> None:
    """The Miller fixer chunks the visible run, never the same run in a tag.

    The check strips tags and attribute values before it looks, so the run it
    reports is visible text. The fixer used to replace the first occurrence on
    the raw line, which is often an ``href`` or a ``data-`` value standing
    before the text: the link got non-breaking spaces inside its URL, and a
    second pass then chunked the text too, so the run looked clean.
    """
    from audit_laws_of_ux import fix_file

    nbsp = "\u00a0"
    page = tmp_path / "order.html"
    page.write_text(
        '<p><a href="/orders/AB12CD34EF">Order AB12CD34EF</a></p>\n'
        '<p data-sku="XAB12CD34EF">AB12CD34EF</p>\n',
        encoding="utf-8",
    )
    applied, _, remaining = fix_file(page, {"miller"})
    text = page.read_text(encoding="utf-8")

    assert 'href="/orders/AB12CD34EF"' in text
    assert 'data-sku="XAB12CD34EF"' in text
    assert f">Order AB12{nbsp}CD34{nbsp}EF</a>" in text
    assert f">AB12{nbsp}CD34{nbsp}EF</p>" in text
    # One edit per finding: the old fixer needed four for these two.
    assert applied == 2
    assert not remaining


def test_jakob_fix_rewrites_the_clickable_element_not_its_wrapper(tmp_path: Path) -> None:
    """The Jakob fixer turns the flagged element into a button, and only it.

    It used to rename the first ``<div>`` or ``<span>`` on the line and the
    first closing tag of that name: the wrapping card became a button, the
    next pass made the span a second button inside it, and the run reported
    nothing left on invalid HTML.
    """
    from audit_laws_of_ux import audit_file, fix_file

    page = tmp_path / "card.html"
    page.write_text(
        '<div class="card"><span onclick="go()">Open</span></div>\n'
        '<div role="button" class="tile"><span>inner</span> more</div>\n',
        encoding="utf-8",
    )
    applied, _, remaining = fix_file(page, {"jakob"})
    text = page.read_text(encoding="utf-8")

    assert '<div class="card"><button type="button" onclick="go()">Open</button></div>' in text
    assert '<button type="button" class="tile"><span>inner</span> more</button>' in text
    assert text.count("<button") == 2
    assert applied == 2
    assert not remaining
    assert not audit_file(page, {"jakob"})


def test_jakob_fix_leaves_a_multi_line_element_for_the_maintainer(tmp_path: Path) -> None:
    """An element whose closing tag is on another line is reported, not half-renamed."""
    from audit_laws_of_ux import fix_file

    original = '<span class="cursor-pointer"\n  >Open</span>\n'
    page = tmp_path / "multi.html"
    page.write_text(original, encoding="utf-8")
    applied, unfixable, remaining = fix_file(page, {"jakob"})

    assert applied == 0
    assert unfixable == 1
    assert [f.law for f in remaining] == ["jakob"]
    assert page.read_text(encoding="utf-8") == original


def test_fix_mode_dry_run_does_not_write(tmp_path: Path) -> None:
    """--fix --dry-run reports what would change without touching disk."""
    from audit_laws_of_ux import fix_file

    page = tmp_path / "dry.html"
    original = '<!DOCTYPE html><html><body><button class="px-4 bg-blue-600">Go</button></body></html>'
    page.write_text(original, encoding="utf-8")
    applied, skipped, remaining = fix_file(
        page, {"fitts", "aesthetic-usability"}, dry_run=True
    )
    assert applied >= 2
    assert remaining  # dry-run reports the pre-fix findings, unresolved
    assert page.read_text(encoding="utf-8") == original


def test_fix_mode_reports_unfixable_findings_as_skipped(tmp_path: Path) -> None:
    """Hick has no fixer: --fix leaves it in place and counts it as skipped."""
    from audit_laws_of_ux import fix_file

    links = "".join(f'<a href="/p{i}">Item {i}</a>' for i in range(8))
    page = tmp_path / "unfixable.html"
    page.write_text(
        f"<!DOCTYPE html><html><body><nav>{links}</nav></body></html>",
        encoding="utf-8",
    )
    applied, skipped, remaining = fix_file(page, {"hick"})
    assert applied == 0
    assert skipped == 1
    assert any(f.law == "hick" for f in remaining)


def test_fix_mode_counts_declined_fixer_as_skipped(tmp_path: Path) -> None:
    """A registered fixer that declines still counts as skipped, not lost.

    ``_insert_class_tokens`` (used by both the Fitts and Aesthetic-
    Usability fixers) can only add tokens to an existing ``class="..."``
    attribute; a link with no ``class`` attribute at all leaves the
    fixer with nothing to extend, so it returns ``mutated=False``. Before
    this test's regression, that case was neither counted as applied nor
    as skipped: the CLI's printed "N unfixable finding(s)" undercounted
    what still needed a human, even though the finding correctly stayed
    in ``remaining`` for CI to catch. Live and dry-run must agree.
    """
    from audit_laws_of_ux import fix_file

    page = tmp_path / "noclass.html"
    page.write_text(
        '<!DOCTYPE html><html><body><a href="/one">One</a></body></html>',
        encoding="utf-8",
    )
    applied, skipped, remaining = fix_file(page, {"aesthetic-usability"})
    assert applied == 0
    assert skipped == 1
    assert any(f.law == "aesthetic-usability" for f in remaining)

    page_dry = tmp_path / "noclass_dry.html"
    page_dry.write_text(
        '<!DOCTYPE html><html><body><a href="/one">One</a></body></html>',
        encoding="utf-8",
    )
    applied_dry, skipped_dry, remaining_dry = fix_file(
        page_dry, {"aesthetic-usability"}, dry_run=True
    )
    assert applied_dry == 0
    assert skipped_dry == 1
    assert any(f.law == "aesthetic-usability" for f in remaining_dry)


def test_a_page_with_no_tailwind_gets_one_answer_not_one_per_element() -> None:
    """The two scale checks say so once, instead of once per control.

    Fitts asks for `min-h-11` and Aesthetic-Usability for
    `focus-visible:ring-*`: both are Tailwind's scale, not the law. Pointed at
    a Framer export of a blog they produced 1368 findings, almost all the same
    sentence — a report nobody reads. And `--fix` would have written 1368
    Tailwind class names into a page with no Tailwind behind them: classes
    that style nothing, which is the quietest kind of damage.
    """
    from audit_laws_of_ux import audit_html

    framer = (
        '<html lang="en"><body><nav class="framer-abc123">'
        + "".join(f'<a class="framer-link" href="/{i}">Link {i}</a>' for i in range(12))
        + "</nav></body></html>"
    )
    scale = [f for f in audit_html(framer) if f.law in {"fitts", "aesthetic-usability"}]
    assert len(scale) == 2, [f"{f.law}:{f.line}" for f in scale]
    assert {f.law for f in scale} == {"fitts", "aesthetic-usability"}
    assert all(f.severity == "info" for f in scale), [f.severity for f in scale]
    # The laws that do not depend on the scale still speak.
    assert any(f.law == "hick" for f in audit_html(framer)), (
        "twelve links in a nav is a Hick finding whatever the stack is"
    )


def test_a_tailwind_page_is_still_measured_control_by_control() -> None:
    """The narrowing must not silence the stack the skill is written for."""
    from audit_laws_of_ux import audit_html

    tailwind = (
        '<html lang="en"><body>'
        '<button class="rounded-lg bg-brand-blue px-4 py-2 text-sm">Go</button>'
        "</body></html>"
    )
    laws = {f.law: f for f in audit_html(tailwind)}
    assert "aesthetic-usability" in laws, "a Tailwind button with no focus ring"
    assert laws["aesthetic-usability"].severity == "warning"
    assert laws["aesthetic-usability"].line > 0


def test_a_media_duration_is_not_a_time_of_day() -> None:
    """`0:00` beside a player's own attributes has no timezone to state.

    The markup is the read-along player `sprezzature-publish` writes into a
    page, so the audit was flagging the suite's own output three times on
    every narrated article — and the only remedy on offer was
    `--ignore tesler`, which drops the law on the clock times it is for.
    """
    from audit_laws_of_ux import audit_html

    player = (
        '<html lang="en"><body>'
        '<span class="ra-time" data-ra-elapsed>0:00</span>'
        '<span class="ra-time ra-time-total">3:31</span>'
        "</body></html>"
    )
    assert not [f for f in audit_html(player) if f.law == "tesler"]

    clock = '<html lang="en"><body><p>The meeting starts at 14:30.</p></body></html>'
    assert [f for f in audit_html(clock) if f.law == "tesler"], (
        "a bare clock time with no timezone is still the defect this law is for"
    )


def test_a_duration_in_an_attribute_is_recognised_too() -> None:
    """The unit is the enclosing tag, not a fixed character window.

    A player's slider carries `aria-valuetext="0:00"` forty-odd characters
    after the last thing that says it is a player, so a ±40 window sees only
    the end of an `aria-label` and warns. Seven of those survived the first
    narrowing, one per narrated article, all on markup this suite generates.
    """
    from audit_laws_of_ux import audit_html

    slider = (
        '<html lang="en"><body>'
        '<input class="ra-scrub" type="range" min="0" max="1000" value="0" '
        'step="1" data-ra-scrub aria-label="Move through the narration, a very '
        'long label indeed so the window cannot reach" aria-valuetext="0:00">'
        "</body></html>"
    )
    assert not [f for f in audit_html(slider) if f.law == "tesler"]


def test_a_clock_time_in_an_attribute_still_warns() -> None:
    """Widening the unit must not swallow the defect the law is for."""
    from audit_laws_of_ux import audit_html

    page = (
        '<html lang="en"><body>'
        '<span title="Next departure 14:30">Departure</span>'
        "</body></html>"
    )
    assert [f for f in audit_html(page) if f.law == "tesler"], (
        "a clock time in an attribute with no timezone is still a finding"
    )


def test_an_unknown_slug_in_ignore_is_refused_like_one_in_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--ignore`` with a misspelt slug exits 2, the same as ``--only``.

    It used to be accepted and skip nothing: the law the caller meant to
    silence still ran, and nothing said the flag had been ignored.
    """
    from audit_laws_of_ux import main

    page = tmp_path / "page.html"
    page.write_text("<p>ok</p>", encoding="utf-8")

    assert main(["--only", "bogus", str(page)]) == 2
    only_err = capsys.readouterr().err
    assert main(["--ignore", "bogus", str(page)]) == 2
    ignore_err = capsys.readouterr().err
    assert ignore_err == only_err == "Error: ValueError: unknown law(s): bogus\n"


def test_the_click_command_refuses_an_unknown_ignore_too(tmp_path: Path) -> None:
    """The click command hands ``--ignore`` to the same handler."""
    from click.testing import CliRunner

    from sprezzature_ux_laws.cli import main as click_main

    page = tmp_path / "page.html"
    page.write_text("<p>ok</p>", encoding="utf-8")
    result = CliRunner().invoke(click_main, ["--ignore", "bogus", str(page)])
    assert result.exit_code == 2


def test_a_missing_path_is_refused_by_the_per_tool_script(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``sprezzature-ux-laws-audit`` exits 2 on a path that does not exist.

    The click command already did (``click.Path(exists=True)``); the per-tool
    script skipped the target with a warning and exited 0, so a typo in a CI
    target made the gate pass on nothing.
    """
    from audit_laws_of_ux import main

    missing = tmp_path / "nope.html"
    assert main([str(missing)]) == 2
    assert "no such file or directory" in capsys.readouterr().err


def test_fix_mode_leaves_a_file_with_nothing_to_fix_untouched(tmp_path: Path) -> None:
    """A live --fix that changes nothing does not rewrite the file.

    The loop used to write the page before every audit pass, so a run with
    zero edits still rewrote it (and turned CRLF into LF on the way).
    """
    from audit_laws_of_ux import fix_file

    page = tmp_path / "clean.html"
    original = b"<p>Hello</p>\r\n<p>World</p>"
    page.write_bytes(original)
    before = page.stat().st_mtime_ns
    applied, _, _ = fix_file(page, {"fitts", "aesthetic-usability", "miller", "jakob"})
    assert applied == 0
    assert page.read_bytes() == original
    assert page.stat().st_mtime_ns == before


def test_fix_mode_keeps_crlf_line_endings(tmp_path: Path) -> None:
    """A CRLF file that --fix repairs is written back in CRLF."""
    from audit_laws_of_ux import fix_file

    page = tmp_path / "crlf.html"
    page.write_bytes(
        b"<!DOCTYPE html><html><body>\r\n"
        b'<button class="px-4 bg-blue-600">Go</button>\r\n'
        b"</body></html>\r\n"
    )
    applied, _, remaining = fix_file(page, {"fitts", "aesthetic-usability"})
    assert applied >= 1
    assert not remaining
    data = page.read_bytes()
    assert b"min-h-11" in data
    assert data.count(b"\r\n") == 3
    assert b"\n" not in data.replace(b"\r\n", b"")


def test_fix_mode_keeps_lf_line_endings(tmp_path: Path) -> None:
    """An LF file stays LF, with its trailing newline (or lack of one)."""
    from audit_laws_of_ux import fix_file

    page = tmp_path / "lf.html"
    page.write_bytes(b'<p>x</p>\n<button class="px-4 bg-blue-600">Go</button>')
    fix_file(page, {"fitts"})
    data = page.read_bytes()
    assert b"\r" not in data
    assert data.endswith(b"</button>")
    assert b"min-h-11" in data


def test_discover_picks_up_htm_inside_a_directory(tmp_path: Path) -> None:
    """A directory target yields .htm files as well as .html, as a file target does."""
    from audit_laws_of_ux import discover

    (tmp_path / "a.html").write_text("<p>a</p>", encoding="utf-8")
    sub = tmp_path / "old"
    sub.mkdir()
    (sub / "b.htm").write_text("<p>b</p>", encoding="utf-8")
    (sub / "c.HTM").write_text("<p>c</p>", encoding="utf-8")
    (sub / "notes.txt").write_text("x", encoding="utf-8")
    found = {p.name for p in discover([tmp_path])}
    assert found == {"a.html", "b.htm", "c.HTM"}


def test_the_click_command_answers_short_version() -> None:
    """``sprezzature-ux-laws -V`` prints the version, like the other two commands."""
    from importlib.metadata import version

    from click.testing import CliRunner

    from sprezzature_ux_laws.cli import main

    # click reads the installed metadata. The local CI tests a worktree whose
    # editable install may be the main checkout's, an older version, so the
    # reference is that metadata; test_release_consistency ties __version__
    # to pyproject.toml.
    installed = version("sprezzature-ux-laws")
    for flag in ("-V", "--version"):
        result = CliRunner().invoke(main, [flag])
        assert result.exit_code == 0, result.output
        assert installed in result.output


# ── --fix edits the element the finding is about ───────────────────────────

_TW_LINE = '<p class="px-4 bg-blue-600"></p>\n'
_FITTS = "min-h-11"


def _fix(tmp_path: Path, html: str) -> tuple[int, int, int, str]:
    """Run --fix on ``html``; return (applied, skipped, remaining, the file)."""
    page = tmp_path / "page.html"
    page.write_bytes(html.encode("utf-8"))
    applied, skipped, remaining = fix_file(page, set(LAW_REGISTRY))
    return applied, skipped, len(remaining), page.read_bytes().decode("utf-8")


def test_fix_writes_on_the_flagged_element_not_the_first_class_of_the_line(
    tmp_path: Path,
) -> None:
    """A card around a button: the classes go on the button, not on the card.

    The fixers took the first ``class`` on the line. The card came back with
    a hit-area class and a focus ring, and the button was still reported.
    """
    html = '<div class="px-4 bg-blue-600"><button class="p-2">Go</button></div>\n'
    applied, _, remaining, written = _fix(tmp_path, html)
    assert written.startswith('<div class="px-4 bg-blue-600"><button class="p-2 min-h-11 ')
    assert (applied, remaining) == (2, 0)


def test_fix_repairs_every_control_on_one_line(tmp_path: Path) -> None:
    """The second button of a line used to stay unrepaired, as ``unfixable``."""
    html = _TW_LINE + '<button class="p-2">a</button><button class="p-3">b</button>\n'
    applied, skipped, remaining, written = _fix(tmp_path, html)
    assert (applied, skipped, remaining) == (4, 0, 0)
    assert written.count(_FITTS) == 2
    assert written.count("focus-visible:ring-2") == 2


def test_fix_gives_a_classless_element_nothing_of_its_neighbour(tmp_path: Path) -> None:
    """An element with no ``class`` is unfixable: the next tag's is not its own."""
    html = _TW_LINE + '<button>a</button><span class="z">b</span>\n'
    assert _fix(tmp_path, html) == (0, 2, 2, html)


def test_fix_copes_with_a_jakob_rewrite_on_the_same_line(tmp_path: Path) -> None:
    """Jakob moves the tags after it, so their columns are read again next pass."""
    html = _TW_LINE + '<div onclick="a()" class="x">A</div><button class="p-2">B</button>\n'
    applied, skipped, remaining, written = _fix(tmp_path, html)
    assert written.count("<button") == 2
    assert "<div" not in written
    assert written.count(_FITTS) == 2
    assert (skipped, remaining) == (0, 0)
    assert applied == 5


@pytest.mark.parametrize("dry_run", [False, True])
def test_fix_writes_no_tailwind_on_a_page_without_it(tmp_path: Path, dry_run: bool) -> None:
    """The one ``info`` of a non-Tailwind page is not something to repair.

    It went to the fixer, which put Tailwind classes on line 1; the re-audit
    then took the page for a Tailwind page and the rest of it followed.
    """
    html = '<html class="site">\n<button class="go">a</button>\n</html>\n'
    page = tmp_path / "page.html"
    page.write_text(html, encoding="utf-8")
    applied, _, remaining = fix_file(page, set(LAW_REGISTRY), dry_run=dry_run)
    assert applied == 0
    assert page.read_text(encoding="utf-8") == html
    assert [f.severity for f in remaining] == ["info", "info"]


@pytest.mark.parametrize("char", [" ", "\x0c"])
def test_fix_keeps_a_character_that_is_not_a_line_break_for_html(tmp_path: Path, char: str) -> None:
    """``splitlines`` cuts at these, and the rewrite turned them into newlines."""
    html = f'<p class="px-4 bg-blue-600">a{char}b</p>\n<button class="p-2">c</button>\n'
    assert char in _fix(tmp_path, html)[3]


# ── A check that was quieter or louder than it says ────────────────────────


@pytest.mark.parametrize(
    "html",
    [
        '<span class="px-4 text-gray-500">14:30</span>',
        "<span>2026-11-08 14:30</span>",
        "<p>Call +33 1 23 at 14:30</p>",
    ],
)
def test_tesler_is_not_silenced_by_what_only_resembles_an_offset(html: str) -> None:
    """``px-4`` is a sign and a digit, and it hid the time on most Tailwind pages."""
    assert [f for f in audit_html(html) if f.law == "tesler"]


@pytest.mark.parametrize(
    "html",
    ["<span>14:30+02:00</span>", "<span>14:30 +02:00</span>", "<span>14:30 -0500</span>"],
)
def test_tesler_still_accepts_a_real_offset(html: str) -> None:
    """A tightened offset must not lose the forms it is there for."""
    assert not [f for f in audit_html(html) if f.law == "tesler"]


def test_selective_attention_reads_whole_words() -> None:
    """The ``ok`` of ``Look`` is not a status word."""
    colour = '<span class="text-red-600">{}</span>'
    assert audit_html(colour.format("Look"), {"selective-attention"})
    assert not audit_html(colour.format("3 warnings"), {"selective-attention"})


def test_a_void_element_does_not_adopt_its_siblings() -> None:
    """A ``<wbr>`` before a real link hid that link from the Jakob check."""
    assert not audit_html('<div onclick="f()">a<wbr><a href="/x">b</a></div>', {"jakob"})


def test_miller_skips_a_comment_over_several_lines() -> None:
    """A comment is not visible text, and the line numbers after it stay true."""
    findings = audit_html("<!--\n  id 123456789\n-->\n<p>987654321</p>\n", {"miller"})
    assert [(f.line, f.message.split("'")[1]) for f in findings] == [(4, "987654321")]
