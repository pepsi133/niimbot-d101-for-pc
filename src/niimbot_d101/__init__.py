"""Print on a NIIMBOT D101 label printer over Bluetooth Classic."""

from .api import LabelPrinter
from .errors import CoverOpenError, D101Error, NoPaperError, NotPairedError, PrinterOffError
from .render import Label

__version__ = "0.1.0.dev0"

__all__ = [
    "CoverOpenError",
    "D101Error",
    "Label",
    "LabelPrinter",
    "NoPaperError",
    "NotPairedError",
    "PrinterOffError",
]
