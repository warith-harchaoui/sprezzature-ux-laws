"""
The main-action reading of ``scripts/main_action.py``: which element is the
main action of a screen, with the warnings the attention model's density
gives it. The capture is stood in for by a PNG and its boxes, so no Chrome is
needed; the model is the brightness graph of the attention test.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw

pytest.importorskip("onnx")
from sprezzature_ux_laws_scripts import main_action as ma  # noqa: E402


@dataclass(frozen=True)
class Shot:
    url: str
    device: str
    png: Path
    boxes: list[dict[str, Any]]


SAVE = {
    "text": "Save",
    "tag": "button",
    "type": "submit",
    "cls": "",
    "x": 40,
    "y": 300,
    "w": 120,
    "h": 50,
}
HELP = {"text": "Help", "tag": "a", "type": "", "cls": "btn", "x": 600, "y": 40, "w": 160, "h": 80}


def shot(tmp_path: Path, bright: tuple[int, int, int, int], boxes: list[dict[str, Any]]) -> Shot:
    im = Image.new("RGB", (800, 400), (10, 10, 10))
    ImageDraw.Draw(im).rectangle(bright, fill=(255, 255, 255))
    png = tmp_path / "00-laptop.png"
    im.save(png)
    return Shot("file:///settings.html", "laptop", png, boxes)


def test_the_main_action_is_the_marked_one_then_submit_then_primary() -> None:
    marked = {**HELP, "primary": True}
    styled = {"text": "Go", "tag": "a", "cls": "btn btn-primary"}
    assert ma.main_action([SAVE, marked]) is marked
    assert ma.main_action([styled, SAVE]) is SAVE
    assert ma.main_action([HELP, styled]) is styled
    assert ma.main_action([HELP]) is None


def test_a_main_action_in_the_dark_draws_every_warning(tmp_path, model) -> None:
    help_link = {**HELP, "tag": "button"}  # the bright button is not the main action
    r = ma.read_screen(shot(tmp_path, (600, 40, 760, 120), [SAVE, help_link]), str(model))
    assert r.label == "Save"
    assert {"UXA201", "UXA202", "UXA203"} <= set(r.rules)
    assert r.rival == "Help" and r.rival_share > r.share
    assert Path(r.overlay).is_file()
    assert "'Help' draws more attention" in ma.render([r])


def test_a_bright_main_action_passes(tmp_path, model) -> None:
    r = ma.read_screen(shot(tmp_path, (40, 300, 160, 350), [SAVE, HELP]), str(model))
    assert r.rules == [] and r.order == 1 and r.lift > 1


def test_a_screen_without_a_main_action_says_so(tmp_path, model) -> None:
    r = ma.read_screen(shot(tmp_path, (40, 300, 160, 350), [HELP]), str(model))
    assert r.label is None and r.rules == ["UXA204"]


def test_the_main_action_drawn_twice_is_not_its_own_rival(tmp_path, model) -> None:
    again = {**SAVE, "x": 600, "y": 40, "w": 160, "h": 80}  # the same words in the header
    r = ma.read_screen(shot(tmp_path, (600, 40, 760, 120), [SAVE, again]), str(model))
    assert "UXA203" not in r.rules and r.rival is None


def test_a_main_action_off_the_image_is_not_on_the_first_screen(tmp_path, model) -> None:
    gone = {**SAVE, "x": 900, "y": 500}
    r = ma.read_screen(shot(tmp_path, (40, 300, 160, 350), [gone]), str(model))
    assert r.label is None and r.rules == ["UXA204"]


def test_buttons_that_all_link_to_nowhere_stay_rivals() -> None:
    save = {**SAVE, "href": "#"}
    other = {**HELP, "tag": "button", "href": "#"}
    assert not ma.same_action(save, other)
