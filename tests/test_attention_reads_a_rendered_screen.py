"""
The attention reading of ``scripts/attention.py``, held on a model small
enough to build in the test: the brightness of the image, averaged over the
channels and resized to the 128 x 128 map. What it checks is the plumbing
around any model: the proportions kept, the share and the lift of a box, the
order of the gaze, the command's two outputs, and a missing model refused by
name rather than by a traceback.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

pytest.importorskip("onnx")
from sprezzature_ux_laws_scripts import attention as att  # noqa: E402


def screen(tmp_path: Path, size=(800, 400), bright=(600, 50, 760, 130)) -> Path:
    """A dark screen with one bright button where the attention must go."""
    im = Image.new("RGB", size, (10, 10, 10))
    ImageDraw.Draw(im).rectangle(bright, fill=(255, 255, 255))
    path = tmp_path / "screen.png"
    im.save(path)
    return path


def boxes(tmp_path: Path) -> Path:
    path = tmp_path / "boxes.json"
    path.write_text(
        json.dumps(
            [
                {"text": "Book a call", "href": "/book", "x": 600, "y": 50, "w": 160, "h": 80},
                {"text": "Footer", "x": 0, "y": 340, "w": 800, "h": 60},
            ]
        )
    )
    return path


def test_the_bright_box_takes_the_attention_and_the_first_look(tmp_path, model) -> None:
    density = att.predict(Image.open(screen(tmp_path)), model)
    assert density.shape == (400, 800) and abs(density.sum() - 1) < 1e-6
    cta, footer = att.read_boxes(density, att.load_boxes(boxes(tmp_path)))
    assert cta.text == "Book a call" and cta.share > 10 * footer.share
    assert cta.lift > 3 and cta.order == 1


def test_the_proportions_are_kept_so_a_tall_screen_is_not_squashed(tmp_path, model) -> None:
    """A phone capture: the bright band near the bottom stays near the bottom."""
    path = screen(tmp_path, size=(390, 844), bright=(40, 700, 350, 760))
    density = att.predict(Image.open(path), model)
    rows = density.sum(axis=1)
    assert 690 <= int(np.argmax(rows)) <= 770


def test_the_gaze_moves_on_instead_of_staying_on_the_brightest_point(tmp_path, model) -> None:
    density = att.predict(Image.open(screen(tmp_path)), model)
    path = att.gaze_order(density)
    assert len(path) == att.STEPS and len(set(path)) == len(path)


def test_the_command_prints_one_envelope_with_the_target(tmp_path, model, capsys) -> None:
    out = tmp_path / "heat.png"
    code = att.main(
        [
            str(screen(tmp_path)),
            "--boxes",
            str(boxes(tmp_path)),
            "--model",
            str(model),
            "--target",
            "Book a call",
            "--out",
            str(out),
            "--json",
        ]
    )
    envelope = json.loads(capsys.readouterr().out)
    assert code == 0 and envelope["ok"] is True
    assert envelope["data"]["target"]["order"] == 1
    assert Image.open(out).size == (800, 400)


def test_a_missing_model_is_named_not_a_traceback(tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.delenv(att.MODEL_ENV, raising=False)
    code = att.main([str(screen(tmp_path)), "--model", str(tmp_path / "nope.onnx"), "--json"])
    envelope = json.loads(capsys.readouterr().out)
    assert code == 2 and envelope["ok"] is False
    assert "nope.onnx" in envelope["error"]["message"]


def test_a_box_without_its_coordinates_is_refused_by_name(tmp_path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"text": "x", "x": 1, "y": 2}]))
    with pytest.raises(ValueError, match="lacks w, h"):
        att.load_boxes(bad)


def test_a_look_on_the_upper_edge_of_a_line_reaches_it() -> None:
    density = np.zeros((400, 800))
    density[95, 400] = 1.0  # 5 px above the line, within the margin of 16 px
    line = att.Box("A headline", 100, 100, 600, 40)
    far = att.Box("Far below", 100, 300, 600, 40)
    by = {r.text: r for r in att.read_boxes(density, [line, far])}
    assert by["A headline"].order == 1
    assert by["Far below"].order != 1


def test_the_default_model_is_fetched_once_and_checked(tmp_path, model) -> None:
    import hashlib

    digest = hashlib.sha256(model.read_bytes()).hexdigest()
    target = tmp_path / "cache" / "attention.onnx"
    got = att.fetch_model(target, model.as_uri(), digest)
    assert got == target and target.read_bytes() == model.read_bytes()
    assert not target.with_suffix(".part").exists()


def test_a_download_that_does_not_match_its_digest_is_not_kept(tmp_path, model) -> None:
    target = tmp_path / "cache" / "attention.onnx"
    with pytest.raises(att.ModelMissing, match="SHA-256"):
        att.fetch_model(target, model.as_uri(), "0" * 64)
    assert not target.exists() and not target.with_suffix(".part").exists()


def test_an_unreachable_model_says_where_it_looked(tmp_path) -> None:
    target = tmp_path / "cache" / "attention.onnx"
    with pytest.raises(att.ModelMissing, match="could not be read"):
        att.fetch_model(target, (tmp_path / "absent.onnx").as_uri(), "0" * 64)


def test_focus_runs_from_an_even_spread_to_a_single_point() -> None:
    even = np.full((300, 500), 1 / (300 * 500))
    point = np.zeros((300, 500))
    point[150, 250] = 1.0
    assert att.focus(even) == 0.0
    assert att.focus(point) > 0.95
    half = np.zeros((300, 500))
    half[:, :250] = 1 / (300 * 250)
    assert att.focus(half) == pytest.approx(1 / 12, abs=0.002)  # one bit of 12 on 64 x 64


def test_a_transparent_capture_reads_as_white_not_black() -> None:
    from PIL import Image

    clear = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
    assert att._on_white(clear).getpixel((5, 5)) == (255, 255, 255)
