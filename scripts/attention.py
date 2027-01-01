#!/usr/bin/env python3
"""
attention
=========

Where the eye goes on a rendered screen, in what order: the one measure
of this package that needs pixels rather than markup.

A model predicts, for one image (a page capture, a figure, a map, a GUI
screen, a video frame), the density of the first seconds of free viewing.
The image is fitted in a 448 px square with its proportions kept (a squashed
phone screen moves every line of text), read by a frozen DINOv2 ViT-S/14,
and a light decoder turns its patch tokens into a 128 x 128 map. The model
was trained on UEyes (JIANG et al., CHI 2023, CC BY 4.0), 1,980 screens
seen by 62 people, with the 322 maps of EyeCatchingMaps (WENCLIK and TOUYA,
AGILE 2024, CC BY 4.0) seen four times per pass. On held-out screens and maps
it reaches a correlation of 0.713 and 0.840 with the measured maps, against
0.708 and 0.690 for the screens-only model, or 0.561 on maps for one mean map that never looks
at the image.

From that density this module reads, for the boxes a caller names (the
declared call to action of a page, the message of a figure, the disputed
zone of a map, the main action of a screen):

* ``share``: the part of the predicted attention inside the box;
* ``lift``: that share divided by the box's part of the image, so 1 means
  "as much as its size", 3 "three times its size";
* ``order``: the rank at which the predicted gaze first lands in the box.

The gaze order is winner-take-all with inhibition of return (ITTI & KOCH,
1998) plus a proximity term: the eye goes to the most salient point, that
point dims, then the next fixation prefers a near neighbour. On the UEyes
test screens its first-visit ranks agree with each participant
(Spearman 0.512) a little better than the other participants' consensus does
(0.477), well above a left-to-right, top-to-bottom reading (0.373).

What the model predicts is attention in free viewing, the first seconds. It
is not a click rate: no published study ties predicted attention on a call to
action to conversion, so nothing here says it does.

The model file (ONNX, about 90 MB) runs with onnxruntime on CPU under macOS,
Windows and Linux. Its path comes from ``--model``, then
``SPREZZATURE_ATTENTION_MODEL``, then
``~/.cache/sprezzature-ux-laws/attention_dinov2s_3s_v2.onnx``.

Usage
-----
::

    sprezzature-ux-laws-attention capture.png --boxes boxes.json --out heat.png
    sprezzature-ux-laws-attention capture.png --boxes boxes.json --target "Book a call" --json

``boxes.json`` is a list of ``{"text", "x", "y", "w", "h"}`` in image pixels
(``href`` and ``cta`` optional), the shape a page capture writes.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import functools
import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

if TYPE_CHECKING:
    import numpy as np
    from PIL import Image

#: Side of the square the image is fitted in; 32 patches of 14 px.
SIDE = 448
#: Side of the predicted map.
OUT = 128
#: ImageNet statistics, which DINOv2 was trained with.
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)
#: Inhibition of return, as a fraction of the image; fitted on UEyes.
IOR = 0.06
#: Pull toward the current fixation; fitted on UEyes.
NEAR = 2.0
#: Fixations predicted, about three seconds of viewing.
STEPS = 12
#: A fixation reaches a box within this fraction of the image's longer side:
#: the margin an area of interest is given in eye-tracking studies, about the
#: one degree of visual angle an eye tracker is accurate to. Without it a
#: predicted look that lands on the upper edge of a line of text, as the
#: blurred three-second maps put it, misses the line's own box.
REACH = 0.02
#: The model file when no flag nor environment variable names one.
DEFAULT_MODEL = Path.home() / ".cache" / "sprezzature-ux-laws" / "attention_dinov2s_3s_v2.onnx"
MODEL_ENV = "SPREZZATURE_ATTENTION_MODEL"
#: Where the default model is fetched from on first use, and the digest the
#: download has to match before it is kept.
MODEL_URL = (
    "https://github.com/warith-harchaoui/sprezzature-ux-laws/releases/download/"
    "attention-v2/attention_dinov2s_3s_v2.onnx"
)
MODEL_SHA256 = "1ca9e0ce212bdd95448df58924168be85eb091cf6266a5c5e0ba3461b68f5ee0"


class ModelMissing(FileNotFoundError):
    """The ONNX file is not where the flag, the variable or the default says."""


@dataclass(frozen=True)
class Box:
    """One element of the image, in image pixels."""

    text: str
    x: float
    y: float
    w: float
    h: float
    href: str = ""
    cta: str = ""


@dataclass(frozen=True)
class Reading:
    """What the predicted attention says about one box."""

    text: str
    href: str
    share: float  # percent of the predicted attention inside the box
    lift: float  # share over the box's percent of the image
    order: int | None  # rank of the first predicted fixation inside, 1-based


def model_path(flag: str | None = None) -> Path:
    """The model file: ``--model``, then the variable, then the cache, fetched once."""
    named = flag or os.environ.get(MODEL_ENV)
    path = Path(named or DEFAULT_MODEL).expanduser()
    if path.is_file():
        return path
    if named:
        raise ModelMissing(f"no attention model at {path}; pass --model PATH or set {MODEL_ENV}")
    return fetch_model(path)


def fetch_model(path: Path, url: str = MODEL_URL, sha256: str = MODEL_SHA256) -> Path:
    """Download the default model once, in one request, kept only if its digest matches."""
    import hashlib
    import http.client
    import tempfile
    import urllib.request

    request = urllib.request.Request(url, headers={"User-Agent": "sprezzature-ux-laws"})
    digest = hashlib.sha256()
    part: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # A name of its own: two first readings at once must not write one file.
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False) as out:
            part = Path(out.name)
            with urllib.request.urlopen(request, timeout=60) as answer:
                for chunk in iter(lambda: answer.read(1 << 20), b""):
                    digest.update(chunk)
                    out.write(chunk)
    except (OSError, http.client.HTTPException) as exc:
        if part is not None:
            part.unlink(missing_ok=True)
        raise ModelMissing(
            f"no attention model at {path}, and {url} could not be read ({exc}); "
            f"pass --model PATH or set {MODEL_ENV}"
        ) from exc
    if digest.hexdigest() != sha256:
        part.unlink(missing_ok=True)
        raise ModelMissing(f"{url} did not match its SHA-256; nothing was kept")
    if part is None:
        raise ModelMissing(f"{url} gave nothing to keep")
    part.replace(path)
    return path


def letterbox(image: Image.Image, side: int, fill: Any) -> Image.Image:
    """``image`` inside a ``side`` square, proportions kept, top-left aligned."""
    from PIL import Image

    scale = side / max(image.size)
    w, h = max(1, round(image.width * scale)), max(1, round(image.height * scale))
    canvas = Image.new(image.mode, (side, side), fill)
    canvas.paste(image.resize((w, h), Image.Resampling.BICUBIC), (0, 0))
    return canvas


def _on_white(image: Image.Image) -> Image.Image:
    """``image`` in RGB, its transparent pixels white rather than black."""
    from PIL import Image

    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(white, rgba).convert("RGB")
    return image.convert("RGB")


def _input(image: Image.Image) -> np.ndarray:
    import numpy as np

    square = letterbox(_on_white(image), SIDE, (255, 255, 255))
    x = np.asarray(square, dtype=np.float32) / 255.0
    x = (x - np.array(MEAN, np.float32)) / np.array(STD, np.float32)
    return x.transpose(2, 0, 1)[None]


def _density(logits: np.ndarray) -> np.ndarray:
    import numpy as np

    flat = logits.reshape(-1).astype(np.float64)
    e = np.exp(flat - flat.max())
    return (e / e.sum()).reshape(logits.shape[-2:])


@functools.lru_cache(maxsize=2)
def _session(model: str) -> Any:
    """One ONNX session per model file: loading 90 MB per image was most of a sweep's time."""
    try:
        import onnxruntime as ort
    except ImportError as exc:
        raise ImportError(
            f"the attention reading needs onnxruntime, which could not be imported on Python "
            f"{sys.version_info.major}.{sys.version_info.minor} ({exc}); its wheels stop at 3.14"
        ) from exc
    return ort.InferenceSession(model, providers=["CPUExecutionProvider"])


