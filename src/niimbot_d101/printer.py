"""Connection owner: handshake, queries, calibration and the print job sequence."""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass
from typing import Self

from .encode import BLOCK_ROWS, HEAD_DOTS, Block, Page, blocks
from .errors import (
    CoverOpenError,
    D101Error,
    LinkLostError,
    NoPaperError,
    RefusedError,
    UnsupportedPrinterError,
)
from .frame import Frame, FrameReader, build
from .transport import Transport

log = logging.getLogger(__name__)

CONNECT_REPLY, HW_INFO_LEN, MODEL_ID = 0x03, 10, 2560
LABEL_GAP, LABEL_TRANSPARENT = 1, 5
LABEL_TYPES = (LABEL_GAP, LABEL_TRANSPARENT)
DENSITIES = (1, 2, 3)

_ERROR_FRAME, _UNSUPPORTED = 0xDB, 0x00


@dataclass(frozen=True)
class Roll:
    """RFID data of the loaded roll (PROTOCOL.md section 5)."""

    barcode: str
    total: int
    used: int
    consumable_type: int

    @property
    def label_type(self) -> int | None:
        return self.consumable_type if self.consumable_type in LABEL_TYPES else None


@dataclass(frozen=True)
class Heartbeat:
    cover_closed: bool
    battery: int  # 0-4


@dataclass(frozen=True)
class PrintStatus:
    pages_done: int
    percent: int
    free_slots: int
    error: int


def parse_roll(data: bytes) -> Roll | None:
    if len(data) <= 1:
        return None  # no tag, or the cover is open
    try:
        pos = 8  # skip the tag UUID
        size = data[pos]
        barcode = data[pos + 1 : pos + 1 + size].decode("ascii", "replace")
        pos += 1 + size
        pos += 1 + data[pos]  # skip the batch serial
        tail = data[pos : pos + 5]
        return Roll(
            barcode, int.from_bytes(tail[0:2], "big"), int.from_bytes(tail[2:4], "big"), tail[4]
        )
    except IndexError:
        raise D101Error("the roll data from the printer is incomplete") from None


