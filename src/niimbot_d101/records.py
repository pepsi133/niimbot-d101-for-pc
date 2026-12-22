"""Rows of a spreadsheet for printing many labels: CSV or Excel, first row is the header."""

from __future__ import annotations

import csv
import datetime
import re
from pathlib import Path

Record = dict[str, str]


def load_records(path: Path, sheet: str | None = None) -> list[Record]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        rows = _excel_rows(path, sheet)
    else:
        rows = _csv_rows(path)
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    if len(rows) < 2:
        raise ValueError(f"{path.name} needs a header row and at least one data row")
    header = [cell.strip() for cell in rows[0]]
    names = [name for name in header if name]
    if len(set(names)) != len(names):
        raise ValueError(f"{path.name} has two columns with the same name")
    result = []
    for row in rows[1:]:
        cells = row + [""] * (len(header) - len(row))
        result.append({name: cell.strip() for name, cell in zip(header, cells) if name})
    return result


def _csv_rows(path: Path) -> list[list[str]]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(
            f"{path.name} is not UTF-8. In Excel, save it as 'CSV UTF-8', or use the .xlsx file"
        ) from None
    first = text.split("\n", 1)[0]
    delimiter = max(",;\t", key=first.count)  # Excel writes ; in many languages
    return list(csv.reader(text.splitlines(keepends=True), delimiter=delimiter))


def _excel_rows(path: Path, sheet: str | None) -> list[list[str]]:
    try:
        import openpyxl
    except ImportError:
        raise ValueError(
            "Excel files need the extra package: pip install 'niimbot-d101[excel]'"
        ) from None
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet and sheet not in book.sheetnames:
            raise ValueError(f"{path.name} has no sheet {sheet!r}: {', '.join(book.sheetnames)}")
        source = book[sheet] if sheet else book.worksheets[0]
        return [[_cell(value) for value in row] for row in source.iter_rows(values_only=True)]
    finally:
        book.close()


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, datetime.datetime):
        return str(value.date()) if value.time() == datetime.time() else f"{value:%Y-%m-%d %H:%M}"
    return str(value)


def fill(template: str, record: Record) -> str:
    """Replace {column} with the value of the row. {{ and }} give plain braces."""

    def value(match: re.Match[str]) -> str:
        if match[0] in ("{{", "}}"):
            return match[0][0]
        name = match[1].strip()
        if name not in record:
            raise ValueError(f"no column {name!r}. The columns are: {', '.join(record)}")
        return record[name]

    return re.sub(r"\{\{|\}\}|\{([^{}]*)\}", value, template)


def select(records: list[Record], rows: str | None) -> list[tuple[int, Record]]:
    """Numbered records, the first data row is 1. rows is like 3, 2-5 or 4-."""
    numbered = list(enumerate(records, 1))
    if rows is None:
        return numbered
    match = re.fullmatch(r"(\d+)(-(\d*))?", rows)
    if not match:
        raise ValueError("--rows looks like 3, 2-5 or 4-")
    first = int(match[1])
    last = first if match[2] is None else int(match[3]) if match[3] else len(records)
    chosen = numbered[max(first - 1, 0) : last]
    if first < 1 or not chosen:
        raise ValueError(f"--rows {rows} selects nothing. The file has {len(records)} data rows")
    return chosen
