"""Printing from your own scripts.

from niimbot_d101 import LabelPrinter

with LabelPrinter() as printer:
    for number in range(1, 21):
        printer.print_text(f"Box {number}")
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Self

from PIL import Image

from .config import Config
from .layout import render_layout
from .printer import LABEL_GAP, Printer, Roll
from .render import Label, cable_canvas, image_canvas, text_canvas, to_page
from .transport import RfcommTransport, Transport


class LabelPrinter:
    """One connection for many labels. Uses the settings that the command line saved.

    label is a size like "25x50" (width x length in mm). Without it, the size saved for the
    loaded roll is used. Every print method returns after the printer has finished the label.
    """

    def __init__(
        self,
        address: str | None = None,
        label: str | Label | None = None,
        *,
        density: int = 2,
        portrait: bool = False,
        transport: Transport | None = None,
    ) -> None:
        self._config = Config.load()
        self._address = address or os.environ.get("NIIMBOT_D101_ADDRESS") or self._config.address
        self._label = self._config.known(Label.parse(label)) if isinstance(label, str) else label
        self._transport = transport
        self.density = density
        self.portrait = portrait
        self.roll: Roll | None = None

    def __enter__(self) -> Self:
        if self._transport is None:
            if not self._address:
                raise ValueError("no printer address: pass one, or save it with the command line")
            self._transport = RfcommTransport(self._address)
        self._printer = Printer(self._transport)
        self._printer.__enter__()
        try:
            self.roll = self._printer.roll()
            if self._label is None and self.roll:
                self._label = self._config.rolls.get(self.roll.barcode)
            if self._label is None:
                raise ValueError("the size of this roll is not known: pass label='25x50'")
        except BaseException:
            self._printer.__exit__()
            raise
        return self

    def __exit__(self, *exc: object) -> None:
        self._printer.__exit__(*exc)

    @property
    def label(self) -> Label:
        """Size of the loaded label. label.canvas() gives an empty Pillow image to draw on."""
        if self._label is None:
            raise ValueError("the label size is known only after the connection")
        return self._label

    def print_text(self, text: str, *, copies: int = 1, **options) -> None:
        """Text as large as possible. Options: font, size, align, margin_mm."""
        self.print_canvas(
            text_canvas(self.label, text, portrait=self.portrait, **options), copies=copies
        )

    def print_image(self, image: Image.Image | str | Path, *, copies: int = 1, **options) -> None:
        """A Pillow image or an image file, scaled to the label. Options: fit, method."""
        if not isinstance(image, Image.Image):
            with Image.open(image) as source:
                source.load()
                image = source
        self.print_canvas(
            image_canvas(self.label, image, portrait=self.portrait, **options), copies=copies
        )

    def print_cable(
        self,
        front: str,
        back: str | None = None,
        tail: str | None = None,
        *,
        copies: int = 1,
        **options,
    ) -> None:
        """A cable flag with text on both sides. Options: flag_mm, font, size, margin_mm."""
        canvas = cable_canvas(self.label, front, back, tail, **options)
        self.print_canvas(canvas, copies=copies)

    def print_layout(
        self, path: str | Path, values: dict[str, object] | None = None, *, copies: int = 1
    ) -> None:
        """A TOML layout. values fill the {name} places."""
        record = None if values is None else {name: str(value) for name, value in values.items()}
        canvas = render_layout(Path(path), self.label, portrait=self.portrait, record=record)
        self.print_canvas(canvas, copies=copies)

    def print_canvas(self, canvas: Image.Image, *, copies: int = 1) -> None:
        """A label that you drew yourself on label.canvas(). Dark pixels print black."""
        if canvas.size != self.label.canvas(self.portrait).size:
            raise ValueError("the canvas does not have the size of label.canvas()")
        offset = self._config.offsets.get(self._address or "", (0.0, 0.0))
        page = to_page(canvas.convert("L"), self.label, portrait=self.portrait, offset_mm=offset)
        label_type = (self.roll and self.roll.label_type) or LABEL_GAP
        self._printer.print_page(page, copies=copies, density=self.density, label_type=label_type)