def predict(image: Image.Image, model: Path) -> np.ndarray:
    """Predicted attention density over ``image`` at its own size; sums to 1."""
    import numpy as np
    from PIL import Image

    session = _session(str(model))
    name = session.get_inputs()[0].name
    dens = _density(session.run(None, {name: _input(image)})[0])
    scale = OUT / max(image.size)
    w, h = max(1, round(image.width * scale)), max(1, round(image.height * scale))
    crop = dens[:h, :w].astype(np.float32)
    full = np.asarray(
        Image.fromarray(crop).resize(image.size, Image.Resampling.BILINEAR), dtype=np.float64
    )
    full = np.clip(full, 0, None)
    return full / (full.sum() or 1.0)


def gaze_order(density: np.ndarray, steps: int = STEPS) -> list[tuple[float, float]]:
    """Predicted fixations, in order, as (x, y) fractions of the image."""
    import numpy as np

    small = density
    if max(density.shape) > OUT:  # the order needs the shape of the map, not its pixels
        from PIL import Image

        f = OUT / max(density.shape)
        size = (max(1, round(density.shape[1] * f)), max(1, round(density.shape[0] * f)))
        small = np.asarray(
            Image.fromarray(density.astype(np.float32)).resize(size, Image.Resampling.BILINEAR)
        )
    h, w = small.shape
    yy, xx = np.mgrid[0:h, 0:w]
    yy, xx = yy / h, xx / w
    s = small / (small.max() or 1.0)
    points: list[tuple[float, float]] = []
    current: tuple[float, float] | None = None
    for _ in range(steps):
        if s.max() <= 1e-9:  # the map is spent: no look is left to predict
            break
        score = s
        if current is not None:
            score = s * np.exp(-NEAR * ((xx - current[0]) ** 2 + (yy - current[1]) ** 2))
        y, x = divmod(int(score.argmax()), w)
        current = (x / w, y / h)
        points.append(current)
        s = s * (1 - np.exp(-((xx - current[0]) ** 2 + (yy - current[1]) ** 2) / (2 * IOR**2)))
    return points


