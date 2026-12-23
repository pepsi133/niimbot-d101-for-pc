"""Byte transports. Tests use their own class with the same three methods."""

from __future__ import annotations

import errno
import re
import shutil
import socket
import subprocess
import sys
import time
from typing import Protocol

from .errors import D101Error, LinkLostError, NotPairedError, PrinterOffError

RFCOMM_CHANNEL = 1
CONNECT_ATTEMPTS = 3

# Linux errno values and their Winsock counterparts.
_OFF = {errno.EHOSTDOWN, errno.EHOSTUNREACH, errno.ETIMEDOUT, 10060, 10064, 10065}
_BUSY = {errno.EBUSY, errno.ECONNREFUSED, 10061}
_RETRY = {errno.EHOSTDOWN, errno.EHOSTUNREACH, 10064, 10065} | _BUSY
# ELOOP came back once from a stale pairing (docs/PROTOCOL.md section 9).
_UNPAIRED = {errno.EACCES, errno.EPERM, errno.ELOOP, 10013}
_NO_BLUETOOTH = {errno.EAFNOSUPPORT, errno.ENETDOWN, 10047, 10050}


class Transport(Protocol):
    def write(self, data: bytes) -> None: ...

    def read(self, timeout: float) -> bytes:
        """Return the next bytes, or b"" if none arrive in time."""

    def close(self) -> None: ...


class RfcommTransport:
    """Bluetooth Classic socket. The same code runs on Linux and Windows."""

    def __init__(self, address: str, timeout: float = 15.0) -> None:
        if not hasattr(socket, "AF_BLUETOOTH"):
            raise D101Error("this Python build has no Bluetooth socket support")
        self.address = address
        for attempt in range(CONNECT_ATTEMPTS):
            try:
                self._sock = socket.socket(
                    socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM
                )
            except OSError as exc:
                raise _connect_error(exc) from exc
            self._sock.settimeout(timeout)
            try:
                self._sock.connect((address, RFCOMM_CHANNEL))
                return
            except OSError as exc:
                self._sock.close()
                # A printer that is on can miss the first call.
                if exc.errno not in _RETRY or attempt == CONNECT_ATTEMPTS - 1:
                    raise _connect_error(exc) from exc
            time.sleep(1)

    def write(self, data: bytes) -> None:
        self._sock.settimeout(10)
        try:
            self._sock.sendall(data)
        except OSError as exc:
            raise LinkLostError(f"the Bluetooth link broke while sending: {exc}") from exc

    def read(self, timeout: float) -> bytes:
        self._sock.settimeout(max(timeout, 0.001))
        try:
            data = self._sock.recv(1024)
        except TimeoutError:
            return b""
        except OSError as exc:
            raise LinkLostError(f"the Bluetooth link broke while reading: {exc}") from exc
        if not data:
            raise LinkLostError("the printer closed the Bluetooth link")
        return data

    def close(self) -> None:
        self._sock.close()
        # Windows ends the link a moment later. A new connection within 0.5 s is accepted, and then
        # breaks together with the old link.
        if sys.platform == "win32":
            time.sleep(1)
        # BlueZ can keep the link up after the socket closes, which locks out other hosts.
        if sys.platform == "linux" and (tool := shutil.which("bluetoothctl")):
            try:
                subprocess.run(
                    [tool, "disconnect", self.address],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass


def paired_printers() -> list[tuple[str, str]]:
    """(address, name) of each D101 that is paired with this computer."""
    devices = _paired_windows() if sys.platform == "win32" else _paired_bluez()
    return [(address, name) for address, name in devices if name.startswith("D101")]


def _paired_bluez() -> list[tuple[str, str]]:
    tool = shutil.which("bluetoothctl")
    if not tool:
        raise D101Error("bluetoothctl is not installed. It is part of the package bluez")
    try:
        output = subprocess.run(
            [tool, "devices", "Paired"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        ).stdout
    except subprocess.TimeoutExpired:
        raise D101Error("the Bluetooth service does not answer. Is it running?") from None
    return re.findall(r"^Device ([0-9A-F:]{17}) (.+)$", output, re.MULTILINE)


def _paired_windows() -> list[tuple[str, str]]:
    import winreg

    result = []
    path = r"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as devices:
            for index in range(winreg.QueryInfoKey(devices)[0]):
                key = winreg.EnumKey(devices, index)
                try:
                    with winreg.OpenKey(devices, key) as device:
                        name = winreg.QueryValueEx(device, "Name")[0]
                except OSError:
                    continue  # a device without a name
                address = ":".join(key[i : i + 2] for i in range(0, 12, 2)).upper()
                result.append((address, name.rstrip(b"\0").decode("utf-8", "replace")))
    except OSError:
        pass  # no Bluetooth device was ever paired
    return result


def _connect_error(exc: OSError) -> D101Error:
    if exc.errno in _NO_BLUETOOTH:
        return D101Error(
            "this system has no Bluetooth, or it is switched off. Containers and WSL have none: "
            "use the host system"
        )
    if isinstance(exc, TimeoutError) or exc.errno in _OFF:
        return PrinterOffError(
            "the printer does not answer. Make sure that it is on and in range, and that the "
            "phone app or another computer is not connected to it"
        )
    if exc.errno in _UNPAIRED:
        return NotPairedError(
            "the printer is not paired with this computer, or the pairing is stale. "
            "Pair it again (see README.md)"
        )
    if exc.errno in _BUSY:
        return PrinterOffError("the Bluetooth link is busy. Try again in a few seconds")
    return D101Error(f"cannot connect to the printer: {exc}")
