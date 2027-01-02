#!/usr/bin/env python3
"""
audit_laws_of_ux
================

Static auditor for the canonical *Laws of UX* (Jon YABLONSKI,
https://lawsofux.com/) against vanilla-JS + Tailwind HTML emitted by
the ``sprezzature-ui`` skill.

The script does **not** render the page: it parses the HTML text with
the standard library and flags only what is mechanically detectable
from that text, the same way ``sprezzature-accessibility``'s static
lint flags accessibility issues without spinning up a browser.
Anything that only shows up once the page actually renders (real
measured response time, real layout sizes, focus trapping under a
mouse) is out of scope by design.

The checks are deliberately conservative. Findings come in three
severities:

* ``error``: a confident violation; the build should fail.
* ``warning``: heuristic; the maintainer should look but may rule it
  out as a false positive.
* ``info``: emitted once per document by the Fitts and
  Aesthetic-Usability checks when the page uses no Tailwind utilities,
  since both read Tailwind's scale.

Implemented checks
------------------

==================================  =========  =================================================================
Law                                  Severity   Trigger
==================================  =========  =================================================================
Hick's Law                           error      ``<nav>`` with more than seven top-level ``<a>`` or ``<button>``
Choice Overload                      warning    Pricing-grid pattern with more than four columns
Miller's Law                         warning    A visible word of ≥ 8 letters and digits shaped like a
                                                code: all digits, or capitals and digits (order numbers,
                                                card and phone numbers). Words with a lower-case letter
                                                (``word2vec``), parts of a longer token (a URL, a file
                                                name, a decimal), compact dates and text in ``<code>``,
                                                ``<pre>``, ``<kbd>``, ``<samp>`` or ``<textarea>`` are
                                                left alone
Jakob's Law                          error      Clickable ``<div>`` / ``<span>`` (``role="button"`` or
                                                ``onclick=`` / ``cursor-pointer``) with no real control child
Fitts's Law                          warning    Interactive element with no ``h-``, ``min-h-`` or ``size-`` class
                                                of at least ``11`` (44 px) on the Tailwind scale
Aesthetic-Usability                  warning    Interactive element missing ``focus-visible:ring-*`` /
                                                ``focus:ring-*``
Selective Attention                  warning    Status ``<span>`` whose only signal is ``text-red-*`` /
                                                ``text-green-*`` (no icon, no text label like "error"/"ok")
Tesler's Law                         warning    Visible ``HH:MM`` clock time with no neighbouring timezone
                                                token (``UTC``, ``GMT``, ``+0X``, ``Z``, named TZ); not
                                                in scripts, attributes, code or comments
==================================  =========  =================================================================

Usage
-----
::

    # Audit a single file, human-readable output, exit non-zero on any error
    python scripts/audit_laws_of_ux.py path/to/page.html

    # Audit a directory recursively, JSON output for CI
    python scripts/audit_laws_of_ux.py --json src/

    # Promote warnings to errors (strict mode)
    python scripts/audit_laws_of_ux.py --strict src/

    # Restrict to a subset of laws
    python scripts/audit_laws_of_ux.py --only hick,miller,jakob src/

    # AUTO-FIX MODE: apply mechanical fixes in place
    python scripts/audit_laws_of_ux.py --fix path/to/page.html
    #   Fitts                → adds ``min-h-11`` to the element's class list
    #   Aesthetic-Usability  → adds ``focus-visible:ring-2 …`` tokens
    #   Miller               → chunks long digit runs with non-breaking spaces
    #   Jakob                → rewrites <div role="button"> / <span> to <button>
    # Idempotent: re-running on a fixed file applies zero edits.
    # Hick / Choice-Overload / Tesler / Selective-Attention have no
    # fixer because they need a design decision, not a text edit.

    # PREVIEW MODE: show what --fix would change without writing
    python scripts/audit_laws_of_ux.py --fix --dry-run path/to/page.html

Notes
-----
* Python 3.10+. The checks use the stdlib only: no ``beautifulsoup``,
  no ``lxml``. The command line parses with click, imported inside
  :func:`main` so the library imports without it.
* Installed as ``sprezzature-ux-laws-audit``; ``sprezzature-ux-laws``
  takes the same flags and calls the same handler.
* Pairs with ``references/laws-of-ux.md`` (the rules and the
  pre-ship checklist).
* For runtime checks (real layout, focus trap, dynamic
  ``aria-live`` regions) reach for ``axe-core`` / ``Pa11y`` /
  ``Lighthouse``; this script is intentionally a static pre-commit
  filter, not a replacement for those.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import bisect
import json
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

# ``_click`` (the parser helpers synced from the hub) is imported inside
# :func:`main`, not here: ``import sprezzature_ux_laws`` loads this module for
# the library surface, and the library must import on a machine without click.
sys.path.insert(0, str(Path(__file__).resolve().parent))

# ── Domain types ───────────────────────────────────────────────────────────


#: Set of HTML tags considered interactive for Fitts / focus / Jakob checks.
INTERACTIVE_TAGS: frozenset[str] = frozenset(
    {"button", "a", "input", "select", "textarea", "summary"}
)

#: Set of Tailwind size tokens (last component of ``h-`` / ``min-h-`` /
#: ``size-`` classes) that satisfy the Fitts 44 px minimum. ``11`` is
#: 44 px on the default Tailwind scale; ``12``+ is larger; ``full`` /
#: ``screen`` / ``auto`` are accepted as "explicit choice by the author".
FITTS_OK_SIZES: frozenset[str] = frozenset(
    {str(n) for n in range(11, 97)} | {"full", "screen", "auto"}
)

#: Regex that finds a Tailwind size class. Matches ``h-11``, ``min-h-12``,
#: ``size-11`` and their responsive / state-prefixed cousins
#: (``sm:h-11``, ``hover:min-h-12``, …).
RE_TW_SIZE: re.Pattern[str] = re.compile(r"(?:[a-z-]+:)*(?:min-)?(?:h|size)-(\w+)")

#: Tailwind's responsive display utilities, read by ``_visibility`` to tell
#: apart the controls a phone shows from the ones a desktop shows. A header
#: that carries both sets never paints them together, so Hick's Law has to
#: count them apart. ``2xl`` starts with a digit, hence the explicit list
#: rather than ``\w+``.
RE_BP_HIDDEN: re.Pattern[str] = re.compile(r"(?:sm|md|lg|xl|2xl):hidden")
RE_BP_SHOW: re.Pattern[str] = re.compile(
    r"(?:sm|md|lg|xl|2xl):"
    r"(?:block|flow-root|contents|inline|inline-block|inline-flex|flex|"
    r"grid|inline-grid|table|inline-table|list-item)"
)

#: Regex finding a ``focus-visible:ring-*`` / ``focus:ring-*`` class.
RE_TW_FOCUS_RING: re.Pattern[str] = re.compile(r"(?:[a-z-]+:)*focus(?:-visible)?:ring(?:-\w+)?")

#: Regex finding a Tailwind status colour utility (``text-red-700``,
#: ``text-green-500``, …).
RE_TW_STATUS_COLOUR: re.Pattern[str] = re.compile(
    r"(?:[a-z-]+:)*text-(red|green|amber|yellow|orange)-\d{3}"
)

#: A whole word of ≥ 8 ASCII letters and digits. The Miller check matches it
#: against a word of visible text with its surrounding punctuation removed,
#: never against a slice of a longer token: ``word2vec`` in prose, the date
#: in ``claude-3-5-sonnet-20241022`` and the digits of ``0.00004472`` all
#: matched the old pattern, and the fixer split them.
RE_LONG_RUN: re.Pattern[str] = re.compile(r"[A-Za-z0-9]{8,}")

#: What a code looks like once it is a whole word: digits only, or capitals
#: and digits. A lower-case letter beside a digit is an identifier or a word
#: (``word2vec``, ``b64encode``, ``Audio8Engine``, ``cranmer2023pysr``), which
#: nobody reads back group by group.
RE_CODE_SHAPE: re.Pattern[str] = re.compile(r"[A-Z0-9]*[0-9][A-Z0-9]*")

#: A compact date, ``YYYYMMDD``: eight digits, but a date, not a code.
RE_COMPACT_DATE: re.Pattern[str] = re.compile(
    r"(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])"
)

#: Punctuation that may stand around a word without being part of it.
_WORD_LEADING: str = "([{\"'«“‘¿¡+"
_WORD_TRAILING: str = ")]}\"'»”’.,;:!?…"

#: Elements whose text is not prose: code, sample output, keys, a value the
#: reader types. A run inside them is copied, never read in chunks, and the
#: fixer must not touch it. ``script`` and ``style`` are not text at all.
TEXT_SKIP_TAGS: frozenset[str] = frozenset(
    {"script", "style", "code", "pre", "kbd", "samp", "var", "textarea", "template"}
)

#: Classes and an attribute that say the same about any element: docutils
#: and Sphinx mark literal text ``<span class="pre">``, and ``translate="no"``
#: or ``notranslate`` asks every tool to leave the text as written.
TEXT_SKIP_CLASSES: frozenset[str] = frozenset({"pre", "notranslate"})

#: Elements with no end tag and no content.
_VOID_TAGS: frozenset[str] = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)

#: Letters then digits and nothing after: the shape of a named standard or
#: dataset (``GMTED2010``, ``LANDSAT8``, ``ISO14001``) rather than of an
#: order number. Miller's chunking is skipped on these; see ``check_miller``.
RE_ACRONYM_NUMBER: re.Pattern[str] = re.compile(r"[A-Za-z]{3,}\d+")

#: Regex catching ``HH:MM`` or ``HH:MM:SS`` time strings. The Tesler check
#: then looks for a timezone token within 40 characters on either side.
#: Glued to a word, a path or another number on either side, ``H:MM`` is part
#: of something else: the ``1:22`` of docket ``1:22-cv-01461``, a ratio inside
#: ``1:2:3``, a ternary ``narrow?20:22`` (scripts are no longer read at all).
RE_TIME_STAMP: re.Pattern[str] = re.compile(
    r"(?<![\w.:/?])(?<![A-Za-z]-)(\d{1,2}):(\d{2})(?::(\d{2}))?(?![\w:/]|-[A-Za-z]|\.\d)"
)

#: Regex of timezone tokens that suppress a Tesler warning when found near
#: a ``HH:MM`` match. The bare ``\bZ\b`` alternative misses the common
#: compact ISO-8601 form ``12:34Z`` (Zulu time glued straight onto the
#: minutes, e.g. ``\d{2}:\d{2}(?::\d{2})?Z``): ``\b`` never fires between
#: two word characters, and a digit and ``Z`` are both word characters, so
#: no boundary exists between them. The lookbehind alternative
#: ``(?<=\d)Z\b`` covers exactly that case without weakening the original
#: ``\bZ\b`` match (space-separated ``12:34 Z``) or over-matching ordinary
#: words ending in ``Z`` (``AZ``, ``XZ99``), since it still requires a
#: digit immediately before the ``Z``.
#:
#: A zone written in words counts: "2:45 p.m. Chicago time", "14:14
#: universal time", "heure de Paris".
#:
#: A numeric offset has to look like one: glued to the minutes
#: (``14:30+02:00``) or standing on its own (``14:30 +02:00``), and at most
#: 14 hours. It used to be any sign followed by a digit, which ``px-4``,
#: ``text-gray-500``, the ``-08`` of a date and the ``+33`` of a phone number
#: all are, so on a Tailwind page almost no time was ever reported.
RE_TZ_TOKEN: re.Pattern[str] = re.compile(
    r"\b(?:UTC|GMT|CET|CEST|EST|EDT|PST|PDT|JST|Z)\b|(?<=\d)Z\b|"
    r"(?:(?<=:\d\d)|(?<![\w-]))[+-](?:0?\d|1[0-4])(?::?[0-5]\d)?\b|"
    r"[A-Z][a-z]+/[A-Z][a-z_]+|"
    # A zone named in words: "Chicago time", "universal time", "heure de Paris".
    r"\b(?:[A-Z][a-z]+|universal|local) time\b|\bheure (?:de |d')[A-Z]"
)

#: Words that only turn up around a *duration*, not a time of day. A media
#: player writes ``0:00`` and ``3:31`` next to one of these, and asking it for
#: a timezone is asking a question about the wrong quantity.
#:
#: The rule's own docstring used to concede the false positive and offer
#: ``--ignore tesler`` — which silences the law everywhere, including on the
#: clock times it is for. The suite also *generates* the markup it was firing
#: on: the read-along player `sprezzature-publish` writes into a page carries
#: ``ra-time`` and ``data-ra-elapsed``, so the audit flagged its own output
#: three times on every narrated article.
RE_DURATION_CONTEXT: re.Pattern[str] = re.compile(
    r"\b(?:duration|elapsed|remaining|currentTime|runtime|length)\b"
    r"|data-ra-|ra-time|type=\"range\"|<progress\b|<audio\b|<video\b",
    re.I,
)

#: Labels that count as a "second channel" for the Selective-Attention
#: check (a status colour plus one of these words is fine).
STATUS_WORDS: frozenset[str] = frozenset(
    {
        "error",
        "errors",
        "failed",
        "failure",
        "fail",
        "failing",
        "ok",
        "okay",
        "success",
        "successful",
        "succeeded",
        "saved",
        "warning",
        "warnings",
        "warn",
        "caution",
        "info",
        "notice",
        "pending",
        "loading",
        "running",
    }
)


# ── Finding container ──────────────────────────────────────────────────────


@dataclass
class Finding:
    """
    One violation row.

    Attributes
    ----------
    law : str
        Short slug of the law (e.g. ``"hick"``).
    severity : str
        ``"error"``, ``"warning"`` or ``"info"`` (the once-per-document
        note of the two Tailwind-scale checks on a page without Tailwind).
    path : str
        File the finding was produced from, relative to CWD if possible.
    line : int
        1-based line number of the offending source.
    message : str
        Human-readable summary suitable for stdout / CI logs.
    snippet : str
        ≤ 120-char excerpt of the offending source. Whitespace
        collapsed for readability.
    column : int
        0-based offset of the element's ``<`` on its line, set by the checks
        whose fixer edits that one tag; ``-1`` otherwise. Not reported: it
        tells the fixer which element a finding is about, on a line that
        holds several.
    """

    law: str
    severity: str
    path: str
    line: int
    message: str
    snippet: str = ""
    column: int = -1


# ── HTML walker ────────────────────────────────────────────────────────────


@dataclass
class Element:
    """
    Lightweight HTML element record collected by :class:`Walker`.

    Only the bits the auditor actually consults are kept. Nesting is
    tracked via a parent index so we can ask "is this <a> inside a
    <nav>?".

    Attributes
    ----------
    tag : str
        Lowercased tag name.
    attrs : dict of str → str
        Attribute map. Multi-valued attributes are joined with spaces.
    line : int
        1-based source line.
    parent : int
        Index into the parent walker's ``elements`` list, or ``-1`` for
        the document root.
    text_chunks : list of str
        Visible text directly inside this element (does not include
        text in descendants).
    column : int
        0-based offset of the element's ``<`` on its line.
    """

    tag: str
    attrs: dict[str, str]
    line: int
    parent: int
    text_chunks: list[str] = field(default_factory=list)
    column: int = 0


class Walker(HTMLParser):
    """
    Minimal DOM-shape collector built on :class:`html.parser.HTMLParser`.

    Drives the law checks below. We keep a flat ``elements`` list plus a
    stack of indices so we can pop on end tags and reach for ancestors
    cheaply.
    """

    def __init__(self) -> None:
        """Initialise the audit parser's element and text accumulators."""
        super().__init__(convert_charrefs=True)
        self.elements: list[Element] = []
        self._stack: list[int] = []
        self._tree_cache: tuple[int, list[list[int]], list[int]] | None = None

    # ── HTMLParser hooks ──────────────────────────────────────────────────

    def _in_raw_text(self) -> bool:
        """
        Whether the parser stands inside a ``<textarea>`` or a ``<title>``.

        Their content is text, never markup. Recent Python releases parse it
        that way; older ones (3.11.6 and 3.12.7, measured on 2026-12-10)
        report a ``<button>`` typed into a textarea as a tag, and the Fitts
        fixer then wrote classes into what the user typed.
        """
        return bool(self._stack) and self.elements[self._stack[-1]].tag in {"textarea", "title"}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Record an opening tag and its attributes for later rule checks."""
        if self._in_raw_text():
            return
        parent: int = self._stack[-1] if self._stack else -1
        line, column = self.getpos()
        elem: Element = Element(
            tag=tag,
            attrs={k: (v or "") for k, v in attrs},
            line=line,
            parent=parent,
            column=column,
        )
        self.elements.append(elem)
        # Void tags do not push onto the stack: they have no children. The
        # whole list, because one left out adopts every sibling after it: a
        # <wbr> before a real <a> hid that link from the Jakob check.
        if tag not in {
            "img",
            "br",
            "hr",
            "input",
            "meta",
            "link",
            "source",
            "area",
            "base",
            "col",
            "embed",
            "param",
            "track",
            "wbr",
        }:
            self._stack.append(len(self.elements) - 1)

    def handle_endtag(self, tag: str) -> None:
        """Record a closing tag for structural (nesting / heading) checks.

        HTML in the wild is messy: a stray end tag with no matching
        opener anywhere on the stack is common (leftover markup from a
        refactor, a template artifact). Search for the match without
        mutating the stack first; only pop once a match is confirmed, up
        to and including it. A stray tag that matches nothing is
        ignored, exactly as a browser would, rather than unwinding every
        element still open. Popping unconditionally on a miss (the
        previous behaviour here) silently emptied the whole ancestor
        chain, which corrupted every later ancestor-based check (Hick's
        nav counting, the Jakob label-wrapped-control exemption) for the
        rest of the file.
        """
        for depth, idx in enumerate(reversed(self._stack)):
            if self.elements[idx].tag == tag:
                del self._stack[len(self._stack) - depth - 1 :]
                return
        # No matching opener anywhere on the stack: ignore the stray tag.

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # Self-closing form (``<input … />``): same as start but no push.
        """Record a self-closing tag (e.g. ``<img/>``, ``<input/>``)."""
        if self._in_raw_text():
            return
        parent: int = self._stack[-1] if self._stack else -1
        line, column = self.getpos()
        self.elements.append(
            Element(
                tag=tag,
                attrs={k: (v or "") for k, v in attrs},
                line=line,
                parent=parent,
                column=column,
            )
        )

    def handle_data(self, data: str) -> None:
        """Accumulate visible text for rules that inspect element content."""
        if not self._stack:
            return
        # Attach the raw text run to the element currently open.
        self.elements[self._stack[-1]].text_chunks.append(data)

    # ── Tree indexes ──────────────────────────────────────────────────────

    def tree(self) -> tuple[list[list[int]], list[int]]:
        """
        Children lists and subtree ends, built once per parsed document.

        The checks used to find an element's children by scanning every
        element of the page, once per element they looked at: 6 000 clickable
        ``<div>`` took seconds, and the HTTP surface audits markup anyone can
        send. Elements are recorded in document order, so an element's
        descendants are the contiguous slice ``idx + 1 .. last[idx]``.

        Returns
        -------
        (list of list of int, list of int)
            ``children[idx]``, the direct children in order, and
            ``last[idx]``, the index of the last descendant (``idx`` itself
            when there is none).
        """
        n: int = len(self.elements)
        cached = self._tree_cache
        if cached is not None and cached[0] == n:
            return cached[1], cached[2]
        children: list[list[int]] = [[] for _ in range(n)]
        last: list[int] = list(range(n))
        for i, elem in enumerate(self.elements):
            if elem.parent != -1:
                children[elem.parent].append(i)
        for i in range(n - 1, -1, -1):
            p: int = self.elements[i].parent
            if p != -1 and last[i] > last[p]:
                last[p] = last[i]
        self._tree_cache = (n, children, last)
        return children, last


# ── Helpers used by multiple checks ────────────────────────────────────────


def _classes(elem: Element) -> list[str]:
    """
    Return the element's space-split ``class`` list, or an empty list.

    Parameters
    ----------
    elem : Element
        Element to inspect.

    Returns
    -------
    list of str
        Class tokens in source order.
    """
    return elem.attrs.get("class", "").split()


def _ancestors(walker: Walker, idx: int) -> Iterable[Element]:
    """
    Yield ancestors of ``walker.elements[idx]`` from nearest to root.

    Parameters
    ----------
    walker : Walker
        Walker the indices belong to.
    idx : int
        Index of the starting element.

    Yields
    ------
    Element
        Each ancestor up the tree (root excluded, the document has no
        parent element).
    """
    cur: int = walker.elements[idx].parent
    while cur != -1:
        yield walker.elements[cur]
        cur = walker.elements[cur].parent


def _short(snippet: str, max_chars: int = 120) -> str:
    """Collapse whitespace and truncate a snippet for log lines.

    Only the head of a long snippet is read: on a minified page a line is the
    whole document, and collapsing it once per finding was quadratic.
    """
    flat: str = " ".join(snippet[: max_chars * 8].split())
    return flat if len(flat) <= max_chars else flat[: max_chars - 1] + "…"


def _split_lines(text: str) -> list[str]:
    """
    Cut text into lines at ``\\n`` only, the way the HTML parser counts them.

    ``str.splitlines`` also cuts at a form feed or a U+2028, so the two line
    numberings disagreed after one, and ``--fix``, which joins the lines back
    with ``\\n``, replaced that character with a line break.

    Parameters
    ----------
    text : str
        Text with ``\\n`` line endings.

    Returns
    -------
    list of str
        One entry per line, without a final empty entry for a trailing newline.
    """
    lines: list[str] = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def _line_starts(text: str) -> list[int]:
    """Offset of the first character of each ``\\n``-separated line."""
    return [0] + [m.end() for m in re.finditer("\n", text)]


class _TextMap(HTMLParser):
    """
    Where the visible text of a document lies, offset for offset.

    Records the spans the parser reports as text, outside the elements of
    :data:`TEXT_SKIP_TAGS`, and the spans of character references. With
    ``convert_charrefs`` off, a text span is the source verbatim, so its
    offsets are offsets in the file.
    """

    def __init__(self, starts: list[int]) -> None:
        """Start with the line offsets of the source about to be fed."""
        super().__init__(convert_charrefs=False)
        self._starts: list[int] = starts
        #: Open elements, each with whether it hides its text from the checks.
        self._open: list[tuple[str, bool]] = []
        self._skip_depth: int = 0
        #: ``(start, end, kind)``: ``"text"``, ``"attr"`` (the value of an
        #: attribute in :data:`RE_READER_ATTR`), ``"space"`` (a no-break space
        #: written as a reference) or ``"ref"`` (any other reference).
        self.spans: list[tuple[int, int, str]] = []

    def _here(self) -> int:
        line, col = self.getpos()
        return self._starts[line - 1] + col

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Open an element, noting whether its text is prose."""
        self._attributes()
        if tag in _VOID_TAGS:
            return
        values: dict[str, str] = {k: (v or "") for k, v in attrs}
        skip: bool = (
            tag in TEXT_SKIP_TAGS
            or values.get("translate", "").lower() == "no"
            or bool(TEXT_SKIP_CLASSES.intersection(values.get("class", "").split()))
        )
        self._open.append((tag, skip))
        self._skip_depth += skip

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """A self-closing tag: only what it says."""
        self._attributes()

    def _attributes(self) -> None:
        """Record the values of the attributes a reader is shown."""
        if self._skip_depth:
            return
        source: str | None = self.get_starttag_text()
        if not source:
            return
        at: int = self._here()
        for m in RE_READER_ATTR.finditer(source):
            group: int = 2 if m.group(2) is not None else 3
            self.spans.append((at + m.start(group), at + m.end(group), "attr"))

    def handle_endtag(self, tag: str) -> None:
        """Close it and whatever it left open; an end tag matching nothing is ignored."""
        for depth in range(len(self._open) - 1, -1, -1):
            if self._open[depth][0] == tag:
                self._skip_depth -= sum(skip for _, skip in self._open[depth:])
                del self._open[depth:]
                return

    def handle_data(self, data: str) -> None:
        """Record a text span."""
        if not self._skip_depth:
            at: int = self._here()
            self.spans.append((at, at + len(data), "text"))

    def _reference(self, text: str) -> None:
        if not self._skip_depth:
            at: int = self._here()
            kind: str = "space" if text.lower() in {"&nbsp;", "&#160;", "&#xa0;"} else "ref"
            self.spans.append((at, at + len(text), kind))

    def handle_entityref(self, name: str) -> None:
        """A named reference: ``&amp;``, ``&nbsp;``…"""
        self._reference(f"&{name};")

    def handle_charref(self, name: str) -> None:
        """A numeric reference: ``&#160;``, ``&#xa0;``…"""
        self._reference(f"&#{name};")


