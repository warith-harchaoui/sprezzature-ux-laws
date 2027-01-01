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

onnx = pytest.importorskip("onnx")
from onnx import TensorProto, helper  # noqa: E402
from sprezzature_ux_laws_scripts import attention as att  # noqa: E402


@pytest.fixture
def model(tmp_path: Path) -> Path:
    """An ONNX graph whose attention is the image's brightness, sharpened."""
    nodes = [
        helper.make_node("ReduceMean", ["image", "axes"], ["grey"], keepdims=1),
        helper.make_node("Resize", ["grey", "", "", "sizes"], ["small"], mode="linear"),
        helper.make_node("Mul", ["small", "gain"], ["logits"]),
    ]
    inits = [
        helper.make_tensor("axes", TensorProto.INT64, [1], [1]),
        helper.make_tensor("sizes", TensorProto.INT64, [4], [1, 1, att.OUT, att.OUT]),
        helper.make_tensor("gain", TensorProto.FLOAT, [], [6.0]),
    ]
    graph = helper.make_graph(
        nodes,
        "brightness",
        [helper.make_tensor_value_info("image", TensorProto.FLOAT, [1, 3, att.SIDE, att.SIDE])],
        [helper.make_tensor_value_info("logits", TensorProto.FLOAT, [1, 1, att.OUT, att.OUT])],
        inits,
    )
    m = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 18)])
    m.ir_version = 9
    path = tmp_path / "tiny.onnx"
    onnx.save(m, path)
    return path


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
