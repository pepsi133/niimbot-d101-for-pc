"""1-bit page to row packets (docs/PROTOCOL.md sections 6 and 7). Pure functions."""

from __future__ import annotations

from dataclasses import dataclass

from .frame import build

HEAD_DOTS = 192
ROW_BYTES = HEAD_DOTS // 8
BLOCK_ROWS = 200
MAX_REPEAT = 255
MAX_INDEXED_DOTS = 5

CMD_BLANK, CMD_INDEXED, CMD_BITMAP = 0x84, 0x83, 0x85


@dataclass(frozen=True)
class Page:
    """Rows in feed order, 24 bytes each. MSB of byte 0 is column 0, 1 is black."""

    rows: tuple[bytes, ...]

    def __post_init__(self) -> None:
        if not 1 <= len(self.rows) <= 0xFFFF:
            raise ValueError(f"page height {len(self.rows)} is outside 1-65535 rows")
        if any(len(row) != ROW_BYTES for row in self.rows):
            raise ValueError(f"every row must be {ROW_BYTES} bytes ({HEAD_DOTS} dots)")

    @classmethod
    def from_bytes(cls, data: bytes) -> Page:
        if len(data) % ROW_BYTES:
            raise ValueError(f"page data is not a multiple of {ROW_BYTES} bytes")
        return cls(tuple(data[i : i + ROW_BYTES] for i in range(0, len(data), ROW_BYTES)))

    @property
    def height(self) -> int:
        return len(self.rows)


@dataclass(frozen=True)
class Block:
    """Packets that go out in one write. The printer acknowledges last_row with D3."""

    last_row: int
    packets: tuple[bytes, ...]

    @property
    def data(self) -> bytes:
        return b"".join(self.packets)


def row_packet(first_row: int, repeat: int, row: bytes) -> bytes:
    where = first_row.to_bytes(2, "big")
    bits = int.from_bytes(row, "big")
    dots = bits.bit_count()
    if dots == 0:
        return build(CMD_BLANK, where + bytes([repeat]))
    third = ROW_BYTES // 3
    counts = bytes(
        int.from_bytes(row[i : i + third], "big").bit_count() for i in range(0, ROW_BYTES, third)
    )
    head = where + counts + bytes([repeat])
    if dots <= MAX_INDEXED_DOTS:
        columns = [x for x in range(HEAD_DOTS) if bits >> (HEAD_DOTS - 1 - x) & 1]
        return build(CMD_INDEXED, head + b"".join(x.to_bytes(2, "big") for x in columns))
    return build(CMD_BITMAP, head + row)


def blocks(page: Page, block_rows: int = BLOCK_ROWS) -> list[Block]:
    """Join identical rows into runs. A run never crosses a block boundary."""
    if block_rows < 1:
        raise ValueError("block_rows must be at least 1")
    result = []
    for start in range(0, page.height, block_rows):
        end = min(start + block_rows, page.height)
        packets = []
        row = start
        while row < end:
            run = 1
            while row + run < end and run < MAX_REPEAT and page.rows[row + run] == page.rows[row]:
                run += 1
            packets.append(row_packet(row, run, page.rows[row]))
            row += run
        result.append(Block(end - 1, tuple(packets)))
    return result