#: Attributes whose value a person is shown or read aloud: a tooltip, an
#: alternative text, a placeholder, an accessible name or value.
RE_READER_ATTR: re.Pattern[str] = re.compile(
    r"""(?<![\w-])(title|alt|placeholder|aria-label|aria-valuetext)\s*=\s*(?:"([^"]*)"|'([^']*)')""",
    re.I,
)


def visible_text(raw: str, *, attributes: bool = False) -> str:
    """
    The document with everything a reader does not see blanked out.

    The result has the length of ``raw`` and keeps every ``\\n``, so an offset
    in it is an offset in the file and a line is a line. Tags, attribute
    values, comments, scripts, styles and the text of ``<code>``, ``<pre>``,
    ``<kbd>``, ``<samp>``, ``<var>``, ``<textarea>`` and ``<template>`` become
    spaces; a character reference becomes ``\\x00`` (it glues a word to its
    neighbours without being a letter), except a no-break space, which stays
    a space.

    Miller's and Tesler's rules read lines of raw source until 2026-12-10, with
    a pile of regular expressions to strip what was not text. Each pile leaked:
    a JavaScript ternary was a clock time, a model id inside ``<pre>`` was a
    code to chunk, and one of the expressions backtracked for 39 seconds over
    200 000 ``<``. The parser already knows what is text.

    Parameters
    ----------
    raw : str
        HTML source with ``\\n`` line endings.
    attributes : bool, default False
        Keep the values of ``title``, ``alt``, ``placeholder``,
        ``aria-label`` and ``aria-valuetext`` too: a person reads them, in a
        tooltip or from a screen reader. Tesler's rule asks for them; Miller's
        fixer edits text only, so its check does not.

    Returns
    -------
    str
        Same length as ``raw``; visible text in place, the rest blanked.
    """
    starts: list[int] = _line_starts(raw)
    mapper: _TextMap = _TextMap(starts)
    mapper.feed(raw)
    mapper.close()
    pieces: list[str] = []
    cursor: int = 0

    def blank(segment: str) -> str:
        return re.sub(r"[^\n]", " ", segment)

    for start, end, kind in mapper.spans:
        if start < cursor:
            continue
        pieces.append(blank(raw[cursor:start]))
        segment: str = raw[start:end]
        if kind == "text" or (kind == "attr" and attributes):
            pieces.append(segment)
        elif kind == "attr":
            pieces.append(blank(segment))
        elif kind == "space":
            pieces.append(" " * len(segment))
        else:
            pieces.append(re.sub(r"[^\n]", "\x00", segment))
        cursor = end
    pieces.append(blank(raw[cursor:]))
    return "".join(pieces)


