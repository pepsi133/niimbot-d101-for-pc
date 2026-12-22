"""Mixed labels from a TOML file: text, QR codes and images, placed in mm.

[[item]]
type = "text"          # text, qr or image
text = "Hello"
box = [2, 2, 28, 10]   # x, y, width, height in reading direction
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from PIL import Image

from .records import Record, fill
from .render import Label, dither, dots, draw_qr, draw_text, fit_image

_KEYS = {
    "text": {"text", "font", "size", "align"},
    "qr": {"data"},
    "image": {"file", "fit", "dither"},
}
_REQUIRED = {"text": "text", "qr": "data", "image": "file"}


def render_layout(
    path: Path, label: Label, *, portrait: bool = False, record: Record | None = None
) -> Image.Image:
    """Draw the label. With a record, {column} in text, QR data and file names is filled in."""
    try:
        document = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path.name}: {exc}") from None
    items = document.get("item")
    if not isinstance(items, list) or not items:
        raise ValueError(f"{path.name} has no [[item]] entries")
    canvas = label.canvas(portrait)
    for number, item in enumerate(items, 1):
        try:
            _draw(canvas, label, portrait, item, path.parent, record)
        except (ValueError, TypeError, KeyError, OSError) as exc:
            raise ValueError(f"{path.name}, item {number}: {exc}") from exc
    return canvas


def _draw(
    canvas: Image.Image,
    label: Label,
    portrait: bool,
    item: dict,
    folder: Path,
    record: Record | None,
) -> None:
    kind = item.get("type")
    if kind not in _KEYS:
        raise ValueError("type must be text, qr or image")
    if unknown := set(item) - _KEYS[kind] - {"type", "box"}:
        raise ValueError(f"unknown key {min(unknown)!r} for {kind}")
    if _REQUIRED[kind] not in item:
        raise ValueError(f"{_REQUIRED[kind]!r} is missing")
    if record is not None:
        content = fill(item[_REQUIRED[kind]], record)
        if not content.strip():
            return  # empty cell: leave this place blank
        item = item | {_REQUIRED[kind]: content}
    if "box" in item:
        if len(item["box"]) != 4:
            raise ValueError("box must be [x, y, width, height] in mm")
        x, y, width, height = item["box"]
        horizontal, vertical = (dots, label.feed_dots) if portrait else (label.feed_dots, dots)
        box = (horizontal(x), vertical(y), horizontal(x + width), vertical(y + height))
    else:
        box = (0, 0, *canvas.size)
    if box[0] < 0 or box[1] < 0 or box[2] > canvas.width or box[3] > canvas.height:
        raise ValueError("the box is larger than the label")
    if box[0] >= box[2] or box[1] >= box[3]:
        raise ValueError("the box is empty")
    if kind == "text":
        options = {key: item[key] for key in ("font", "size", "align") if key in item}
        draw_text(canvas, item["text"], box, **options)
    elif kind == "qr":
        draw_qr(canvas, item["data"], box)
    else:
        with Image.open(folder / item["file"]) as source:
            image = fit_image(
                source, (box[2] - box[0], box[3] - box[1]), item.get("fit", "contain")
            )
        canvas.paste(dither(image, item.get("dither", "atkinson")), box[:2])