#: The grid focus is measured on, so the score does not move with image size.
FOCUS_GRID = 64


def focus(density: np.ndarray, grid: int = FOCUS_GRID) -> float:
    """How concentrated the predicted attention is, from 0 (spread evenly) to 1 (one point).

    One minus the entropy of the density, pooled on a fixed ``grid`` x ``grid``
    lattice, over the entropy of an even spread. Neurons and Attention Insight
    sell a "focus" score of this kind; this one says how it is computed.
    """
    import numpy as np
    from PIL import Image

    pooled = np.asarray(
        Image.fromarray(density.astype(np.float32)).resize((grid, grid), Image.Resampling.BOX),
        dtype=np.float64,
    )
    q = pooled / (pooled.sum() or 1.0)
    q = q[q > 0]
    return round(float(1 + (q * np.log(q)).sum() / np.log(grid * grid)), 3)


def read_boxes(density: np.ndarray, boxes: list[Box]) -> list[Reading]:
    """Share, lift and first-visit rank of each box, largest share first."""
    h, w = density.shape
    path = gaze_order(density)
    reach = REACH * max(h, w)
    out = []
    for b in boxes:
        x0, y0 = max(int(b.x), 0), max(int(b.y), 0)
        x1, y1 = min(int(b.x + b.w), w), min(int(b.y + b.h), h)
        if x1 <= x0 or y1 <= y0:
            continue
        share = float(density[y0:y1, x0:x1].sum())
        area = (x1 - x0) * (y1 - y0) / (w * h)
        order = next(
            (
                i
                for i, (px, py) in enumerate(path, 1)
                if x0 - reach <= px * w < x1 + reach and y0 - reach <= py * h < y1 + reach
            ),
            None,
        )
        out.append(
            Reading(
                b.text,
                b.href,
                round(100 * share, 2),
                round(share / area, 2) if area else 0.0,
                order,
            )
        )
    return sorted(out, key=lambda r: -r.share)