# ── The law checks ─────────────────────────────────────────────────────────


def _own_visibility(elem: Element) -> tuple[bool, bool, bool]:
    """
    What one element's own display rule says: ``(never, wide, narrow)``.

    * bare ``hidden`` with a ``<bp>:<display>`` sibling class
      (``hidden sm:inline``) means **wide only**: off screen on a phone,
      on screen from that breakpoint up.
    * ``<bp>:hidden`` without a bare ``hidden`` (``sm:hidden``) means
      **narrow only**: the mobile-menu button is the usual case.
    * bare ``hidden`` with nothing to unhide it, or the HTML ``hidden``
      attribute, means **never**: a sub-menu a script reveals on demand is
      not on screen when the reader first faces the bar.

    This only models the two states Hick's Law cares about here, phone and
    desktop. A control that appears at ``md`` and disappears again at ``lg``
    is counted as wide-only, which is the safe direction: it over-counts
    rather than under-counts.
    """
    if "hidden" in elem.attrs:
        return True, False, False
    cls: list[str] = _classes(elem)
    if "hidden" in cls:
        if not any(RE_BP_SHOW.fullmatch(c) for c in cls):
            return True, False, False
        return False, True, False
    if any(RE_BP_HIDDEN.fullmatch(c) for c in cls):
        return False, False, True
    return False, False, False


