from pathlib import Path

import pytest
from fake_printer import FakePrinter

from niimbot_d101 import cli
from niimbot_d101.encode import Page

FIXTURES = Path(__file__).parent / "fixtures"


def load_pbm(name: str) -> Page:
    magic, size, data = (FIXTURES / name).read_bytes().split(b"\n", 2)
    assert magic == b"P4" and size.split()[0] == b"192"
    page = Page.from_bytes(data)
    assert page.height == int(size.split()[1])
    return page


def load_tsv(name: str) -> list[tuple[str, bytes]]:
    """(direction, frame) per line."""
    result = []
    for line in (FIXTURES / name).read_text().splitlines():
        if line and not line.startswith("#"):
            cells = line.split("\t")
            result.append(("TX" if "TX" in cells else "RX", bytes.fromhex(cells[-1])))
    return result


def load_hex(name: str) -> list[bytes]:
    return [bytes.fromhex(line) for line in (FIXTURES / name).read_text().split()]


@pytest.fixture
def job_frames():
    """The recorded job without the connect request, which has an extra leading byte."""
    return load_tsv("three_copies_control.tsv")[2:]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.delenv("NIIMBOT_D101_ADDRESS", raising=False)
    return tmp_path


@pytest.fixture
def printer(monkeypatch):
    fake = FakePrinter()
    monkeypatch.setattr(cli, "RfcommTransport", lambda address: fake)
    return fake
