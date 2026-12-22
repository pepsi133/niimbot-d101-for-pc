"""Label canvas, text, dithering, and the conversion to a printer page.

A canvas is a grey image of the whole label in reading direction, 8 dots per mm.
Landscape text runs along the feed, so the canvas is turned 90 degrees clockwise
for the printer: its left edge is printed first (docs/PROTOCOL.md section 8).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from .encode import HEAD_DOTS, Page

DOTS_PER_MM = 8
MAX_WIDTH_MM, MAX_LENGTH_MM = 25, 200
DITHERS = ("atkinson", "floyd-steinberg", "ordered", "threshold")
# A label narrower than the head sits at the side of column 191. How much of it is out of reach
# there depends on the roll. Measured in mm; other narrow rolls count as 0 (docs/MEASURING.md).
NARROW_EDGES_MM = {14.0: 1.4}
FITS = ("contain", "cover", "stretch", "none")
FONT_CANDIDATES = ("DejaVuSans.ttf", "arial.ttf", "LiberationSans-Regular.ttf")
_BAYER = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)


def dots(mm: float) -> int:
    return round(mm * DOTS_PER_MM)


@dataclass(frozen=True)
class Label:
    """Label size as printed on the box: width across the head, length along the feed."""

    width_mm: float
    length_mm: float
    scale: float = 1.0  # real length of one printed mm along the feed, depends on the roll
    edge_mm: float | None = None  # out of reach at the top edge in reading direction

    def __post_init__(self) -> None:
        if not 5 <= self.width_mm <= MAX_WIDTH_MM or not 5 <= self.length_mm <= MAX_LENGTH_MM:
            raise ValueError(
                f"label {self} is outside 5-{MAX_WIDTH_MM} mm width and 5-{MAX_LENGTH_MM} mm length"
            )
        if not 0.9 <= self.scale <= 1.1:
            raise ValueError("the length scale must be 0.9-1.1")
        if self.edge_mm is not None and not 0 <= self.edge_mm <= 5:
            raise ValueError("the edge must be 0-5 mm")

    def __str__(self) -> str:
        return f"{self.width_mm:g}x{self.length_mm:g}"

    @classmethod
    def parse(cls, text: str) -> Label:
        match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*x\s*(\d+(?:\.\d+)?)\s*", text.lower())
        if not match:
            raise ValueError(f"label size {text!r} is not WIDTHxLENGTH in mm, for example 25x50")
        return cls(float(match[1]), float(match[2]))

    def feed_dots(self, mm: float) -> int:
        """Dots along the feed for a real length."""
        return round(mm * DOTS_PER_MM / self.scale)

    def canvas(self, portrait: bool = False) -> Image.Image:
        size = (self.feed_dots(self.length_mm), dots(self.width_mm))
        return Image.new("L", size[::-1] if portrait else size, 255)

    def edge_dots(self) -> int:
        """Dots of the label beyond column 191."""
        if self.edge_mm is not None:
            return dots(self.edge_mm)
        across = dots(self.width_mm)
        if across > HEAD_DOTS:
            return (across - HEAD_DOTS) // 2
        return dots(NARROW_EDGES_MM.get(self.width_mm, 0))

    def printable_box(self, portrait: bool = False) -> tuple[int, int, int, int]:
        """Part of the canvas that the print head reaches."""
        length, across = self.canvas().size
        low = self.edge_dots()
        high = min(low + HEAD_DOTS, across)
        return (across - high, 0, across - low, length) if portrait else (0, low, length, high)


def to_page(
    canvas: Image.Image,
    label: Label,
    *,
    portrait: bool = False,
    offset_mm: tuple[float, float] = (0, 0),
) -> Page:
    """Turn, shift and crop a black-and-white canvas to 192 columns.

    The offset is physical: hold the label so that landscape text reads normally,
    then x moves the print to the right and y moves it down.
    """
    landscape = canvas.transpose(Image.Transpose.ROTATE_90) if portrait else canvas
    head = Image.new("L", (landscape.width, HEAD_DOTS), 255)
    shift = (label.feed_dots(offset_mm[0]), dots(offset_mm[1]) - label.edge_dots())
    head.paste(landscape, shift)
    turned = head.transpose(Image.Transpose.ROTATE_270)
    return Page.from_bytes(ImageChops.invert(turned.point(_BLACK_BELOW_128)).convert("1").tobytes())


_BLACK_BELOW_128 = [0] * 128 + [255] * 128


def to_grey(image: Image.Image) -> Image.Image:
    """Grey on a white background. Transparent areas become white."""
    image = ImageOps.exif_transpose(image).convert("RGBA")
    white = Image.new("RGBA", image.size, "white")
    return Image.alpha_composite(white, image).convert("L")


def _text_edges(image: Image.Image) -> bytes:
    """Non-zero where black and white meet: smooth letter edges, which dithering would fray."""
    dark = image.filter(ImageFilter.MinFilter(3)).point([255] * 48 + [0] * 208)
    light = image.filter(ImageFilter.MaxFilter(3)).point([0] * 208 + [255] * 48)
    return ImageChops.darker(dark, light).tobytes()


def dither(image: Image.Image, method: str = "atkinson") -> Image.Image:
    """Grey to pure black and white, still in mode L."""
    if method == "threshold":
        return image.point(_BLACK_BELOW_128)
    if method == "floyd-steinberg":
        return image.convert("1", dither=Image.Dither.FLOYDSTEINBERG).convert("L")
    if method not in DITHERS:
        raise ValueError(f"unknown dither method {method!r}")
    width, height = image.size
    source = image.tobytes()
    if method == "ordered":
        return Image.frombytes(
            "L",
            image.size,
            bytes(
                255 if v > (_BAYER[(i // width % 4) * 4 + i % width % 4] + 0.5) * 16 else 0
                for i, v in enumerate(source)
            ),
        )
    edges = _text_edges(image)
    # Atkinson drops a quarter of the error, which keeps white areas and text edges clean.
    # Two spare columns and rows take the error that leaves the image.
    stride = width + 2
    level = [0.0] * (stride * (height + 2))
    for y in range(height):
        level[y * stride : y * stride + width] = source[y * width : (y + 1) * width]
    result = bytearray(width * height)
    for y in range(height):
        for x in range(width):
            at = y * stride + x
            value = 255 if level[at] >= 128 else 0
            if edges[y * width + x]:
                result[y * width + x] = 255 if source[y * width + x] >= 128 else 0
                continue
            result[y * width + x] = value
            share = (level[at] - value) / 8
            if share:
                level[at + 1] += share
                level[at + 2] += share
                if x:
                    level[at + stride - 1] += share
                level[at + stride] += share
                level[at + stride + 1] += share
                level[at + 2 * stride] += share
    return Image.frombytes("L", image.size, bytes(result))


def fit_image(image: Image.Image, size: tuple[int, int], fit: str = "contain") -> Image.Image:
    """Scale to exactly this size, with white around it where needed."""
    size = (max(size[0], 1), max(size[1], 1))
    grey = to_grey(image)
    if fit == "stretch":
        return grey.resize(size, Image.Resampling.LANCZOS)
    if fit == "cover":
        return ImageOps.fit(grey, size, Image.Resampling.LANCZOS)
    if fit == "contain":
        grey = ImageOps.contain(grey, size, Image.Resampling.LANCZOS)
    elif fit != "none":
        raise ValueError(f"unknown fit {fit!r}")
    result = Image.new("L", size, 255)
    result.paste(grey, ((size[0] - grey.width) // 2, (size[1] - grey.height) // 2))
    return result


def load_font(font: str | None, size: int) -> ImageFont.FreeTypeFont:
    if font:
        try:
            return ImageFont.truetype(font, size)
        except OSError:
            raise ValueError(f"cannot open the font {font!r}") from None
    for name in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def draw_text(
    canvas: Image.Image,
    text: str,
    box: tuple[int, int, int, int],
    *,
    font: str | None = None,
    size: int | None = None,
    align: str = "left",
) -> int:
    """Draw text into the box, vertically centred. Without a size, use the largest that fits.

    Returns the font size in dots.
    """
    if not text.strip():
        raise ValueError("the text is empty")
    draw = ImageDraw.Draw(canvas)
    draw.fontmode = "1"  # no grey edges: the printer has only black and white
    width, height = box[2] - box[0], box[3] - box[1]

    def measure(points: int) -> tuple[ImageFont.FreeTypeFont, tuple[float, float, float, float]]:
        face = load_font(font, points)
        return face, draw.multiline_textbbox((0, 0), text, font=face, align=align, spacing=2)

    def fits(points: int) -> bool:
        _, (left, top, right, bottom) = measure(points)
        return right - left <= width and bottom - top <= height

    if size is None:
        low, high = 6, max(height, 6)
        if not fits(low):
            raise ValueError("the text does not fit on the label, even at the smallest size")
        while low < high:
            middle = (low + high + 1) // 2
            low, high = (middle, high) if fits(middle) else (low, middle - 1)
        size = low
    elif not fits(size):
        raise ValueError(f"the text does not fit on the label at font size {size}")
    face, (left, top, right, bottom) = measure(size)
    x = box[0] + {"left": 0, "center": 0.5, "right": 1}[align] * (width - (right - left))
    y = box[1] + (height - (bottom - top)) / 2
    draw.multiline_text(
        (round(x - left), round(y - top)), text, fill=0, font=face, align=align, spacing=2
    )
    return size


def text_canvas(
    label: Label,
    text: str,
    *,
    portrait: bool = False,
    font: str | None = None,
    size: int | None = None,
    align: str = "center",
    margin_mm: float = 1.0,
) -> Image.Image:
    """A label with text on the whole printable area."""
    canvas = label.canvas(portrait)
    left, top, right, bottom = label.printable_box(portrait)
    margin = dots(margin_mm)
    box = (left + margin, top + margin, right - margin, bottom - margin)
    draw_text(canvas, text, box, font=font, size=size, align=align)
    return canvas


def image_canvas(
    label: Label,
    image: Image.Image,
    *,
    portrait: bool = False,
    fit: str = "contain",
    method: str = "atkinson",
) -> Image.Image:
    """A label with an image on the whole printable area."""
    canvas = label.canvas(portrait)
    box = label.printable_box(portrait)
    picture = fit_image(image, (box[2] - box[0], box[3] - box[1]), fit)
    canvas.paste(dither(picture, method), box[:2])
    return canvas


def cable_canvas(
    label: Label,
    front: str,
    back: str | None = None,
    tail: str | None = None,
    *,
    flag_mm: float = 37.0,
    font: str | None = None,
    size: int | None = None,
    margin_mm: float = 1.5,
) -> Image.Image:
    """A cable flag: two sides that fold over each other, then a narrow tail around the cable.

    Both sides read upright after the fold. The tail is usually hidden, so it stays blank
    unless there is text for it.
    """
    canvas = label.canvas()
    _, top, _, bottom = label.printable_box()
    fold, shoulder = label.feed_dots(flag_mm), label.feed_dots(2 * flag_mm)
    if shoulder >= canvas.width:
        raise ValueError(f"two sides of {flag_mm:g} mm and a tail do not fit on {label} mm")
    margin = dots(margin_mm)
    across = (top + margin, bottom - margin)
    sides = [(margin, fold - margin, front), (fold + margin, shoulder - margin, back or front)]
    if size is None:  # the same size on both sides
        size = min(
            draw_text(label.canvas(), text, (left, across[0], right, across[1]), font=font)
            for left, right, text in sides
        )
    for left, right, text in sides:
        box = (left, across[0], right, across[1])
        draw_text(canvas, text, box, font=font, size=size, align="center")
    if tail:
        # The tail is about half as wide as the flag and centred on it.
        quarter = canvas.height // 4
        box = (
            shoulder + margin,
            quarter + dots(0.5),
            canvas.width - margin,
            canvas.height - quarter,
        )
        draw_text(canvas, tail, box, font=font, align="center")
    return canvas


def draw_qr(canvas: Image.Image, data: str, box: tuple[int, int, int, int]) -> None:
    """Draw a QR code with whole-dot modules, as large as the box allows."""
    try:
        import qrcode
    except ImportError:
        raise ValueError(
            "QR codes need the extra package: pip install 'niimbot-d101[qr]'"
        ) from None
    code = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M)
    code.add_data(data)
    code.make(fit=True)
    matrix = code.get_matrix()
    width, height = box[2] - box[0], box[3] - box[1]
    module = min(width, height) // len(matrix)
    if module < 2:
        raise ValueError("the QR code is too small to scan: use a larger box or less data")
    side = module * len(matrix)
    left, top = box[0] + (width - side) // 2, box[1] + (height - side) // 2
    draw = ImageDraw.Draw(canvas)
    for row, cells in enumerate(matrix):
        for column, black in enumerate(cells):
            if black:
                x, y = left + column * module, top + row * module
                draw.rectangle((x, y, x + module - 1, y + module - 1), fill=0)


def test_pattern(label: Label) -> Image.Image:
    """Frame on the outermost printable dots, 1 mm rulers on all sides, and a centre cross.

    docs/MEASURING.md explains how to read it.
    """
    canvas = label.canvas()
    draw = ImageDraw.Draw(canvas)
    left, top, right, bottom = label.printable_box()
    draw.rectangle((left, top, right - 1, bottom - 1), outline=0)
    middle_x, middle_y = canvas.width // 2, canvas.height // 2

    def tick(mm: int) -> int:
        return 24 if mm % 10 == 0 else 16 if mm % 5 == 0 else 8

    for mm in range(1, math.ceil(label.length_mm)):
        x = label.feed_dots(mm)
        draw.line((x, top, x, top + tick(mm)), fill=0)
        draw.line((x, bottom - 1, x, bottom - 1 - tick(mm)), fill=0)
    for mm in range(1, (canvas.height - 1) // DOTS_PER_MM + 1):
        y = mm * DOTS_PER_MM
        draw.line((left, y, left + tick(mm), y), fill=0)
        draw.line((right - 1, y, right - 1 - tick(mm), y), fill=0)
    draw.line((middle_x - 16, middle_y, middle_x + 16, middle_y), fill=0)
    draw.line((middle_x, middle_y - 16, middle_x, middle_y + 16), fill=0)
    if bottom - top >= 96:
        draw.fontmode = "1"
        font = load_font(None, 16)
        draw.text((left + 14, middle_y), "0", fill=0, font=font, anchor="lm")
        for mm in range(10, round(label.length_mm) - 4, 10):
            draw.text((label.feed_dots(mm), top + 30), str(mm), fill=0, font=font, anchor="mt")
    return canvas


def preview(
    canvas: Image.Image, label: Label, *, portrait: bool = False, scale: int = 3
) -> Image.Image:
    """The label as the reader sees it. Grey strips are out of reach of the print head."""
    result = Image.new("L", canvas.size, 190)
    box = label.printable_box(portrait)
    result.paste(canvas.crop(box), box[:2])
    return result.resize((canvas.width * scale, canvas.height * scale), Image.Resampling.NEAREST)