def check_hick(walker: Walker, path: str) -> list[Finding]:
    """
    Hick's Law: no single ``<nav>`` should expose > 7 top-level choices.

    "Top-level" means a direct ``<a>`` or ``<button>`` whose nearest
    ``<nav>`` ancestor is *this* nav (so the two navs in a page are
    counted independently), and which is **not** wrapped by a closer
    grouping container that already collapses several controls into
    one logical choice: ``<details>``, ``<dialog>``, ``<menu>``,
    or an element with ``role`` in
    {``radiogroup``, ``tablist``, ``menubar``, ``listbox``,
    ``combobox``}.

    Choices are counted **per breakpoint, not as a union**. A responsive
    header holds two sets of controls that never paint together: a row of
    links marked ``hidden sm:inline`` and a hamburger marked ``sm:hidden``.
    Adding them up charges the reader for choices no screen ever shows at
    once, which is the opposite of what Hick's Law measures. The finding
    reports the worse of the phone count and the desktop count, and says
    which one it is. See ``_own_visibility`` for how each element is read;
    an ancestor that hides its subtree wins over a descendant that would
    show, and a chain carrying both a wide-only and a narrow-only rule never
    paints.

    One pass over the document, in document order: each element inherits
    its nearest ``<nav>``, its grouping container and its visibility from its
    parent. Walking every ancestor of every link, once per nav, took seconds
    on a deep page.

    Parameters
    ----------
    walker : Walker
        Parsed document.
    path : str
        Source path, for the finding row.

    Returns
    -------
    list of Finding
        Zero or one finding per ``<nav>``.
    """
    grouping_roles: frozenset[str] = frozenset(
        {"radiogroup", "tablist", "menubar", "listbox", "combobox"}
    )
    grouping_tags: frozenset[str] = frozenset({"details", "dialog", "menu"})
    els: list[Element] = walker.elements
    n: int = len(els)
    # For descendants of i: the nearest nav at or above i, the grouping
    # container between it and that nav, and the visibility flags gathered
    # from i up to (not including) that nav.
    nav_at: list[int] = [-1] * n
    group_at: list[int] = [-1] * n
    vis_at: list[tuple[bool, bool, bool]] = [(False, False, False)] * n
    buckets: dict[int, dict[str, int]] = {}
    counted: set[int] = set()
    for i, elem in enumerate(els):
        p: int = elem.parent
        nav: int = nav_at[p] if p != -1 else -1
        group: int = group_at[p] if p != -1 else -1
        inherited: tuple[bool, bool, bool] = vis_at[p] if p != -1 else (False, False, False)
        own = _own_visibility(elem)
        vis = (inherited[0] or own[0], inherited[1] or own[1], inherited[2] or own[2])
        if elem.tag in {"a", "button"} and nav != -1:
            unit: int = group if group != -1 else i
            if unit not in counted:
                counted.add(unit)
                never, wide, narrow = vis_at[group] if group != -1 else vis
                if not never and not (wide and narrow):
                    where: str = "wide" if wide else "narrow" if narrow else "always"
                    bucket = buckets.setdefault(nav, {"always": 0, "wide": 0, "narrow": 0})
                    bucket[where] += 1
        if elem.tag == "nav":
            nav_at[i], group_at[i], vis_at[i] = i, -1, (False, False, False)
        else:
            role: str = elem.attrs.get("role", "").lower()
            is_group: bool = nav != -1 and (elem.tag in grouping_tags or role in grouping_roles)
            nav_at[i] = nav
            group_at[i] = i if is_group else group
            vis_at[i] = vis
    out: list[Finding] = []
    for nav_idx in sorted(buckets):
        b = buckets[nav_idx]
        on_phone: int = b["always"] + b["narrow"]
        on_desktop: int = b["always"] + b["wide"]
        top_level: int = max(on_phone, on_desktop)
        if top_level > 7:
            viewport: str = "on a phone" if on_phone >= on_desktop else "on desktop"
            out.append(
                Finding(
                    law="hick",
                    severity="error",
                    path=path,
                    line=els[nav_idx].line,
                    message=(
                        f"<nav> exposes {top_level} top-level choices "
                        f"{viewport} (> 7). Group, hide behind 'More', "
                        f"or split."
                    ),
                )
            )
    return out


def check_choice_overload(walker: Walker, path: str) -> list[Finding]:
    """
    Choice Overload: a pricing-grid heuristic triggering on more than four
    column-like children.

    Triggers on a ``<section>`` or ``<div>`` whose class list contains
    one of ``pricing`` / ``plans`` **and** ``grid`` / ``flex``, and
    which has more than four direct ``<article>`` / ``<div>``
    column children.
    """
    children, _ = walker.tree()
    out: list[Finding] = []
    for idx, elem in enumerate(walker.elements):
        if elem.tag not in {"section", "div"}:
            continue
        flat: str = " ".join(_classes(elem)).lower()
        if not (("pricing" in flat or "plans" in flat) and ("grid" in flat or "flex" in flat)):
            continue
        columns: int = sum(1 for j in children[idx] if walker.elements[j].tag in {"article", "div"})
        if columns > 4:
            out.append(
                Finding(
                    law="choice-overload",
                    severity="warning",
                    path=path,
                    line=elem.line,
                    message=(
                        f"Pricing/plans grid with {columns} columns. "
                        f"Trim to 3 + 'Contact us' and recommend one."
                    ),
                )
            )
    return out


def check_miller(path: str, lines: list[str]) -> list[Finding]:
    """
    Miller's Law: flag a visible code of ≥ 8 characters left unchunked.

    Reads words of visible text (see :func:`visible_text`): no tag, no
    attribute, no comment, no script, style or code block. A word, once the
    punctuation around it is removed, is flagged when it is eight or more
    ASCII letters and digits shaped like a code: digits only, or capitals and
    digits. Skipped: a word with a lower-case letter (``word2vec``), part of a
    longer token (``claude-3-5-sonnet-20241022``, ``0.00004472``, a URL),
    letters-then-digits names (``GMTED2010``) and compact dates
    (``20241022``).

    Each finding carries the column of the run, so the fixer edits that
    occurrence and no other.
    """
    raw: str = "\n".join(lines) + "\n"
    text: str = visible_text(raw)
    starts: list[int] = _line_starts(raw)
    out: list[Finding] = []
    for tok in re.finditer(r"\S+", text):
        word: str = tok.group(0)
        if len(word) < 8:
            continue
        stripped: str = word.lstrip(_WORD_LEADING)
        lead: int = len(word) - len(stripped)
        run: str = stripped.rstrip(_WORD_TRAILING)
        if not RE_LONG_RUN.fullmatch(run) or not RE_CODE_SHAPE.fullmatch(run):
            continue
        # An acronym with a number welded on is a *name*, not a code to be
        # read one group at a time: GMTED2010, LANDSAT8, ISO14001. The fixer
        # once shipped ``G MTED 2010`` to sprezzature.ai on two pages.
        if RE_ACRONYM_NUMBER.fullmatch(run) or RE_COMPACT_DATE.fullmatch(run):
            continue
        at: int = tok.start() + lead
        n: int = bisect.bisect_right(starts, at) - 1
        out.append(
            Finding(
                law="miller",
                severity="warning",
                path=path,
                line=n + 1,
                message=(
                    f"Long unbroken run '{run}' ({len(run)} chars). Chunk into groups of 3–4."
                ),
                snippet=_short(lines[n][max(0, at - starts[n] - 60) : at - starts[n] + 60]),
                column=at - starts[n],
            )
        )
    return out


def check_jakob(walker: Walker, path: str) -> list[Finding]:
    """
    Jakob's Law: refuse clickable ``<div>`` / ``<span>``.

    Triggers when a ``<div>`` or ``<span>`` has ``onclick=``,
    ``role="button"``, or ``cursor-pointer`` in its class list and is
    **not** wrapping a real ``<button>`` / ``<a>`` / ``<input>`` /
    ``<select>`` / ``<summary>`` at any depth. A styled ``<div>`` / ``<span>``
    inside a ``<label>`` that holds an ``<input>`` / ``<select>`` /
    ``<textarea>`` is left alone: the form control carries the semantics.
    """
    children, last = walker.tree()
    out: list[Finding] = []
    for idx, elem in enumerate(walker.elements):
        if elem.tag not in {"div", "span"}:
            continue
        cls: list[str] = _classes(elem)
        has_onclick: bool = "onclick" in elem.attrs
        has_role_button: bool = elem.attrs.get("role", "").lower() == "button"
        has_cursor_ptr: bool = "cursor-pointer" in cls
        if not (has_onclick or has_role_button or has_cursor_ptr):
            continue
        # Allow wrappers that contain a real interactive control anywhere
        # inside: an ``onclick`` on a list of real buttons is event
        # delegation, not a fake button. Direct children only used to count,
        # so ``<div onclick><ul><li><button>`` was reported.
        if any(
            walker.elements[j].tag in {"button", "a", "input", "select", "summary"}
            for j in range(idx + 1, last[idx] + 1)
        ):
            continue
        # Allow the visual skin of a real control: a styled <span>/<div> inside
        # a <label> that holds an <input>/<select>/<textarea> (the accessible
        # segmented-control / custom-checkbox pattern: the form control carries
        # the semantics and keyboard behaviour; the span is only its paint).
        anc: int = elem.parent
        in_labelled_control = False
        while anc != -1:
            node = walker.elements[anc]
            if node.tag == "label":
                in_labelled_control = any(
                    walker.elements[c].tag in {"input", "select", "textarea"} for c in children[anc]
                )
                break
            anc = node.parent
        if in_labelled_control:
            continue
        out.append(
            Finding(
                law="jakob",
                severity="error",
                path=path,
                line=elem.line,
                message=(
                    f"<{elem.tag}> acts as a button. Use a real <button> "
                    f"or <a href>: native focus, Enter/Space, screen-reader role."
                ),
                column=elem.column,
            )
        )
    return out


#: Utilities that only exist in Tailwind, used to answer one question: is this
#: page styled with Tailwind at all? Deliberately short and unmistakable --
#: `flex` and `border` are plausible hand-written class names, `px-4` and
#: `focus-visible:ring-2` are not.
_TAILWIND_TELLS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^[pm][xytrbl]?-\d"),
    re.compile(r"^(?:text|bg|border)-(?:\w+)-\d{2,3}$"),
    re.compile(r"^(?:sm|md|lg|xl|2xl|dark|hover|focus|focus-visible|motion-safe|motion-reduce):"),
    re.compile(r"^(?:gap|space-[xy])-\d"),
    re.compile(r"^(?:min-h|max-w|h|w)-(?:\d+|full|screen)$"),
    re.compile(r"^rounded(?:-(?:sm|md|lg|xl|2xl|3xl|full))?$"),
)

#: How many distinct tells it takes to call a page Tailwind. Two, not one: a
#: single `rounded` in somebody's own stylesheet should not decide it.
_TAILWIND_FLOOR: int = 2


def uses_tailwind(walker: Walker) -> bool:
    """Whether this document is styled with Tailwind utilities.

    Two of the eight law checks are about Tailwind's scale, not about the law:
    Fitts asks for ``min-h-11`` and Aesthetic-Usability for
    ``focus-visible:ring-*``. Both are right on the stack this skill is for,
    and on anything else they fire once per interactive element forever. A
    Framer export of a blog produced **1368** findings, almost all of them the
    same sentence, which is a report nobody reads.

    Worse, ``--fix`` would have written 1368 Tailwind class names into a page
    with no Tailwind stylesheet behind them: classes that style nothing, which
    is the quietest kind of damage — no error, no missing file, just markup
    that got longer and did not change.

    So the two scale checks ask this first and, when the answer is no, say so
    once per document instead of once per element.
    """
    seen: set[str] = set()
    for elem in walker.elements:
        for token in _classes(elem):
            for tell in _TAILWIND_TELLS:
                if tell.match(token):
                    seen.add(tell.pattern)
                    break
        if len(seen) >= _TAILWIND_FLOOR:
            return True
    return False


