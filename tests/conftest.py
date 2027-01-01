"""
The attention model small enough to build in a test, shared by the readings
that need one: the brightness of the image, averaged over the channels and
resized to the 128 x 128 map.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def model(tmp_path: Path) -> Path:
    """An ONNX graph whose attention is the image's brightness, sharpened."""
    onnx = pytest.importorskip("onnx")
    from onnx import TensorProto, helper
    from sprezzature_ux_laws_scripts import attention as att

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
