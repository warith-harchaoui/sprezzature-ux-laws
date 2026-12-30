"""
``--fix`` leaves alone a file that is not UTF-8.

Found on 2026-12-30: the fixer decoded the page with ``errors="replace"`` and
wrote the result back, so every Latin-1 byte of a page it repaired became
U+FFFD on disk, for good. The audit still reads such a page with
replacement characters; the repair now refuses to write what it could not
read, says so on stderr, keeps the file byte for byte.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sprezzature_ux_laws import fix_file

# "Café crème" in Latin-1, around a button the Fitts fixer would repair.
LATIN1_PAGE = (
    b"<html><body><p>Caf\xe9 cr\xe8me</p>"
    b'<button class="px-4 bg-blue-600">Go</button></body></html>\n'
)


def test_fix_keeps_a_latin1_page_byte_for_byte(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = tmp_path / "latin.html"
    page.write_bytes(LATIN1_PAGE)
    applied, _, _ = fix_file(page, {"fitts", "aesthetic-usability"})
    assert page.read_bytes() == LATIN1_PAGE
    assert applied == 0
    assert "not valid UTF-8" in capsys.readouterr().err


def test_a_page_that_fails_to_decode_is_still_reported(tmp_path: Path) -> None:
    page = tmp_path / "latin.html"
    page.write_bytes(LATIN1_PAGE)
    _, _, remaining = fix_file(page, {"fitts"})
    assert remaining, "the page skipped by the fixer still owes its findings"
