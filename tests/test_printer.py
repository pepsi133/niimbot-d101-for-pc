import pytest
from conftest import load_hex, load_pbm
from fake_printer import ROW_CMDS, FakePrinter

from niimbot_d101.encode import Page
from niimbot_d101.errors import (
    CoverOpenError,
    D101Error,
    LinkLostError,
    RefusedError,
    UnsupportedPrinterError,
)
from niimbot_d101.frame import FrameReader, build
from niimbot_d101.printer import Printer, parse_roll

BLANK = Page((bytes(24),) * 400)


class Replay:
    """Plays a recording: every write must match, replies come at their recorded place."""

    def __init__(self, frames, skip_rows=False):
        self.frames, self.skip_rows, self.reader = list(frames), skip_rows, FrameReader()

    def write(self, data):
        for frame in self.reader.feed(data):
            if self.skip_rows and frame.cmd in ROW_CMDS:
                continue
            assert self.frames.pop(0) == ("TX", frame.encode())

    def read(self, timeout):
        if self.frames and self.frames[0][0] == "RX":
            return self.frames.pop(0)[1]
        return b""

    def close(self):
        pass


@pytest.fixture
def fake():
    return FakePrinter()


@pytest.fixture
def clock(monkeypatch):
    """Virtual time: each look at the clock takes 10 ms, a sleep takes no real time."""
    now = [0.0]

    def monotonic():
        now[0] += 0.01
        return now[0]

    monkeypatch.setattr("niimbot_d101.printer.time.monotonic", monotonic)
    monkeypatch.setattr("niimbot_d101.printer.time.sleep", lambda s: now.__setitem__(0, now[0] + s))


def test_three_copy_job_matches_the_recording(job_frames, clock):
    replay = Replay(job_frames, skip_rows=True)
    Printer(replay).print_page(BLANK, copies=3)
    assert replay.frames == []


def test_a_whole_job_matches_the_worked_example(fake, clock, monkeypatch):
    sent = []
    write = fake.write
    monkeypatch.setattr(fake, "write", lambda data: (sent.append(data), write(data)))
    Printer(fake).print_page(load_pbm("worked_example_192x8.pbm"))
    assert b"".join(sent) == b"".join(load_hex("worked_example_192x8_tx.hex"))


def test_handshake_accepts_the_tested_printer(fake, clock):
    with Printer(fake) as printer:
        assert (printer.buffer_packets, printer.block_rows) == (1700, 200)
    assert fake.closed


@pytest.mark.parametrize("field, value", [("connect_reply", b"\x02"), ("hw_info", bytes(13))])
def test_handshake_refuses_another_printer_unless_forced(fake, clock, field, value):
    setattr(fake, field, value)
    with pytest.raises(UnsupportedPrinterError):
        Printer(fake).__enter__()
    assert fake.closed
    Printer(fake, force=True).handshake()


def test_open_cover_is_reported_and_the_job_is_closed(fake, clock):
    fake.cover_open = True
    with pytest.raises(CoverOpenError):
        Printer(fake).print_page(BLANK)
    assert fake.sent[-1] == 0xF3


def test_block_is_sent_again_on_request(fake, clock):
    fake.acks = [2, 1, 1]
    Printer(fake).print_page(BLANK)
    assert fake.sent.count(0x84) == 3


def test_missing_acknowledge_is_polled(fake, clock):
    fake.acks = [None]
    Printer(fake).print_page(BLANK)
    assert 0x86 in fake.sent


def test_stuck_job_times_out_and_is_closed(fake, clock):
    fake.stuck = True
    with pytest.raises(D101Error, match="does not advance"):
        Printer(fake).print_page(BLANK)
    assert fake.sent[-1] == 0xF3


def test_silent_printer(clock):
    with pytest.raises(LinkLostError):
        Printer(Replay([("TX", build(0xDC, b"\x01"))])).heartbeat()


def test_unsupported_command(clock):
    replay = Replay([("TX", build(0x1A, b"\x01")), ("RX", build(0x00, b"\x01"))])
    with pytest.raises(RefusedError, match="not support"):
        Printer(replay).roll()


@pytest.mark.parametrize("bad", [{"copies": 0}, {"density": 4}, {"label_type": 2}])
def test_bad_job_settings_send_nothing(fake, bad):
    with pytest.raises(ValueError):
        Printer(fake).print_page(BLANK, **bad)
    assert fake.sent == []


def test_parse_roll():
    data = bytes(8) + b"\x0d1234567890123" + b"\x10" + b"S" * 16 + bytes.fromhex("00fc000905")
    assert len(data) == 0x2C
    roll = parse_roll(data)
    assert (roll.barcode, roll.total, roll.used, roll.label_type) == ("1234567890123", 252, 9, 5)
    assert parse_roll(b"\x00") is None
    with pytest.raises(D101Error):
        parse_roll(data[:-1])
