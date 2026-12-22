"""Command line: niimbot-d101."""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
from dataclasses import replace
from pathlib import Path

from PIL import Image

from . import __version__
from .config import Config
from .encode import Page
from .errors import D101Error
from .layout import render_layout
from .printer import DENSITIES, LABEL_GAP, LABEL_TRANSPARENT, LABEL_TYPES, Printer
from .records import Record, load_records, select
from .render import (
    DITHERS,
    DOTS_PER_MM,
    FITS,
    Label,
    cable_canvas,
    image_canvas,
    preview,
    test_pattern,
    text_canvas,
    to_page,
)
from .transport import RfcommTransport, paired_printers

_TYPE_NAMES = {"gap": LABEL_GAP, "transparent": LABEL_TRANSPARENT}


def _address(text: str) -> str:
    if not re.fullmatch(r"([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", text):
        raise argparse.ArgumentTypeError("a Bluetooth address looks like 00:11:22:33:44:55")
    return text.upper()


def _label(text: str) -> Label:
    try:
        return Label.parse(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="niimbot-d101", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--address", type=_address, help="Bluetooth address of the printer")
    parser.add_argument("--force", action="store_true", help="accept an untested printer")
    parser.add_argument("-v", "--verbose", action="store_true", help="log every frame")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("find", help="list the paired printers with their addresses")
    commands.add_parser("info", help="show model, firmware, serial number and battery")
    commands.add_parser("status", help="show the cover, the battery and the loaded roll")

    calibrate = commands.add_parser("calibrate", help="learn the label gaps (feeds 2-3 labels)")
    calibrate.add_argument("--type", choices=_TYPE_NAMES, help="default: what the roll reports")

    setup = commands.add_parser("config", help="show or change the saved settings")
    setup.add_argument("--set-address", type=_address, metavar="ADDRESS")
    setup.add_argument("--offset", type=float, nargs=2, metavar=("X", "Y"), help="in mm")
    setup.add_argument(
        "--roll-size", type=_label, metavar="WxL", help="remember this size for the loaded roll"
    )
    setup.add_argument(
        "--roll-scale", type=float, metavar="N", help="real length of one printed mm, like 1.02"
    )
    setup.add_argument(
        "--roll-edge", type=float, metavar="MM", help="strip at the top edge that is out of reach"
    )

    job = argparse.ArgumentParser(add_help=False)
    job.add_argument("--label", type=_label, metavar="WxL", help="label size in mm, like 25x50")
    job.add_argument("--copies", type=int, default=1)
    job.add_argument("--density", type=int, choices=DENSITIES, default=2)
    job.add_argument("--type", choices=_TYPE_NAMES, help="default: what the roll reports")
    job.add_argument("--offset", type=float, nargs=2, metavar=("X", "Y"), help="in mm")
    job.add_argument("--preview", type=Path, metavar="PNG", help="also save a picture of the label")
    job.add_argument("--dry-run", action="store_true", help="do not connect and do not print")
    turned = argparse.ArgumentParser(add_help=False)
    turned.add_argument("--portrait", action="store_true", help="text runs across the label")

    kinds = commands.add_parser("print", help="print a label").add_subparsers(
        dest="kind", required=True
    )
    text = kinds.add_parser("text", parents=[job, turned], help="one argument per line")
    text.add_argument("lines", nargs="+", metavar="LINE")
    text.add_argument("--font", help="font file or name")
    text.add_argument("--size", type=int, help="font size in dots (default: as large as possible)")
    text.add_argument("--align", choices=("left", "center", "right"), default="center")
    text.add_argument("--margin", type=float, default=1.0, help="in mm (default 1)")
    image = kinds.add_parser("image", parents=[job, turned], help="an image file")
    image.add_argument("file", type=Path)
    image.add_argument("--fit", choices=FITS, default="contain")
    image.add_argument("--dither", choices=DITHERS, default="atkinson")
    layout = kinds.add_parser("layout", parents=[job, turned], help="text, QR and images (TOML)")
    layout.add_argument("file", type=Path)
    layout.add_argument(
        "--data", type=Path, metavar="FILE", help="CSV or Excel file: one label per row, {column}"
    )
    layout.add_argument("--sheet", help="Excel sheet (default: the first)")
    layout.add_argument("--rows", help="only these data rows, like 3, 2-5 or 4-")
    layout.add_argument("--copies-column", metavar="NAME", help="column with the copies per row")
    cable = kinds.add_parser("cable", parents=[job], help="cable flag: two sides and a tail")
    cable.add_argument("front", help="text on both sides; \\n starts a new line")
    cable.add_argument("--back", help="other text for the second side")
    cable.add_argument("--tail", help="text on the tail, which is usually hidden")
    cable.add_argument("--flag", type=float, default=37.0, help="length of one side (default 37)")
    cable.add_argument("--font", help="font file or name")
    cable.add_argument("--size", type=int, help="font size in dots")
    kinds.add_parser("pattern", parents=[job], help="frame and rulers, to measure the offset")
    return parser


def _canvas(args: argparse.Namespace, label: Label, record: Record | None) -> Image.Image:
    if args.kind == "pattern":
        return test_pattern(label)
    if args.kind == "cable":
        front, back, tail = (
            text and text.replace("\\n", "\n") for text in (args.front, args.back, args.tail)
        )
        return cable_canvas(
            label, front, back, tail, flag_mm=args.flag, font=args.font, size=args.size
        )
    if args.kind == "layout":
        return render_layout(args.file, label, portrait=args.portrait, record=record)
    if args.kind == "image":
        with Image.open(args.file) as source:
            return image_canvas(
                label, source, portrait=args.portrait, fit=args.fit, method=args.dither
            )
    return text_canvas(
        label,
        "\n".join(args.lines),
        portrait=args.portrait,
        font=args.font,
        size=args.size,
        align=args.align,
        margin_mm=args.margin,
    )


def _connect(args: argparse.Namespace, address: str | None) -> Printer:
    if not address:
        raise ValueError(
            "no printer address. Run niimbot-d101 find, then save the address with "
            "config --set-address"
        )
    return Printer(RfcommTransport(address), force=args.force)


def _records(args: argparse.Namespace) -> list[tuple[int, Record | None, int]]:
    """Row number, values and copies for each label."""
    if args.copies < 1:
        raise ValueError("--copies must be at least 1")
    if not getattr(args, "data", None):
        if any(getattr(args, name, None) for name in ("rows", "sheet", "copies_column")):
            raise ValueError("--rows, --sheet and --copies-column need --data")
        return [(1, None, args.copies)]
    result = []
    for number, record in select(load_records(args.data, args.sheet), args.rows):
        copies = args.copies
        if args.copies_column:
            if args.copies_column not in record:
                raise ValueError(f"{args.data.name} has no column {args.copies_column!r}")
            text = record[args.copies_column]
            if not text.isdecimal():
                raise ValueError(f"row {number}: {text!r} is not a number of copies")
            copies = int(text)
        if copies:
            result.append((number, record, copies))
    if not result:
        raise ValueError("no labels to print: every row has 0 copies")
    return result


def _save_preview(path: Path, canvases: list[Image.Image], label: Label, portrait: bool) -> None:
    """One picture. Many labels go below each other, at most 50."""
    pictures = [preview(canvas, label, portrait=portrait) for canvas in canvases[:50]]
    gap = 12
    height = sum(picture.height + gap for picture in pictures) - gap
    sheet = Image.new("L", (pictures[0].width, height), 90)
    top = 0
    for picture in pictures:
        sheet.paste(picture, (0, top))
        top += picture.height + gap
    sheet.save(path)


def _print(args: argparse.Namespace, config: Config, address: str | None) -> None:
    portrait = getattr(args, "portrait", False)
    offset = tuple(args.offset) if args.offset else config.offsets.get(address or "", (0.0, 0.0))
    records = _records(args)
    total = sum(copies for _, _, copies in records)

    def prepare(label: Label) -> list[Page]:
        label = config.known(label)
        canvases = []
        for number, record, _ in records:
            try:
                canvases.append(_canvas(args, label, record))
            except ValueError as exc:
                raise ValueError(f"row {number}: {exc}" if record else str(exc)) from exc
        if args.preview:
            _save_preview(args.preview, canvases, label, portrait)
        return [to_page(canvas, label, portrait=portrait, offset_mm=offset) for canvas in canvases]

    if args.dry_run:
        if not args.label:
            raise ValueError("--dry-run does not read the roll: give the size with --label")
        pages = prepare(args.label)
        print(f"{total} label(s) of {args.label} mm, {pages[0].height} rows each, nothing sent")
        return
    # Render before the connection when the size is known, so that mistakes show at once.
    pages = prepare(args.label) if args.label else None
    with _connect(args, address) as printer:
        roll = printer.roll()
        if pages is None:
            label = config.rolls.get(roll.barcode) if roll else None
            if label is None:
                raise ValueError(
                    "the size of this roll is not known. Use --label WxL, or save it once with "
                    "config --roll-size WxL"
                )
            pages = prepare(label)
        label_type = _TYPE_NAMES[args.type] if args.type else (roll and roll.label_type)
        for page, (number, record, copies) in zip(pages, records):
            try:
                printer.print_page(
                    page, copies=copies, density=args.density, label_type=label_type or LABEL_GAP
                )
            except D101Error as exc:
                if record is None:
                    raise
                raise D101Error(
                    f"stopped at row {number}: {exc}. Look at the last label, then continue with "
                    f"--rows {number}-"
                ) from exc
            if record is not None:
                print(f"row {number}: {copies} label(s)", flush=True)
    print(f"printed {total} label(s)")


def _config(args: argparse.Namespace, config: Config, address: str | None) -> None:
    if args.set_address:
        config.address = address = args.set_address
    if args.offset:
        if not address:
            raise ValueError("an offset belongs to a printer: set its address first")
        config.offsets[address] = tuple(args.offset)
    changes = {"scale": args.roll_scale, "edge_mm": args.roll_edge}
    changes = {name: value for name, value in changes.items() if value is not None}
    if args.roll_size or changes:
        with _connect(args, address) as printer:
            roll = printer.roll()
        if roll is None:
            raise ValueError("no roll with an RFID tag found. Close the cover, or use --label")
        label = args.roll_size or config.rolls.get(roll.barcode)
        if label is None:
            raise ValueError("the size of this roll is not known: add --roll-size WxL")
        config.rolls[roll.barcode] = replace(label, **changes)
    if args.set_address or args.offset or args.roll_size or changes:
        config.save()
    print(f"settings: {config.path}")
    print(f"address:  {config.address or 'not set'}")
    for printer_address, (x, y) in config.offsets.items():
        print(f"offset:   {printer_address} x={x:g} mm y={y:g} mm")
    for barcode, label in config.rolls.items():
        edge = label.edge_dots() / DOTS_PER_MM
        print(f"roll:     {barcode} is {label} mm, scale {label.scale:g}, edge {edge:g} mm")


def _find() -> None:
    printers = paired_printers()
    if not printers:
        raise ValueError("no paired D101 found. Pair it first (see README.md)")
    for address, name in printers:
        print(f"{address}  {name}")
    print(f"To save it: niimbot-d101 config --set-address {printers[0][0]}")


def _status(args: argparse.Namespace, config: Config, address: str | None) -> None:
    with _connect(args, address) as printer:
        beat, roll = printer.heartbeat(), printer.roll()
    print(f"cover:   {'closed' if beat.cover_closed else 'open'}")
    print(f"battery: {beat.battery}/4")
    if roll is None:
        print("roll:    no RFID tag found")
        return
    names = {number: name for name, number in _TYPE_NAMES.items()}
    print(f"roll:    {roll.barcode}, {names.get(roll.consumable_type, roll.consumable_type)}")
    print(f"labels:  {roll.used} of {roll.total} used")
    print(f"size:    {config.rolls.get(roll.barcode, 'not known, see config --roll-size')}")


def _calibrate(args: argparse.Namespace, address: str | None) -> None:
    with _connect(args, address) as printer:
        roll = None if args.type else printer.roll()
        label_type = _TYPE_NAMES[args.type] if args.type else (roll and roll.label_type)
        if label_type not in LABEL_TYPES:
            raise ValueError("the roll does not report its type: use --type gap or transparent")
        printer.calibrate(label_type)
    print("calibration done")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING, format="%(message)s"
    )
    logging.getLogger("PIL").setLevel(logging.WARNING)
    try:
        config = Config.load()
        address = args.address or os.environ.get("NIIMBOT_D101_ADDRESS") or config.address
        if args.command == "find":
            _find()
        elif args.command == "info":
            with _connect(args, address) as printer:
                for key, value in printer.info().items():
                    print(f"{key.replace('_', ' ')}: {value}")
        elif args.command == "status":
            _status(args, config, address)
        elif args.command == "calibrate":
            _calibrate(args, address)
        elif args.command == "config":
            _config(args, config, address)
        else:
            _print(args, config, address)
    except (D101Error, ValueError, OSError) as exc:
        print(f"niimbot-d101: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
