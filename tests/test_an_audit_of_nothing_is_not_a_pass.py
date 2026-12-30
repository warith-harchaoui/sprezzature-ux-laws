"""
An audit that found no HTML file to read exits 2, not 0.

Found on 2026-12-30: naming a ``.txt`` file, or a directory that holds no
page, printed a warning and exited 0, so a CI gate pointed at the wrong
folder stayed green while it read nothing. Exit 2 is the code the command
already gives when it cannot run (an unknown law, a missing path).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from audit_laws_of_ux import main  # noqa: E402


def test_a_non_html_target_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    notes = tmp_path / "notes.txt"
    notes.write_text("<button>not a page</button>", encoding="utf-8")
    assert main([str(notes)]) == 2
    assert "no HTML file" in capsys.readouterr().err


def test_a_directory_without_html_exits_2(tmp_path: Path) -> None:
    (tmp_path / "readme.md").write_text("# nothing here", encoding="utf-8")
    assert main([str(tmp_path)]) == 2


def test_an_empty_audit_fails_its_envelope(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--json", str(tmp_path)]) == 2
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_a_directory_with_a_page_still_passes(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<p>ok</p>", encoding="utf-8")
    assert main([str(tmp_path)]) == 0