def _not_a_tailwind_page(law: str, path: str, note: str) -> Finding:
    """The one-per-document answer the two scale checks give instead."""
    return Finding(
        law=law,
        severity="info",
        path=path,
        line=1,
        message=(
            f"no Tailwind utilities in this document, so {note} cannot be read "
            f"from its classes. Check it by hand, or run this on the Tailwind "
            f"output it is written for."
        ),
        snippet="",
    )


def check_fitts(walker: Walker, path: str) -> list[Finding]:
    """
    Fitts's Law: interactive controls need ≥ 44 px hit area.

    The skill's Tailwind size scale uses ``h-11`` / ``min-h-11`` for
    44 px. The check warns when an interactive element has no
    height-setting class at all (so the browser falls back to
    line-height + padding, which routinely lands < 44 px).
    """
    if not uses_tailwind(walker):
        return [_not_a_tailwind_page("fitts", path, "a 44-pixel hit area")]
    out: list[Finding] = []
    for elem in walker.elements:
        if elem.tag not in INTERACTIVE_TAGS:
            continue
        # ``<input type="hidden">`` is not interactive.
        if elem.tag == "input" and elem.attrs.get("type", "").lower() == "hidden":
            continue
        # Skip ``<a>`` inside ``<p>`` / ``<li>``: they're text links, not buttons.
        cls: list[str] = _classes(elem)
        if (
            elem.tag == "a"
            and not any(c in cls for c in ("inline-flex", "flex", "block", "btn", "button"))
            and not any(c.startswith(("bg-", "border-")) for c in cls)
        ):
            continue
        sizes: list[str] = [m.group(1) for c in cls for m in (RE_TW_SIZE.fullmatch(c),) if m]
        if any(s in FITTS_OK_SIZES for s in sizes):
            continue
        out.append(
            Finding(
                law="fitts",
                severity="warning",
                path=path,
                line=elem.line,
                message=(
                    f"<{elem.tag}> has no min-h-11 / h-11 (44 px). "
                    f"Confirm the hit area is at least 44×44."
                ),
                column=elem.column,
            )
        )
    return out


def check_aesthetic_usability(walker: Walker, path: str) -> list[Finding]:
    """
    Aesthetic-Usability: every interactive control needs a focus ring.

    The skill's house token is ``focus-visible:ring-2``. The check
    warns when an interactive element has neither
    ``focus-visible:ring-*`` nor ``focus:ring-*`` in its class list.
    Elements that explicitly opt out via ``focus:outline-none`` *and*
    have no ring still fail: the ring is the replacement.
    """
    if not uses_tailwind(walker):
        return [_not_a_tailwind_page("aesthetic-usability", path, "a focus ring")]
    out: list[Finding] = []
    for elem in walker.elements:
        if elem.tag not in INTERACTIVE_TAGS:
            continue
        if elem.tag == "input" and elem.attrs.get("type", "").lower() == "hidden":
            continue
        cls_join: str = " ".join(_classes(elem))
        if RE_TW_FOCUS_RING.search(cls_join):
            continue
        out.append(
            Finding(
                law="aesthetic-usability",
                severity="warning",
                path=path,
                line=elem.line,
                message=(
                    f"<{elem.tag}> has no focus-visible:ring-* class. Add the house focus token."
                ),
                column=elem.column,
            )
        )
    return out


def check_selective_attention(walker: Walker, path: str) -> list[Finding]:
    """
    Selective Attention: colour alone is not a status channel.

    Flags a ``<span>`` whose only class signal is a Tailwind status
    colour (``text-red-*``, ``text-green-*``, …) and whose text, own or
    nested, ``aria-label`` and ``title`` hold none of the canonical status
    words, with no ``<svg>`` or ``<img>`` inside.
    """
    _, last = walker.tree()
    out: list[Finding] = []
    for idx, elem in enumerate(walker.elements):
        if elem.tag != "span":
            continue
        cls: list[str] = _classes(elem)
        flat: str = " ".join(cls)
        if not RE_TW_STATUS_COLOUR.search(flat):
            continue
        # The span's own text, its descendants' text (a visually hidden
        # ``<span class="sr-only">Error</span>`` inside the dot), and the
        # ``aria-label`` / ``title`` the finding names as a second channel.
        # Only the span's direct text used to count.
        text: str = "".join(elem.text_chunks).strip().lower()
        said: str = " ".join(
            [text, elem.attrs.get("aria-label", ""), elem.attrs.get("title", "")]
            + ["".join(walker.elements[j].text_chunks) for j in range(idx + 1, last[idx] + 1)]
        ).lower()
        # Whole words: as substrings, the "ok" of "Look" and "Booked" passed
        # for a status word.
        if STATUS_WORDS.intersection(re.findall(r"[^\W\d_]+", said)):
            continue
        # Has an icon inside? Then there is a second channel.
        if any(walker.elements[j].tag in {"svg", "img"} for j in range(idx + 1, last[idx] + 1)):
            continue
        out.append(
            Finding(
                law="selective-attention",
                severity="warning",
                path=path,
                line=elem.line,
                message=(
                    "Status colour without a second channel "
                    "(icon, status word, aria-label or title)."
                ),
                snippet=_short(text),
            )
        )
    return out


def _duration_context(raw: str, start: int, end: int) -> str:
    """The text that decides whether a number is a duration, not a clock time.

    The window around the number, widened leftwards to the start of the tag
    just before it when that tag starts further away: a player writes
    ``<span class="ra-time" data-ra-elapsed …>0:00`` and the word that says
    "player" sits at the start of the tag. Bounded to 400 characters each way:
    a search to the start of the line, once per time, took 145 seconds on a
    line of 50 000 times.
    """
    lo: int = max(0, start - 400)
    opening: int = raw.rfind("<", lo, start)
    left: int = min(max(0, start - 40), opening) if opening != -1 else max(0, start - 40)
    return raw[left : min(len(raw), end + 40)]


def check_tesler(path: str, lines: list[str]) -> list[Finding]:
    """
    Tesler's Law: clock times a reader sees should carry a timezone.

    Reads what a person is shown (see :func:`visible_text`): the text, and
    the ``title``, ``alt``, ``placeholder``, ``aria-label`` and
    ``aria-valuetext`` values. A time in a script, a style, any other
    attribute, a comment or a code block is no clock time shown to anybody. It read raw lines until 2026-12-10, and reported a JavaScript
    ternary ``narrow?20:22`` and the ``1:22`` of a docket number in a URL.

    For every ``H:MM`` match that can be a time of day (hours up to 24,
    minutes and seconds up to 59: ``48:00`` is a position in a recording),
    look at a ~40-char window on each side of the source line for a timezone
    token (``UTC``, ``+02:00``, ``Europe/Paris``, …). A time in a duration
    context (``data-ra-elapsed``, a range slider, ``<audio>``…) is skipped:
    it has no timezone to state.
    """
    raw: str = "\n".join(lines) + "\n"
    text: str = visible_text(raw, attributes=True)
    starts: list[int] = _line_starts(raw)
    out: list[Finding] = []
    for m in RE_TIME_STAMP.finditer(text):
        if int(m.group(1)) > 24 or int(m.group(2)) > 59:
            continue
        if m.group(3) is not None and int(m.group(3)) > 59:
            continue
        n: int = bisect.bisect_right(starts, m.start()) - 1
        line: str = lines[n]
        a: int = m.start() - starts[n]
        b: int = m.end() - starts[n]
        # On the whole line, bounded, rather than on a slice: the offset
        # alternatives look at the character before the sign, and a slice
        # can start right on the "-4" of "px-4".
        if RE_TZ_TOKEN.search(line, max(0, a - 40), min(len(line), b + 40)):
            continue
        if RE_DURATION_CONTEXT.search(_duration_context(line, a, b)):
            continue
        out.append(
            Finding(
                law="tesler",
                severity="warning",
                path=path,
                line=n + 1,
                message=(
                    f"Time '{m.group(0)}' shown without a timezone "
                    f"in a 40-char window. State the TZ explicitly."
                ),
                snippet=_short(line[max(0, a - 60) : b + 60]),
            )
        )
    return out


# ── Driver ─────────────────────────────────────────────────────────────────


#: Map of CLI law names to (walker-check, text-check) entries. ``None``
#: means the check does not need that input shape.
LAW_REGISTRY: dict[str, tuple[Callable[..., Any] | None, Callable[..., Any] | None]] = {
    "hick": (check_hick, None),
    "choice-overload": (check_choice_overload, None),
    "miller": (None, check_miller),
    "jakob": (check_jakob, None),
    "fitts": (check_fitts, None),
    "aesthetic-usability": (check_aesthetic_usability, None),
    "selective-attention": (check_selective_attention, None),
    "tesler": (None, check_tesler),
}


# ── Auto-fix machinery ─────────────────────────────────────────────────────


#: Token strings the Fitts fixer inserts. ``min-h-11`` is 44 px on the
#: default Tailwind scale (the skill's house hit-area minimum).
FITTS_FIX_TOKEN: str = "min-h-11"

#: Token strings the Aesthetic-Usability fixer inserts. Mirrors the
#: focus-ring snippet used in ``sprezzature-ui/assets/components/button.html``.
AU_FIX_TOKENS: tuple[str, ...] = (
    "focus:outline-none",
    "focus-visible:ring-2",
    "focus-visible:ring-brand-blue",
)

#: Non-breaking-space character used by the Miller fixer to chunk a
#: long digit run without breaking copy-paste round-trip in most
#: browsers / form parsers (which treat NBSP as whitespace).
NBSP: str = " "


#: A ``class`` attribute with its quote captured; ``data-class`` is not one.
_RE_CLASS_ATTR: re.Pattern[str] = re.compile(r"""(?<![\w-])class=(["'])((?:(?!\1).)*)\1""")

#: An opening tag from its ``<``: quoted values may hold a ``>``, and the tag
#: may run past the end of the line (hence the optional ``>``).
_RE_OPENING_TAG: re.Pattern[str] = re.compile(r"""<[a-zA-Z](?:"[^"]*"|'[^']*'|[^'">])*>?""")


