"""
Miller's fixer splits codes a reader has to copy, never a name or a number.

A sweep of 509 real pages on 2026-12-10 found ``--fix`` writing non-breaking
spaces into 261 distinct strings that were not codes: ``word2vec`` became
``word 2vec``, a model id in a ``<pre>`` block (``claude-3-5-sonnet-20241022``)
lost its date, the file name ``ILSVRC2012_test_00004472.JPEG`` and the DOI
``10.1177/135910457000100301`` were cut in the middle, and ``0.00004472``
turned into a different-looking number. The rule cut any eight letters and
digits out of whatever surrounded them; it now reads whole words of visible
text, outside code, and only the shape of a code. A code with letters is
grouped from the left, as an IBAN or a VAT number is printed: grouped from the
right, the VAT number ``FR34899313456`` became ``F R348 9931 3456``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sprezzature_ux_laws import audit_html, fix_file

NBSP = " "

NOT_CODES = [
    "<p>We trained word2vec on it.</p>",
    "<p>Call b64encode then nand2tetris and text2sql.</p>",
    "<p>The Audio8Engine and the 12xlarge instance.</p>",
    "<p>See cranmer2023pysr for details.</p>",
    "<pre><code>model = claude-3-5-sonnet-20241022\nid = 123456789</code></pre>",
    "<p>Use <code>AB12CD34EF</code> as the key.</p>",
    "<p>claude-3-5-sonnet-20241022 answered.</p>",
    "<p>File ILSVRC2012_test_00004472.JPEG</p>",
    "<p>doi:10.1177/135910457000100301</p>",
    "<p>A p-value of 0.00004472 is small.</p>",
    "<p>Released on 20241022.</p>",
    "<p>Total 1,234,567,890 rows.</p>",
    "<p>café12345678 is not ASCII.</p>",
    "<textarea>987654321</textarea>",
    "<p>R&amp;D12345678 is glued to an entity.</p>",
    '<dt class="sig"><span class="pre">325532387),</span></dt>',
    '<p translate="no">Serial 123456789</p>',
    '<p><span class="notranslate">123456789</span> <span>x</span></p>',
]


@pytest.mark.parametrize("html", NOT_CODES)
def test_miller_flags_no_identifier_and_the_fix_writes_nothing(html: str, tmp_path: Path) -> None:
    assert not audit_html(html, {"miller"}), html
    page = tmp_path / "p.html"
    page.write_text(html, encoding="utf-8")
    applied, _, _ = fix_file(page, {"miller"})
    assert applied == 0
    assert page.read_text(encoding="utf-8") == html


@pytest.mark.parametrize(
    ("html", "chunked"),
    [
        ("<p>Order 123456789 shipped.</p>", f"1{NBSP}2345{NBSP}6789"),
        ("<p>Ref: AB12CD34EF.</p>", f"AB12{NBSP}CD34{NBSP}EF."),
        ("<p>(Card 4970101234567890)</p>", f"4970{NBSP}1012{NBSP}3456{NBSP}7890)"),
        ("<p>Call +33612345678</p>", f"+336{NBSP}1234{NBSP}5678"),
        ("<p>VAT number: FR34899313456</p>", f"FR34{NBSP}8993{NBSP}1345{NBSP}6"),
        ("<p><span>a</span> 123456789 <b>b</b></p>", f"1{NBSP}2345{NBSP}6789"),
    ],
)
def test_miller_still_chunks_a_code(html: str, chunked: str, tmp_path: Path) -> None:
    assert audit_html(html, {"miller"})
    page = tmp_path / "p.html"
    page.write_text(html, encoding="utf-8")
    applied, _, remaining = fix_file(page, {"miller"})
    assert applied == 1
    assert chunked in page.read_text(encoding="utf-8")
    assert not remaining


def test_miller_fix_chunks_the_occurrence_it_reported(tmp_path: Path) -> None:
    """Two runs on one line, the same run in a URL: each finding edits its own."""
    html = '<p><a href="/o/123456789">123456789</a> and 987654321</p>\n'
    page = tmp_path / "p.html"
    page.write_text(html, encoding="utf-8")
    applied, _, _ = fix_file(page, {"miller"})
    text = page.read_text(encoding="utf-8")
    assert applied == 2
    assert 'href="/o/123456789"' in text
    assert f">1{NBSP}2345{NBSP}6789</a> and 9{NBSP}8765{NBSP}4321</p>" in text
