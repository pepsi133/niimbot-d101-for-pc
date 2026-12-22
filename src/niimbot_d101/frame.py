"""Frames: 55 55 CMD LEN DATA[LEN] CHK AA AA (docs/PROTOCOL.md section 2)."""

from __future__ import annotations

from dataclasses import dataclass

HEAD = b"\x55\x55"
TAIL = b"\xaa\xaa"
OVERHEAD = 7  # head, cmd, len, checksum, tail


@dataclass(frozen=True)
class Frame:
    cmd: int
    data: bytes

    def encode(self) -> bytes:
        return build(self.cmd, self.data)


def checksum(cmd: int, data: bytes) -> int:
    x = cmd ^ len(data)
    for b in data:
        x ^= b
    return x


def build(cmd: int, data: bytes) -> bytes:
    data = bytes(data)
    if not 0 <= cmd <= 0xFF:
        raise ValueError(f"command {cmd} does not fit in one byte")
    if len(data) > 0xFF:
        raise ValueError(f"{len(data)} data bytes do not fit in one frame")
    return HEAD + bytes([cmd, len(data)]) + data + bytes([checksum(cmd, data)]) + TAIL


class FrameReader:
    """Reassemble frames from a byte stream that splits and joins them freely."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self.dropped = 0  # bytes skipped as noise or as part of a damaged frame

    def feed(self, chunk: bytes) -> list[Frame]:
        self._buf += chunk
        frames = []
        while (frame := self._next()) is not None:
            frames.append(frame)
        return frames

    def _drop(self, count: int) -> None:
        del self._buf[:count]
        self.dropped += count

    def _next(self) -> Frame | None:
        while True:
            start = self._buf.find(HEAD)
            if start < 0:
                # Keep a last 0x55: it can be the first half of a header.
                keep = 1 if self._buf.endswith(b"\x55") else 0
                self._drop(len(self._buf) - keep)
                return None
            self._drop(start)
            if len(self._buf) < 4:
                return None
            if self._buf[2] == HEAD[0]:
                self._drop(1)  # stray 0x55 before a header; 0x55 is not a command
                continue
            size = self._buf[3] + OVERHEAD
            if len(self._buf) < size:
                return None
            cmd, data = self._buf[2], bytes(self._buf[4 : size - 3])
            if self._buf[size - 2 : size] == TAIL and self._buf[size - 3] == checksum(cmd, data):
                del self._buf[:size]
                return Frame(cmd, data)
            self._drop(1)  # not a frame: look for the next header