def _insert_class_tokens(line: str, tokens: list[str], column: int = -1) -> tuple[str, bool]:
    """
    Insert one or more class tokens into a ``class="…"`` on a line.

    With ``column``, into the ``class`` of the tag that opens there and
    nowhere else: on ``<div class="card"><button class="p-2">``, the first
    ``class`` on the line is the card's, and the finding is the button's.

    Idempotent: tokens already present are not duplicated. Returns the
    new line and ``True`` iff anything actually changed.

    Parameters
    ----------
    line : str
        Source line containing a ``class="…"`` attribute.
    tokens : list of str
        Tokens to ensure are present, in declaration order.
    column : int, optional
        Offset of the element's ``<``. ``-1``, the default, takes the first
        ``class`` on the line.

    Returns
    -------
    (str, bool)
        ``(new_line, mutated)``. When no ``class="…"`` is found, the
        line is returned unchanged and ``mutated`` is ``False``; the
        caller is expected to surface this as a fix-not-applied warning.
    """
    # Match either single- or double-quoted attribute values. Capture
    # the quote so the rewrite can reuse it (single-quoted ``class``
    # attributes are valid HTML and appear in sprezzature-ui examples).
    lo: int = 0
    hi: int = len(line)
    if column >= 0:
        tag = _RE_OPENING_TAG.match(line, column)
        if tag is None:
            return line, False
        lo, hi = tag.span()
    m = _RE_CLASS_ATTR.search(line, lo, hi)
    if not m:
        return line, False
    existing: list[str] = m.group(2).split()
    missing: list[str] = [t for t in tokens if t not in existing]
    if not missing:
        return line, False
    new_classes: str = " ".join(existing + missing)
    return (
        line[: m.start(2)] + new_classes + line[m.end(2) :],
        True,
    )


def _fix_fitts(lines: list[str], finding: Finding) -> bool:
    """Add ``min-h-11`` to the offending element's class list."""
    idx: int = finding.line - 1
    if not (0 <= idx < len(lines)):
        return False
    new_line, mutated = _insert_class_tokens(lines[idx], [FITTS_FIX_TOKEN], finding.column)
    if mutated:
        lines[idx] = new_line
    return mutated


def _fix_aesthetic_usability(lines: list[str], finding: Finding) -> bool:
    """Add ``focus-visible:ring-*`` tokens to the offending element's class list."""
    idx: int = finding.line - 1
    if not (0 <= idx < len(lines)):
        return False
    new_line, mutated = _insert_class_tokens(lines[idx], list(AU_FIX_TOKENS), finding.column)
    if mutated:
        lines[idx] = new_line
    return mutated


def _chunk_digits(run: str, size: int = 4) -> str:
    """
    Insert a non-breaking space every ``size`` characters.

    Digits only: groups from the right, the way a long number is read
    (``1 2345 6789``). With a letter: groups from the left, the way an IBAN
    or a VAT number is printed (``FR34 8993 1345 6``). Grouping a VAT number
    from the right gave ``F R348 9931 3456``, with its country code cut in
    two.
    """
    n: int = len(run)
    first: int = n % size if run.isdigit() else 0
    parts: list[str] = [run[:first]] if first else []
    for i in range(first, n, size):
        parts.append(run[i : i + size])
    return NBSP.join(parts)


def _fix_miller(lines: list[str], finding: Finding) -> bool:
    """
    Chunk the run the finding reports, where it reports it, and nowhere else.

    The check gives the run's column in visible text, so the fixer edits that
    occurrence: never the same run in an ``href`` before it, never a second
    occurrence on the line. It declines when the text at that column is no
    longer the run (another fixer moved it), and the next pass re-audits.
    Idempotent: once chunked, the run is no longer one word.
    """
    idx: int = finding.line - 1
    if not (0 <= idx < len(lines)) or finding.column < 0:
        return False
    # Extract the run from the finding message: ``Long unbroken run '<RUN>'``.
    m = re.search(r"'([A-Za-z0-9]+)'", finding.message)
    if not m:
        return False
    run: str = m.group(1)
    line: str = lines[idx]
    at: int = finding.column
    if line[at : at + len(run)] != run:
        return False
    lines[idx] = line[:at] + _chunk_digits(run) + line[at + len(run) :]
    return True


#: An opening ``<div>`` or ``<span>`` tag, with its attribute text.
_RE_DIV_SPAN_OPEN: re.Pattern[str] = re.compile(r"<(div|span)\b([^>]*)>", re.I)

#: What makes a ``<div>`` / ``<span>`` act as a button, read off the
#: attribute text the way :func:`check_jakob` reads the parsed attributes.
_RE_CLICKABLE_ATTR: re.Pattern[str] = re.compile(
    r"\bonclick\s*=|\brole\s*=\s*[\"']?button\b"
    r"|\bclass\s*=\s*([\"'])(?:(?!\1).)*\bcursor-pointer\b",
    re.I,
)

#: A real control inside the element: :func:`check_jakob` does not flag it,
#: so the fixer must not turn it into a button around a button. With it, the
#: content a ``<button>`` may not hold: flow content (a ``<p>``, a ``<div>``,
#: a list, a heading…) and other interactive content. A clickable card
#: holding a paragraph is left for the maintainer.
_RE_REAL_CONTROL: re.Pattern[str] = re.compile(
    r"<(?:button|a|input|select|summary|textarea|label|iframe|details|embed|object"
    r"|div|p|h[1-6]|ul|ol|li|dl|dt|dd|table|section|article|header|footer|nav"
    r"|aside|main|form|fieldset|blockquote|pre|figure|figcaption|hr|address|menu"
    r"|dialog|audio|video)\b",
    re.I,
)

#: A ``type`` attribute already written on the element.
_RE_TYPE_ATTR: re.Pattern[str] = re.compile(r"""(?<![\w-])type\s*=""", re.I)


def _fix_jakob(lines: list[str], finding: Finding) -> bool:
    """
    Rewrite a clickable ``<div>`` / ``<span>`` to a real ``<button>``.

    Conservative: only the single-line case. The element rewritten is the one
    the finding is about, found by its column (the first clickable one of the
    line when a caller gives no column). It is clickable the way the check
    means it (``onclick``, ``role="button"`` or ``cursor-pointer``),
    holds no real control and no content a ``<button>`` may not hold (a
    ``<p>``, a ``<div>``, a list…), and closes on the same line; its own
    closing tag is found by counting nesting. The ``<button>`` gets
    ``type="button"`` unless a ``type`` is written: without one it would
    submit the form around it. Anything else is left for the maintainer, and
    the re-audit keeps reporting it.

    It used to rename the *first* ``<div>`` or ``<span>`` on the line and the
    first matching close tag, whichever element they were. On
    ``<div class="card"><span onclick="go()">Open</span></div>`` that made
    the card a button, then on the next pass the span a second button inside
    it, and the run reported zero findings left on invalid HTML. Until
    2027-01-02 it took the first clickable one: on a line holding a labelled
    checkbox, its styled ``<span>``, which the check leaves alone, became a
    button that no longer ticked the box.
    """
    idx: int = finding.line - 1
    if not (0 <= idx < len(lines)):
        return False
    line: str = lines[idx]
    for m in _RE_DIV_SPAN_OPEN.finditer(line):
        if finding.column >= 0 and m.start() != finding.column:
            continue
        if not _RE_CLICKABLE_ATTR.search(m.group(2)):
            continue
        tag: str = m.group(1)
        # Find this element's own closing tag: same-name tags opened inside
        # it raise the depth, and only the close at depth zero is its own.
        depth: int = 0
        close: re.Match[str] | None = None
        for t in re.finditer(rf"<(/?){tag}\b[^>]*>", line[m.end() :], re.I):
            if not t.group(1):
                depth += 1
            elif depth:
                depth -= 1
            else:
                close = t
                break
        if close is None:
            continue
        inner: str = line[m.end() : m.end() + close.start()]
        if _RE_REAL_CONTROL.search(inner):
            continue
        # ``role="button"`` is what a <button> already is; keep every other
        # attribute (class, onclick, aria-*) as it was.
        attrs: str = re.sub(r"""\s+role\s*=\s*(["']?)button\1(?=[\s/>]|$)""", "", m.group(2))
        # A <button> with no type submits the form it sits in: the <div> it
        # replaces never did. ``type="button"`` keeps the click a click.
        if not _RE_TYPE_ATTR.search(attrs):
            attrs = ' type="button"' + attrs
        lines[idx] = (
            line[: m.start()]
            + f"<button{attrs}>"
            + inner
            + "</button>"
            + line[m.end() + close.end() :]
        )
        return True
    return False


#: Map of law → fixer. Laws absent from this map are reported but
#: cannot be auto-fixed (Tesler, Selective-Attention, Choice-Overload,
#: Hick): these need design decisions, not text edits.
LAW_FIXERS: dict[str, Callable[..., Any]] = {
    "fitts": _fix_fitts,
    "aesthetic-usability": _fix_aesthetic_usability,
    "miller": _fix_miller,
    "jakob": _fix_jakob,
}


#: Maximum number of fix→audit→fix passes per file. Pathological
#: shapes (a fixer that re-introduces another finding) would otherwise
#: loop forever; 5 covers every realistic case (Jakob rewriting <div>
#: → <button> introduces Fitts + AU, which then fix in the next pass,
#: and so on, at most three rounds in practice).
MAX_FIX_ITERATIONS: int = 5


def _fixer_for(finding: Finding) -> Callable[..., Any] | None:
    """
    The fixer for a finding, or ``None`` when there is nothing to write.

    An ``info`` finding is a page without Tailwind saying so once. It carries
    a law that has a fixer, and it used to reach it: the fixer wrote Tailwind
    classes on line 1, which made the page look like a Tailwind page to the
    re-audit, and the next pass then wrote them on every control.

    Parameters
    ----------
    finding : Finding
        The finding to repair.

    Returns
    -------
    callable or None
        The registered fixer, or ``None``.
    """
    return None if finding.severity == "info" else LAW_FIXERS.get(finding.law)


