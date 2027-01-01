#!/usr/bin/env python3
"""
main_action
===========

Does the eye find the main action of a screen? A page, a generated
component or a local GUI is captured on its first screen at four device
sizes. Its main action is recognised among its buttons and links, then the
attention model of :mod:`attention` says where the gaze lands.

A screen has one main action, the one the person came to do: submit the
form, save the settings, start the run. Material Design gives it the one
filled button of the screen. The Nielsen Norman Group's guidance on
primary buttons says the same thing for the same reason: two actions that
look equally important make the person stop and choose (Hick's law, which
this package already measures on menus).

The main action is, in this order:

1. the element marked ``data-primary`` or ``data-cta="primary"``;
2. a submit button (``<button type="submit">``, ``<input type="submit">``);
3. a button or link whose class names it ``primary`` or ``cta``.

Findings, all warnings, because the model predicts looking, not clicking:

``UXA201`` the gaze does not reach the main action in its first fixations.
``UXA202`` the main action gets less attention than its size would give it.
``UXA203`` another action draws more attention than the main one.
``UXA204`` (info) no main action is recognisable on the first screen at this
size: it is below the fold, or nothing marks it.

Usage
-----
::

    sprezzature-ux-laws-main-action http://127.0.0.1:8080/
    sprezzature-ux-laws-main-action settings.html --device phone --json

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

#: The first predicted fixations the main action has to be reached within.
FIRST_LOOKS = 6

_PRIMARY_CLASS = re.compile(r"(^|[\s_-])(primary|cta)($|[\s_-])", re.I)

MESSAGES = {
    "UXA201": "the predicted gaze does not reach it in its first {n} fixations",
    "UXA202": "it gets less attention than its size would give it (lift {lift})",
    "UXA203": "{other!r} draws more attention ({other_share}% against {share}%)",
    "UXA204": "none on the first screen at this size (below the fold, or mark it data-primary)",
}


@dataclass(frozen=True)
class ActionReading:
    """The main action of one screen at one device size."""

    url: str
    device: str
    label: str | None
    share: float | None
    lift: float | None
    order: int | None
    rules: list[str]
    overlay: str
    rival: str | None = None
    rival_share: float | None = None


def is_action(box: dict[str, Any]) -> bool:
    """A button, a submit input or a link styled as one."""
    return box.get("tag") in ("button", "input") or bool(_PRIMARY_CLASS.search(box.get("cls", "")))


def main_action(boxes: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The main action among ``boxes``, by the three steps of the module docstring."""
    steps = (
        lambda b: b.get("primary") or b.get("cta", "").strip().lower() == "primary",
        lambda b: b.get("type", "").lower() == "submit" and b.get("tag") in ("button", "input"),
        lambda b: bool(_PRIMARY_CLASS.search(b.get("cls", ""))),
    )
    for step in steps:
        found = [b for b in boxes if step(b)]
        if found:
            return found[0]
    return None


#: Two boxes overlapping this much of the smaller one are one action drawn twice.
SAME_PLACE = 0.5


