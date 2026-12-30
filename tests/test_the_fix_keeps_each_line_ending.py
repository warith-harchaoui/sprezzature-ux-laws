"""
``--fix`` writes each line back with the ending it had.

Found on 2026-12-30: the ending was chosen once for the whole file, CRLF
when a single CRLF appeared anywhere, so repairing one button in a file that
mixes LF and CRLF turned every LF line into CRLF, a diff on lines the fixer
never touched.
"""

from __future__ import annotations

from pathlib import Path

from sprezzature_ux_laws import fix_file


def test_a_mixed_file_keeps_its_mix(tmp_path: Path) -> None:
    page = tmp_path / "mixed.html"
    page.write_bytes(
        b"<!DOCTYPE html><html><body>\n"
        b'<button class="px-4 bg-blue-600">Go</button>\r\n'
        b"<p>tail</p>\n"
        b"</body></html>\r\n"
    )
    applied, _, _ = fix_file(page, {"fitts", "aesthetic-usability"})
    assert applied >= 1
    lines = page.read_bytes().split(b"\n")
    assert b"min-h-11" in lines[1]
    assert [line.endswith(b"\r") for line in lines[:-1]] == [False, True, False, True]
    assert lines[-1] == b""
