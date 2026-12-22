import errno
from types import SimpleNamespace

import pytest

from niimbot_d101 import transport
from niimbot_d101.errors import NotPairedError, PrinterOffError


@pytest.fixture
def connect(monkeypatch):
    """Sockets that fail with these errors, one per attempt, and then connect."""
    monkeypatch.setattr(transport.time, "sleep", lambda seconds: None)
    for name in ("AF_BLUETOOTH", "BTPROTO_RFCOMM"):
        monkeypatch.setattr(transport.socket, name, 1, raising=False)

    def run(*errors):
        left, calls = list(errors), []

        class Socket:
            def __init__(self, *args):
                pass

            def settimeout(self, seconds):
                pass

            def close(self):
                pass

            def connect(self, target):
                calls.append(target)
                if left:
                    raise OSError(left.pop(0), "failed")

        monkeypatch.setattr(transport.socket, "socket", Socket)
        try:
            return transport.RfcommTransport("00:11:22:33:44:55")
        finally:
            run.calls = len(calls)

    return run


def test_a_missed_first_call_is_tried_again(connect):
    connect(errno.EHOSTDOWN)
    assert connect.calls == 2


def test_a_printer_that_never_answers(connect):
    with pytest.raises(PrinterOffError, match="Make sure that it is on"):
        connect(*[errno.EHOSTDOWN] * 5)
    assert connect.calls == 3


def test_a_missing_pairing_is_not_tried_again(connect):
    with pytest.raises(NotPairedError):
        connect(errno.EACCES)
    assert connect.calls == 1


def test_windows_waits_until_the_link_is_gone(connect, monkeypatch):
    waits = []
    link = connect()
    monkeypatch.setattr(transport.sys, "platform", "win32")
    monkeypatch.setattr(transport.time, "sleep", waits.append)
    link.close()
    assert waits == [1]


def test_paired_printers_on_linux(monkeypatch):
    output = "Device 00:11:22:33:44:55 D101-TEST\nDevice 00:11:22:33:44:66 Some mouse\n"
    monkeypatch.setattr(transport.sys, "platform", "linux")
    monkeypatch.setattr(transport.shutil, "which", lambda name: name)
    monkeypatch.setattr(
        transport.subprocess, "run", lambda *args, **kw: SimpleNamespace(stdout=output)
    )
    assert transport.paired_printers() == [("00:11:22:33:44:55", "D101-TEST")]