class Printer:
    """One session with one printer. Use it as a context manager."""

    def __init__(self, transport: Transport, *, force: bool = False, poll_interval: float = 0.1):
        self._transport = transport
        self._force = force
        self._poll = poll_interval
        self._reader = FrameReader()
        self._frames: deque[Frame] = deque()
        self.block_rows = BLOCK_ROWS
        self.buffer_packets = 1700

    def __enter__(self) -> Self:
        try:
            self.handshake()
        except BaseException:
            self._transport.close()
            raise
        return self

    def __exit__(self, *exc: object) -> None:
        self._transport.close()

    # Frame exchange

    def _send(self, raw: bytes) -> None:
        log.debug("TX %s", raw.hex())
        self._transport.write(raw)

    def _receive(self, timeout: float) -> Frame | None:
        deadline = time.monotonic() + timeout
        while not self._frames:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            self._frames.extend(self._reader.feed(self._transport.read(left)))
        frame = self._frames.popleft()
        log.debug("RX %s", frame.encode().hex())
        return frame

    def _wait(self, reply: int, timeout: float) -> Frame | None:
        """Next frame with this command. Late replies to older requests are skipped."""
        deadline = time.monotonic() + timeout
        while (frame := self._receive(max(deadline - time.monotonic(), 0))) is not None:
            if frame.cmd == reply:
                return frame
            if frame.cmd == _ERROR_FRAME:
                raise _printer_error(frame.data[0] if frame.data else 0)
            if frame.cmd == _UNSUPPORTED:
                raise RefusedError("the printer does not support this command")
            log.info("skipped frame %s", frame.encode().hex())
        return None

    def _request(
        self, cmd: int, data: bytes, reply: int, *, timeout: float = 5.0, prefix: bytes = b""
    ) -> bytes:
        self._send(prefix + build(cmd, data))
        frame = self._wait(reply, timeout)
        if frame is None:
            raise LinkLostError(f"the printer did not answer command 0x{cmd:02X}")
        return frame.data

    def _command(self, cmd: int, data: bytes, reply: int, what: str, timeout: float = 5.0) -> None:
        answer = self._request(cmd, data, reply, timeout=timeout)
        if not answer or answer[0] != 1:
            raise RefusedError(f"the printer refused: {what}")

    # Handshake and queries

    def handshake(self) -> None:
        connect = self._request(0xC1, b"\x01", 0xC2, prefix=b"\x03")
        model = int.from_bytes(self._request(0x40, b"\x08", 0x48), "big")
        hw = self._request(0xA5, b"\x01", 0xB5)
        wrong = []
        if connect != bytes([CONNECT_REPLY]):
            wrong.append(f"connect reply {connect.hex()} instead of {CONNECT_REPLY:02x}")
        if model != MODEL_ID:
            wrong.append(f"model id {model} instead of {MODEL_ID}")
        if len(hw) != HW_INFO_LEN:
            wrong.append(f"hardware info has {len(hw)} bytes instead of {HW_INFO_LEN}")
        if wrong and not self._force:
            raise UnsupportedPrinterError("untested printer: " + "; ".join(wrong))
        if len(hw) >= 6:
            self.buffer_packets = int.from_bytes(hw[2:4], "big") or self.buffer_packets
            self.block_rows = int.from_bytes(hw[4:6], "big") or self.block_rows

    def info(self) -> dict[str, str | int]:
        def get(key: int) -> bytes:
            return self._request(0x40, bytes([key]), 0x40 + key)

        software, hardware = get(0x09), get(0x0C)
        return {
            "model_id": int.from_bytes(get(0x08), "big"),
            "software": f"{software[0]}.{software[1]:02d}",
            "hardware": f"{hardware[0]}.{hardware[1]:02d}",
            "serial": get(0x0B).decode("ascii", "replace"),
            "battery": get(0x0A)[0],
            "auto_power_off_level": get(0x07)[0],
            "buffer_packets": self.buffer_packets,
            "block_rows": self.block_rows,
        }

    def heartbeat(self) -> Heartbeat:
        data = self._request(0xDC, b"\x01", 0xDD)
        if len(data) < 10:
            raise D101Error("the heartbeat reply is too short")
        return Heartbeat(cover_closed=data[8] == 1, battery=data[9])

    def roll(self) -> Roll | None:
        return parse_roll(self._request(0x1A, b"\x01", 0x1B))

    def calibrate(self, label_type: int) -> None:
        """Learn the label gaps. This feeds two to three blank labels."""
        _check(label_type in LABEL_TYPES, "the label type must be 1 (gap) or 5 (transparent)")
        self._command(0x8E, bytes([label_type]), 0x8F, "calibration", timeout=30)

    # Print job

    def print_page(
        self, page: Page, *, copies: int = 1, density: int = 2, label_type: int = LABEL_GAP
    ) -> None:
        _check(1 <= copies <= 0xFFFF, "the number of copies must be 1-65535")
        _check(density in DENSITIES, "the density must be 1, 2 or 3")
        _check(label_type in LABEL_TYPES, "the label type must be 1 (gap) or 5 (transparent)")
        _check(page.height < self.buffer_packets, "the label is too long for the printer buffer")
        count = copies.to_bytes(2, "big")
        size = page.height.to_bytes(2, "big") + HEAD_DOTS.to_bytes(2, "big") + count

        self._command(0x23, bytes([label_type]), 0x33, "label type")
        self._command(0x21, bytes([density]), 0x31, "density")
        try:
            self._command(0x01, count, 0x02, "start of the job")
            self._status()
            self._command(0x03, b"\x01", 0x04, "start of the page")
            self._command(0x13, size, 0x14, "page size")
            for index, block in enumerate(blocks(page, self.block_rows)):
                if index:
                    self._wait_for_space(len(block.packets))
                self._send_block(block)
            self._command(0xE3, b"\x01", 0xE4, "end of the page")
            self._wait_until_printed(copies)
        except LinkLostError:
            raise
        except BaseException:
            self._end_quietly()
            raise
        self._command(0xF3, b"\x01", 0xF4, "end of the job")

    def _status(self) -> PrintStatus:
        data = self._request(0xA3, b"\x01", 0xB3)
        if len(data) < 8:
            raise D101Error("the print status reply is too short")
        status = PrintStatus(
            int.from_bytes(data[0:2], "big"), data[2], int.from_bytes(data[4:6], "big"), data[6]
        )
        if status.error:
            raise RefusedError(f"the printer reports error code {status.error}")
        return status

    def _wait_for_space(self, packets: int) -> None:
        deadline = time.monotonic() + 30
        while self._status().free_slots <= packets:
            if time.monotonic() > deadline:
                raise D101Error("the printer buffer stays full")
            time.sleep(self._poll)

    def _send_block(self, block: Block) -> None:
        row = block.last_row.to_bytes(2, "big")
        for _ in range(11):  # first send plus up to 10 resends
            self._send(block.data)
            if self._block_accepted(row):
                return
            log.warning("the printer asked to resend the block that ends at row %d", block.last_row)
        raise D101Error("the printer keeps rejecting the image data")

    def _block_accepted(self, row: bytes) -> bool:
        """True for accepted, False for resend. Only the first D3 path ran on hardware."""
        frame = self._wait_ack(row, 5.0)
        for _ in range(50):
            if frame is not None and frame.data[2] == 1:
                return True
            if frame is not None and frame.data[2] == 2:
                return False
            log.warning("no block acknowledge yet, asking for it")
            time.sleep(self._poll)
            self._send(build(0x86, row + b"\x01"))
            frame = self._wait_ack(row, 0.5)
        raise LinkLostError("the printer did not acknowledge the image data")

    def _wait_ack(self, row: bytes, timeout: float) -> Frame | None:
        deadline = time.monotonic() + timeout
        while (frame := self._wait(0xD3, max(deadline - time.monotonic(), 0))) is not None:
            if len(frame.data) == 3 and frame.data[:2] == row:
                return frame
        return None

    def _wait_until_printed(self, copies: int) -> None:
        last, changed = None, time.monotonic()
        while (status := self._status()).pages_done < copies:
            if status != last:
                last, changed = status, time.monotonic()
            elif time.monotonic() - changed > 15:
                raise D101Error("the print job does not advance. Check the paper and the cover")
            time.sleep(self._poll)

    def _end_quietly(self) -> None:
        """Close a broken job so that the next one can start."""
        try:
            self._request(0xF3, b"\x01", 0xF4, timeout=2)
        except D101Error as exc:
            log.warning("could not end the failed job: %s", exc)


def _check(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _printer_error(code: int) -> RefusedError:
    if code == 1:
        return CoverOpenError("the cover is open. Close it and print again")
    if code == 2:
        return NoPaperError("the printer has no labels")
    return RefusedError(f"the printer reports error {code}")
