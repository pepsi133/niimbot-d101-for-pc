"""Errors that a user can act on."""


class D101Error(Exception):
    """Base class. The message is meant for the user."""


class PrinterOffError(D101Error):
    """No answer on Bluetooth: switched off, out of range, or held by another host."""


class NotPairedError(D101Error):
    """The operating system refused the link because the pairing is missing or stale."""


class LinkLostError(D101Error):
    """The connection broke, or a reply did not arrive in time."""


class UnsupportedPrinterError(D101Error):
    """The handshake does not match the tested printer (docs/PROTOCOL.md section 3)."""


class RefusedError(D101Error):
    """The printer answered, but refused the command."""


class CoverOpenError(RefusedError):
    pass


class NoPaperError(RefusedError):
    pass