def _in_fix_order(findings: list[Finding]) -> list[Finding]:
    """
    Order one pass's findings so that a recorded column stays true.

    Findings located by a column are applied last, and from the right of each
    line to the left, since inserting into a tag moves every tag after it.

    Parameters
    ----------
    findings : list of Finding
        The findings of one audit pass.

    Returns
    -------
    list of Finding
        The same findings, in the order to apply them.
    """
    return sorted(
        findings, key=lambda f: (f.column >= 0, f.line if f.column >= 0 else 0, -f.column)
    )


#: How much of a file is searched for a NUL: git's own test for a binary file.
_BINARY_HEAD: int = 8000


def _refuse_binary(path: Path) -> None:
    """
    Raise ``ValueError`` when ``path`` holds no text this auditor reads.

    A picture, or a page saved as UTF-16, decodes as UTF-8 to characters no
    tag is made of: every check passed on a page nobody had read. Each holds a
    NUL byte near its start, which a UTF-8 page does not.
    """
    with path.open("rb") as handle:
        if b"\0" in handle.read(_BINARY_HEAD):
            raise ValueError(
                f"{path} is not a UTF-8 page: it holds NUL bytes, as a binary "
                "file or a UTF-16 page does. Save it as UTF-8."
            )


def fix_file(
    path: Path, laws: set[str] | None = None, *, dry_run: bool = False
) -> tuple[int, int, list[Finding]]:
    """
    Apply mechanical fixes to one HTML file and rewrite it in place.

    The file is written only when a fixer changed something, and keeps its
    line endings: a CRLF file stays CRLF.

    Idempotent: a second invocation against a fixed file applies zero
    edits. Laws not present in :data:`LAW_FIXERS` are passed through
    untouched (they need design decisions, not text edits).

    The function runs the audit→fix loop until either no fixer
    matches a remaining finding or :data:`MAX_FIX_ITERATIONS` is
    reached. Looping matters because some fixers (Jakob's
    ``<div>``→``<button>`` rewrite) *introduce* new fixable findings
    (the freshly-minted ``<button>`` will trigger Fitts + AU until
    they too are patched).

    Parameters
    ----------
    path : Path
        File to repair.
    laws : set of str, optional
        Subset of :data:`LAW_REGISTRY` keys to operate on, every law by
        default, as for :func:`audit_file`. Laws not present in
        :data:`LAW_FIXERS` are reported, never edited.
    dry_run : bool, default False
        If ``True``, never write to disk: just report what *would*
        be applied based on a single audit pass against the original
        content.

    Returns
    -------
    (int, int, list of Finding)
        ``(applied, skipped, remaining)``: total edits across all
        iterations; count of findings that a fixer could not resolve,
        counted once on the first pass, whether because no fixer is
        registered for the law at all (Hick, Choice overload) or because
        the registered fixer declined for that specific instance (e.g.
        aesthetic-usability/Fitts on an element with no ``class="..."``
        attribute for :func:`_insert_class_tokens` to extend); and the
        residual findings observed after the final write.
    """
    laws = set(LAW_REGISTRY) if laws is None else laws
    _refuse_binary(path)
    # Read the bytes, not the text: ``read_text`` translates ``\r\n`` to
    # ``\n`` on the way in, so the line endings were gone before any fixer
    # ran, and the rewrite below turned every CRLF file into an LF one.
    # Strict here, unlike the audit: decoding with ``errors="replace"`` and
    # writing back turned every byte that is not UTF-8 into U+FFFD on disk.
    # Such a file is audited, never rewritten.
    try:
        original: str = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        print(
            f"warning: {path} is not valid UTF-8 ({exc.reason} at byte {exc.start}); "
            "not fixed, audited only",
            file=sys.stderr,
        )
        return 0, 0, audit_file(path, laws)
    # The checks see what ``audit_file`` sees: universal newlines.
    raw: str = original.replace("\r\n", "\n")
    bare_lines: list[str] = _split_lines(raw)
    label: str = str(path)
    applied: int = 0
    skipped: int = 0
    # Dry-run: report what the FIRST pass would apply, without
    # mutating disk and without running a second iteration.
    if dry_run:
        findings: list[Finding] = audit_file(path, laws)
        for f in findings:
            fixer = _fixer_for(f)
            if fixer is None:
                skipped += 1
                continue
            # Apply against an in-memory copy to count, then discard. A
            # registered fixer can still decline (e.g. no class="..."
            # attribute for _insert_class_tokens to extend): that counts
            # as skipped too, not silently as neither applied nor skipped.
            shadow: list[str] = bare_lines[:]
            if fixer(shadow, f):
                applied += 1
            else:
                skipped += 1
        return applied, skipped, findings

    final: str
    remaining: list[Finding]
    final, applied, skipped, remaining = fix_html(raw, laws, label)
    # Write only when a fixer changed something, in the file's own line endings.
    if final != raw:
        path.write_bytes(_restore_line_endings(final, original).encode("utf-8"))
    return applied, skipped, remaining


def _restore_line_endings(fixed: str, original: str) -> str:
    """
    Give each line of ``fixed`` the ending its line had in ``original``.

    One ending for the whole file, CRLF as soon as one CRLF appeared, turned
    every LF line of a mixed file into CRLF. The fixers rewrite lines in
    place, so line ``i`` of the result is line ``i`` of the source; when the
    counts differ, the ending most of the source uses stands for all.

    Parameters
    ----------
    fixed : str
        Repaired text with ``\\n`` line endings.
    original : str
        The file's text as read, with its own endings.

    Returns
    -------
    str
        ``fixed`` with the endings of ``original``.

    Examples
    --------
    >>> _restore_line_endings("a\\nB\\nc\\n", "a\\nb\\r\\nc\\n")
    'a\\nB\\r\\nc\\n'
    """
    endings: list[str] = [
        "\r\n" if line.endswith("\r") else "\n" for line in original.split("\n")[:-1]
    ]
    pieces: list[str] = fixed.split("\n")
    if len(pieces) - 1 != len(endings):
        crlf: int = endings.count("\r\n")
        return fixed.replace("\n", "\r\n" if crlf > len(endings) - crlf else "\n")
    return "".join(p + e for p, e in zip(pieces, endings)) + pieces[-1]


def fix_html(
    raw: str,
    laws: set[str] | None = None,
    label: str = "<string>",
) -> tuple[str, int, int, list[Finding]]:
    """
    Apply the mechanical fixes to a string of HTML and return the result.

    The engine :func:`fix_file` runs on a file's text, split out so the HTTP
    and MCP surfaces can repair markup that never touches disk: until
    2026-12-10 the audit half of the loop reached every surface and the repair
    half reached the command line and the library only.

    Parameters
    ----------
    raw : str
        HTML source with ``\\n`` line endings. A fragment is fine.
    laws : set of str, optional
        Subset of :data:`LAW_REGISTRY` keys. ``None`` runs them all; laws
        without a fixer are reported, never edited.
    label : str, optional
        What to record as each finding's ``path``.

    Returns
    -------
    (str, int, int, list of Finding)
        ``(html, applied, skipped, remaining)``: the repaired markup, the
        edits made over every pass, the findings of the first pass no fixer
        could resolve, and the findings left in the result.

    Examples
    --------
    >>> html, applied, _, _ = fix_html('<form><div onclick="go()">Go</div></form>', {"jakob"})
    >>> html
    '<form><button type="button" onclick="go()">Go</button></form>'
    """
    laws = set(LAW_REGISTRY) if laws is None else laws
    bare_lines: list[str] = _split_lines(raw)

    def current_text() -> str:
        """The working copy as text, with the input's own trailing newline."""
        text: str = "\n".join(bare_lines)
        return text + "\n" if raw.endswith("\n") else text

    applied: int = 0
    skipped: int = 0

    # Live fix loop. Re-audit after each round so fixers that create
    # new findings (Jakob) reach a fixed point. The re-audit reads the
    # working copy in memory: writing the file before every pass rewrote it
    # even when no fixer had changed a byte.
    skipped_seen: bool = False
    for _ in range(MAX_FIX_ITERATIONS):
        findings: list[Finding] = audit_html(current_text(), laws, label)
        round_applied: int = 0
        round_skipped: int = 0
        # Lines a fixer that does not go by column has just rewritten.
        shifted: set[int] = set()
        for f in _in_fix_order(findings):
            fixer = _fixer_for(f)
            if fixer is None:
                round_skipped += 1
                continue
            # The tags on this line have moved since the audit: the next pass
            # audits it again and has their true columns.
            if f.column >= 0 and f.line in shifted:
                continue
            # A registered fixer can still decline for this specific
            # instance (e.g. aesthetic-usability/Fitts on an element with
            # no class="..." attribute to extend): count that as skipped
            # too, so the printed summary does not undercount what still
            # needs a human, as it silently did before.
            if fixer(bare_lines, f):
                round_applied += 1
                if f.column < 0:
                    shifted.add(f.line)
            else:
                round_skipped += 1
        applied += round_applied
        # Only count "unfixable" findings once, the first time round:
        # subsequent iterations re-see the same Hick/Tesler/etc.
        if not skipped_seen:
            skipped = round_skipped
            skipped_seen = True
        if round_applied == 0:
            break
    # Re-audit the result for the truthful remaining list.
    final: str = current_text()
    return final, applied, skipped, audit_html(final, laws, label)


def audit_html(
    raw: str,
    laws: set[str] | None = None,
    label: str = "<string>",
) -> list[Finding]:
    """
    Run every requested law check against a string of HTML.

    The real implementation; :func:`audit_file` reads a file and calls this.
    Split out so the HTTP and MCP surfaces can audit markup that never
    touches disk — a caller posting a component fragment should not have to
    invent a temporary file, and a second copy of the registry loop would be
    free to drift from this one.

    Parameters
    ----------
    raw : str
        HTML source. A fragment is fine.
    laws : set of str, optional
        Subset of :data:`LAW_REGISTRY` keys to run. ``None`` runs them all.
    label : str, optional
        What to record as the finding's ``path``. Only ever a label here,
        since there is no file.

    Returns
    -------
    list of Finding
        All findings, in registry order.

    Examples
    --------
    >>> findings = audit_html("<button>Go</button>")
    >>> all(f.law in LAW_REGISTRY for f in findings)
    True
    """
    laws = set(LAW_REGISTRY) if laws is None else laws
    walker: Walker = Walker()
    walker.feed(raw)
    walker.close()
    lines: list[str] = _split_lines(raw)
    findings: list[Finding] = []
    for law, (walker_fn, text_fn) in LAW_REGISTRY.items():
        if law not in laws:
            continue
        if walker_fn is not None:
            findings.extend(walker_fn(walker, label))
        if text_fn is not None:
            findings.extend(text_fn(label, lines))
    return findings