def load_boxes(path: Path) -> list[Box]:
    """Boxes from a JSON list; a box lacking a coordinate is refused by name."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"{path}: expected a JSON list of boxes")
    boxes = []
    for i, item in enumerate(raw):
        missing = [k for k in ("x", "y", "w", "h") if k not in item]
        if missing:
            raise ValueError(f"{path}: box {i} lacks {', '.join(missing)}")
        boxes.append(
            Box(
                str(item.get("text", "")),
                float(item["x"]),
                float(item["y"]),
                float(item["w"]),
                float(item["h"]),
                str(item.get("href", "")),
                str(item.get("cta", "")),
            )
        )
    return boxes


def overlay(image: Image.Image, density: np.ndarray, marks: list[Box] | None = None) -> Image.Image:
    """The heat over a dimmed image; ``marks`` outlined, the gaze order numbered."""
    import numpy as np
    from PIL import Image, ImageDraw

    s = density / (density.max() or 1.0)
    base = np.asarray(image.convert("RGB"), dtype=np.float32) * 0.6 + 40
    heat = np.stack([np.full_like(s, 225.0), 70 + 110 * (1 - s), np.full_like(s, 30.0)], -1)
    alpha = (np.clip(s, 0, 1) ** 1.5 * 0.75)[..., None]
    out = Image.fromarray((base * (1 - alpha) + heat * alpha).clip(0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(out)
    for b in marks or []:
        draw.rectangle([b.x, b.y, b.x + b.w, b.y + b.h], outline=(20, 90, 200), width=3)
    w, h = image.size
    r = max(9, round(min(w, h) / 60))
    for i, (px, py) in enumerate(gaze_order(density)[:6], 1):
        cx, cy = px * w, py * h
        draw.ellipse(
            [cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255), outline=(20, 20, 20), width=2
        )
        draw.text((cx, cy), str(i), fill=(20, 20, 20), anchor="mm")
    return out


def analyse(
    image_path: Path, boxes_path: Path | None, target: str, model: str | None, out: Path | None
) -> dict[str, Any]:
    """The whole reading of one image, the ``data`` of the ``--json`` envelope."""
    from PIL import Image

    image = Image.open(image_path)
    density = predict(image, model_path(model))
    boxes = load_boxes(boxes_path) if boxes_path else []
    readings = read_boxes(density, boxes)
    chosen = [r for r in readings if target and (target in r.text or target == r.href)]
    if out:
        marks = [b for b in boxes if target and (target in b.text or target == b.href)]
        overlay(image, density, marks).save(out)
    return {
        "image": str(image_path),
        "size": list(image.size),
        "focus": focus(density),
        "gaze_order": [[round(x, 4), round(y, 4)] for x, y in gaze_order(density)],
        "boxes": [asdict(r) for r in readings],
        "target": asdict(chosen[0]) if chosen else None,
        "overlay": str(out) if out else None,
    }


def _text_report(data: dict[str, Any]) -> str:
    lines = [f"{data['image']}  {data['size'][0]}x{data['size'][1]}  focus {data['focus']}"]
    if data["target"]:
        t = data["target"]
        rank = f"reached {t['order']}" if t["order"] else "not reached in the first fixations"
        lines.append(f"target {t['text']!r}: {t['share']}% of attention, lift {t['lift']}, {rank}")
    for r in data["boxes"][:8]:
        lines.append(
            f"  {r['share']:6.2f}%  lift {r['lift']:5.2f}  order {r['order'] or '-':>2}  {r['text'][:50]}"
        )
    if data["overlay"]:
        lines.append(f"overlay: {data['overlay']}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """CLI entry point; 0 on a reading, 2 when the reading cannot run."""
    import click
    from _click import run_command, sprezzature_command

    @sprezzature_command(
        "sprezzature-ux-laws-attention",
        help=(
            "Predicted attention on a rendered screen: where the eye goes in the "
            "first seconds, in what order, how much of it each named element gets.\n\n"
            "IMAGE is a capture of a page, a figure, a map, a screen or a video frame."
        ),
    )
    @click.argument("image", type=click.Path(path_type=Path))
    @click.option(
        "--boxes",
        type=click.Path(path_type=Path),
        default=None,
        help="JSON list of {text, x, y, w, h} boxes in image pixels.",
    )
    @click.option("--target", default="", help="Text or href of the element that counts.")
    @click.option("--model", default=None, help=f"ONNX model file (default ${MODEL_ENV}).")
    @click.option(
        "--out",
        type=click.Path(path_type=Path),
        default=None,
        help="Write the heat overlay, with the gaze order numbered, to this PNG.",
    )
    @click.option(
        "--json",
        "json_",
        is_flag=True,
        default=False,
        help="Emit one JSON envelope instead of a text report.",
    )
    def command(
        image: Path,
        boxes: Path | None,
        target: str,
        model: str | None,
        out: Path | None,
        json_: bool,
    ) -> int:
        """Read the image and print the result."""
        if not image.is_file():
            raise FileNotFoundError(f"no image at {image}")
        data = analyse(image, boxes, target, model, out)
        if json_:
            from os_helper.envelope import emit

            emit(data)
        else:
            click.echo(_text_report(data), nl=False)
        return 0

    from sprezzature_ux_laws._contract import guard, wants_json

    return guard(lambda: run_command(command, argv), as_json=wants_json(argv), failure_exit=2)


if __name__ == "__main__":
    sys.exit(main())