def same_action(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """``b`` repeats ``a``: the same link, the same words, or the same place on screen."""
    href = (a.get("href") or "").strip()
    # "#" and javascript: lead nowhere: a shared one says nothing about the action.
    if href and not href.startswith(("#", "javascript:")) and href == b.get("href"):
        return True
    if a.get("text") and a.get("text", "").strip().lower() == b.get("text", "").strip().lower():
        return True
    ox = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    oy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    smaller = min(a["w"] * a["h"], b["w"] * b["h"]) or 1
    return ox > 0 and oy > 0 and ox * oy / smaller > SAME_PLACE


def _box(att: Any, b: dict[str, Any]) -> Any:
    return att.Box(b["text"], b["x"], b["y"], b["w"], b["h"], b.get("href", ""), b.get("cta", ""))


def read_screen(shot: Any, model: str | None) -> ActionReading:
    """The attention reading of the main action on one capture."""
    import attention as att
    from PIL import Image

    image = Image.open(shot.png)
    density = att.predict(image, att.model_path(model))
    chosen = main_action(shot.boxes)
    heat = shot.png.with_name(shot.png.stem + "-attention.png")
    att.overlay(image, density, [_box(att, chosen)] if chosen else []).save(heat)
    if chosen is None:
        return ActionReading(shot.url, shot.device, None, None, None, None, ["UXA204"], str(heat))
    # A header and a hero both offering the main action, or a button inside
    # its own link, are the main action again: they are not rivals to it.
    actions = [b for b in shot.boxes if is_action(b) and not same_action(chosen, b)]
    # read_boxes ranks its answer by share: the main action is read on its own.
    found = att.read_boxes(density, [_box(att, chosen)])
    if not found:  # a box the image does not hold: off the first screen
        return ActionReading(shot.url, shot.device, None, None, None, None, ["UXA204"], str(heat))
    main = found[0]
    others = att.read_boxes(density, [_box(att, b) for b in actions])
    rules = []
    if main.order is None or main.order > FIRST_LOOKS:
        rules.append("UXA201")
    if main.lift < 1:
        rules.append("UXA202")
    rival = max(others, key=lambda r: r.share, default=None)
    if rival is not None and rival.share > main.share:
        rules.append("UXA203")
    return ActionReading(
        shot.url,
        shot.device,
        main.text,
        main.share,
        main.lift,
        main.order,
        rules,
        str(heat),
        rival.text if rival else None,
        rival.share if rival else None,
    )


def message(reading: ActionReading, rule: str) -> str:
    """The sentence of ``rule`` for ``reading``."""
    return MESSAGES[rule].format(
        n=FIRST_LOOKS,
        lift=reading.lift,
        share=reading.share,
        other=reading.rival,
        other_share=reading.rival_share,
    )


def render(readings: list[ActionReading]) -> str:
    """One line per screen and device, then one line per finding."""
    lines = []
    for r in readings:
        head = f"{r.device:8s} {r.url}"
        if r.label is None:
            lines.append(f"{head}  no main action")
        else:
            where = f"reached at fixation {r.order}" if r.order else "not reached"
            lines.append(f"{head}  {r.label!r}: {r.share}% of attention, lift {r.lift}, {where}")
        lines += [f"    {rule}: {message(r, rule)}" for rule in r.rules]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """CLI entry point; 1 when a main action draws a warning, 2 when the reading cannot run."""
    import click
    from _capture import DEVICES, capture
    from _click import run_command, sprezzature_command

    @sprezzature_command(
        "sprezzature-ux-laws-main-action",
        help=(
            "Predicted attention on the main action of a screen, on its first screen at "
            "phone, tablet, laptop and desktop sizes.\n\n"
            "PAGES are URLs (http, https or file) or local HTML files."
        ),
    )
    @click.argument("pages", nargs=-1, required=True)
    @click.option(
        "--device",
        "devices",
        multiple=True,
        type=click.Choice(list(DEVICES)),
        help="Device sizes to read (repeatable). Default: all four.",
    )
    @click.option(
        "--out",
        type=click.Path(path_type=Path),
        default=Path("main-action"),
        show_default=True,
        help="Folder for the captures and the heat overlays.",
    )
    @click.option("--model", default=None, help="ONNX attention model.")
    @click.option("--json", "json_", is_flag=True, help="Emit one JSON envelope.")
    def command(
        pages: tuple[str, ...], devices: tuple[str, ...], out: Path, model: str | None, json_: bool
    ) -> int:
        """Capture, read, report."""
        urls = [p if "://" in p else Path(p).resolve().as_uri() for p in pages]
        readings = [read_screen(s, model) for s in capture(urls, out, list(devices) or None)]
        if json_:
            from os_helper.envelope import emit

            emit(
                {
                    "readings": [
                        {**asdict(r), "messages": [message(r, x) for x in r.rules]}
                        for r in readings
                    ]
                }
            )
        else:
            click.echo(render(readings), nl=False)
        warned = {"UXA201", "UXA202", "UXA203"}
        return 1 if any(warned & set(r.rules) for r in readings) else 0

    from sprezzature_ux_laws._contract import guard, wants_json

    return guard(lambda: run_command(command, argv), as_json=wants_json(argv), failure_exit=2)


if __name__ == "__main__":
    sys.exit(main())