def audit_file(path: Path, laws: set[str] | None = None) -> list[Finding]:
    """
    Run every requested law check against one HTML file.

    Thin wrapper over :func:`audit_html`: reads the file, audits the text.

    ``laws`` defaults to every law, which is what the command line does when
    ``--only`` is absent. It had no default while :func:`audit_html`, the
    function this one wraps, did -- so the file entry point, the one a caller
    reaches for first, was strictly harder to call than the string entry point
    behind it, and demanded a subset from a caller who wants all of them.

    Parameters
    ----------
    path : Path
        File to audit.
    laws : set of str, optional
        Subset of :data:`LAW_REGISTRY` keys to run. Default: every law.

    Returns
    -------
    list of Finding
        All findings, in registry order.

    Raises
    ------
    ValueError
        When the file is not text, or is a UTF-16 page.
    """
    _refuse_binary(path)
    return audit_html(path.read_text(encoding="utf-8", errors="replace"), laws, str(path))


#: Suffixes a target is audited under, as a file or inside a directory.
HTML_SUFFIXES: frozenset[str] = frozenset({".html", ".htm"})


def discover(targets: list[Path]) -> list[Path]:
    """
    Expand CLI targets into a list of ``.html`` / ``.htm`` files.

    A directory is searched recursively for both suffixes, in any case,
    the same set a file target is accepted with.

    Parameters
    ----------
    targets : list of Path
        Files and directories from the command line.

    Returns
    -------
    list of Path
        HTML files, deduplicated, in stable order.
    """
    seen: set[Path] = set()
    out: list[Path] = []
    for t in targets:
        if t.is_dir():
            for p in sorted(
                q for q in t.rglob("*") if q.is_file() and q.suffix.lower() in HTML_SUFFIXES
            ):
                if p not in seen:
                    seen.add(p)
                    out.append(p)
        elif t.is_file() and t.suffix.lower() in HTML_SUFFIXES:
            if t not in seen:
                seen.add(t)
                out.append(t)
        else:
            print(f"warning: skipping non-HTML target {t}", file=sys.stderr)
    return out


def format_text(findings: list[Finding]) -> str:
    """Render findings as a grep-friendly text report."""
    if not findings:
        return "audit_laws_of_ux: 0 findings.\n"
    rows: list[str] = []
    for f in findings:
        rows.append(f"{f.path}:{f.line}: [{f.severity}] {f.law}: {f.message}")
        if f.snippet:
            rows.append(f"    {f.snippet}")
    rows.append("")
    rows.append(f"audit_laws_of_ux: {len(findings)} finding(s).")
    return "\n".join(rows) + "\n"


def findings_as_dicts(findings: list[Finding]) -> list[dict[str, str | int]]:
    """The findings as plain objects, the ``data`` of the ``--json`` envelope."""
    return [
        {
            "law": f.law,
            "severity": f.severity,
            "path": f.path,
            "line": f.line,
            "message": f.message,
            "snippet": f.snippet,
        }
        for f in findings
    ]


def format_json(findings: list[Finding]) -> str:
    """Render findings as a bare JSON array: one object per finding.

    The command line prints them inside the envelope instead (``--json``).
    """
    return json.dumps(findings_as_dicts(findings), indent=2, ensure_ascii=False) + "\n"


def _report(findings: list[Finding], json_: bool) -> None:
    """Print the findings: one envelope under ``--json``, the text report otherwise."""
    if json_:
        from os_helper.envelope import emit

        emit(findings_as_dicts(findings))
    else:
        sys.stdout.write(format_text(findings))


def main(argv: list[str] | None = None) -> int:
    """
    CLI entry point.

    Parameters
    ----------
    argv : list of str or None, optional
        Arguments to parse. ``None`` reads ``sys.argv[1:]``.

    Returns
    -------
    int
        ``0`` when no findings of severity ``error`` (or any severity in
        ``--strict``). ``1`` otherwise. ``2`` on a usage error, raised as
        ``SystemExit(2)`` by the parser as argparse used to. ``2`` also when
        the audit cannot run (an unknown law, a missing target, no HTML file
        among the targets): one ``Error:`` line on stderr, plus a failed
        envelope under ``--json``.
    """
    import click
    from _click import run_command, sprezzature_command

    @sprezzature_command(
        "sprezzature-ux-laws-audit",
        help=(
            "Static auditor for the canonical Laws of UX "
            "(Jon YABLONSKI, lawsofux.com) against sprezzature-ui output.\n\n"
            "TARGETS are the HTML files or directories to audit."
        ),
    )
    @click.argument(
        "targets",
        nargs=-1,
        required=True,
        type=click.Path(path_type=Path),
    )
    @click.option(
        "--json",
        "json_",
        is_flag=True,
        default=False,
        help="Emit JSON instead of a text report.",
    )
    @click.option(
        "--strict",
        is_flag=True,
        default=False,
        help="Promote warnings to errors (any finding fails the run).",
    )
    @click.option(
        "--only",
        type=str,
        default="",
        help=(
            "Comma-separated subset of laws to run. Defaults to all. "
            f"Available: {','.join(sorted(LAW_REGISTRY))}."
        ),
    )
    @click.option(
        "--ignore",
        type=str,
        default="",
        help="Comma-separated laws to skip.",
    )
    @click.option(
        "--fix",
        is_flag=True,
        default=False,
        help=(
            "Apply mechanical fixes in place for the laws that have "
            "a fixer (Fitts adds min-h-11; Aesthetic-Usability adds "
            "focus-visible:ring-2; Miller chunks long digit runs with "
            "NBSP; Jakob rewrites a clickable <div>/<span> to a real "
            "<button>). Idempotent: running again on a fixed file "
            "performs zero edits. Combine with --dry-run to preview."
        ),
    )
    @click.option(
        "--dry-run",
        "dry_run",
        is_flag=True,
        default=False,
        help=(
            "With --fix, print what would change without touching the "
            "files. Implies --fix when used alone."
        ),
    )
    def command(
        targets: tuple[Path, ...],
        json_: bool,
        strict: bool,
        only: str,
        ignore: str,
        fix: bool,
        dry_run: bool,
    ) -> int:
        """Hand the parsed flags to :func:`_run`."""
        return _run(
            targets=list(targets),
            json_=json_,
            strict=strict,
            only=only,
            ignore=ignore,
            fix=fix,
            dry_run=dry_run,
        )

    from sprezzature_ux_laws._contract import guard, wants_json

    as_json = wants_json(argv)

    def call() -> int:
        try:
            return run_command(command, argv)
        except SystemExit as stop:
            # run_command has shown a usage error on stderr and exits 2 on it;
            # under --json the caller is owed the failed envelope too.
            usage = stop.__context__
            if as_json and isinstance(usage, click.UsageError):
                from os_helper.envelope import fail

                fail(type(usage).__name__, usage.format_message())
            raise

    return guard(call, as_json=as_json, failure_exit=2)


def _run(
    *,
    targets: list[Path],
    json_: bool,
    strict: bool,
    only: str,
    ignore: str,
    fix: bool,
    dry_run: bool,
) -> int:
    """Audit (or fix) ``targets``; return the exit code :func:`main` documents."""
    requested: set[str] = (
        {s.strip() for s in only.split(",") if s.strip()} if only else set(LAW_REGISTRY)
    )
    ignored: set[str] = {s.strip() for s in ignore.split(",") if s.strip()}
    laws: set[str] = requested - ignored
    # Checked on both lists. A misspelt slug in --ignore used to be accepted
    # and skip nothing, so the law it meant to silence still ran and the run
    # looked as if the flag had worked.
    unknown: set[str] = (requested | ignored) - set(LAW_REGISTRY)
    if unknown:
        raise ValueError(f"unknown law(s): {','.join(sorted(unknown))}")

    # A path that does not exist is a usage error, as it is on the click
    # command (click.Path(exists=True)): skipping it with a warning and
    # exiting 0 let a typo in a CI target turn the gate green.
    missing: list[Path] = [t for t in targets if not t.exists()]
    if missing:
        raise FileNotFoundError(
            "no such file or directory: " + ", ".join(str(m) for m in missing)
        )

    # An audit that read no page cannot pass: exiting 0 here let a CI gate
    # pointed at the wrong folder, or at a .txt file, stay green.
    files: list[Path] = discover(targets)
    if not files:
        raise FileNotFoundError("no HTML file found in: " + ", ".join(str(t) for t in targets))

    # ── Fix mode ───────────────────────────────────────────────────────
    # ``--dry-run`` alone implies ``--fix`` (preview only). Plain
    # invocation (neither flag) falls through to the auditor below.
    if fix or dry_run:
        total_remaining: list[Finding] = []
        for p in files:
            applied, skipped, remaining = fix_file(p, laws, dry_run=dry_run)
            total_remaining.extend(remaining)
            verb: str = "would apply" if dry_run else "applied"
            print(
                f"{p}: {verb} {applied} fix(es); {skipped} unfixable "
                f"finding(s); {len(remaining)} remaining.",
                file=sys.stderr,
            )
        # After the fix pass, emit the remaining findings on stdout in
        # the requested format so a CI pipeline can still gate on them.
        _report(total_remaining, json_)
        # Dry-run is a preview, not a verdict: always exit 0 so the
        # user can pipe it without failing their pre-commit hook.
        # Live --fix follows the same exit-code policy as audit mode.
        if dry_run:
            return 0
        if total_remaining:
            return 1 if (strict or any(f.severity == "error" for f in total_remaining)) else 0
        return 0

    # ── Audit-only mode ────────────────────────────────────────────────
    findings: list[Finding] = []
    for p in files:
        findings.extend(audit_file(p, laws))

    _report(findings, json_)

    if not findings:
        return 0
    if strict:
        return 1
    return 1 if any(f.severity == "error" for f in findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
