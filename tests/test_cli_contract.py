"""
The CLI contract of lot 7 (2026-12-28), held by running the commands.

Standard output carries the result alone; every JSON output is one envelope
``{"ok", "data", "error"}``; an audit that cannot run is one stderr line and
exit 2 (the auditor is a yes/no check, as grep is); Ctrl-C exits 130; a bug
keeps its traceback; ``--json`` is the one flag that asks for JSON.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import json
from pathlib import Path

import click
import pytest
from click.testing import CliRunner
from sprezzature_ux_laws_scripts import audit_laws_of_ux as audit

from sprezzature_ux_laws.cli import main as twin

CLEAN = '<!doctype html><html lang="en"><head><title>t</title></head><body><p>ok</p></body></html>'


@pytest.fixture
def page(tmp_path: Path) -> Path:
    path = tmp_path / "page.html"
    path.write_text(CLEAN, encoding="utf-8")
    return path


def _raise(exc: BaseException):
    def boom(*_args: object, **_kwargs: object) -> None:
        raise exc

    return boom


@pytest.mark.parametrize("front_door", ["script", "twin"])
def test_a_json_command_prints_one_successful_envelope(front_door: str, page: Path, capsys) -> None:
    if front_door == "script":
        code = audit.main(["--json", str(page)])
        out = capsys.readouterr().out
    else:
        result = CliRunner().invoke(twin, ["--json", str(page)])
        code, out = result.exit_code, result.stdout
    assert code in (0, 1)  # findings are an answer, not a failure
    envelope = json.loads(out)
    assert envelope["ok"] is True and envelope["error"] is None
    assert isinstance(envelope["data"], list)


def test_an_audit_that_cannot_run_fails_with_an_envelope_and_exit_2(tmp_path: Path, capsys) -> None:
    missing = tmp_path / "nope.html"
    assert audit.main(["--json", str(missing)]) == 2
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {
        "ok": False,
        "data": None,
        "error": {
            "type": "FileNotFoundError",
            "message": f"no such file or directory: {missing}",
        },
    }
    assert captured.err.strip().splitlines() == [
        f"Error: FileNotFoundError: no such file or directory: {missing}"
    ]


def test_an_anticipated_failure_is_one_line(
    page: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(audit, "audit_file", _raise(OSError("disk gone")))
    assert audit.main([str(page)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.strip().splitlines() == ["Error: OSError: disk gone"]


def test_stdout_carries_the_result_and_nothing_else(page: Path, capsys) -> None:
    """--fix reports per file on stderr; stdout holds the remaining findings alone."""
    assert audit.main(["--json", "--dry-run", str(page)]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["ok"] is True
    assert "fix(es)" in captured.err and "fix(es)" not in captured.out


def test_ctrl_c_exits_130(page: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audit, "audit_file", _raise(KeyboardInterrupt()))
    with pytest.raises(SystemExit) as stop:
        audit.main([str(page)])
    assert stop.value.code == 130


def test_a_bug_keeps_its_traceback(page: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(audit, "audit_file", _raise(ZeroDivisionError("a bug")))
    with pytest.raises(ZeroDivisionError):
        audit.main([str(page)])


def test_no_format_option_offers_json() -> None:
    """JSON has one door, --json: no `--format` choice may name it."""
    for param in twin.params:
        if "--format" in getattr(param, "opts", []) and isinstance(param.type, click.Choice):
            assert "json" not in param.type.choices
    assert any("--json" in getattr(p, "opts", []) for p in twin.params)


@pytest.mark.parametrize("front_door", ["script", "twin"])
@pytest.mark.parametrize("args", [["--nope"], []], ids=["an unknown option", "no target"])
def test_a_usage_error_under_json_prints_the_failed_envelope(
    front_door: str, args: list[str], capsys
) -> None:
    """stdout stayed empty, so a program reading the envelope met a JSON error of its own."""
    if front_door == "script":
        with pytest.raises(SystemExit) as stop:
            audit.main(["--json", *args])
        code, (out, err) = stop.value.code, capsys.readouterr()
    else:
        result = CliRunner().invoke(twin, ["--json", *args])
        code, out, err = result.exit_code, result.stdout, result.stderr
    assert code == 2
    envelope = json.loads(out)
    assert envelope["ok"] is False and envelope["data"] is None
    assert envelope["error"]["message"] in err


def test_a_usage_error_without_json_keeps_stdout_empty(capsys) -> None:
    with pytest.raises(SystemExit):
        audit.main(["--nope"])
    assert capsys.readouterr().out == ""
