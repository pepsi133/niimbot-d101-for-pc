"""Per-user settings: the default printer, a print offset per printer, and per roll type its size,
length scale and edge."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

from .render import Label


def default_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "niimbot-d101" / "config.json"


def _roll(value: str | dict) -> Label:
    if isinstance(value, str):
        return Label.parse(value)
    label = Label.parse(value["size"])
    return replace(label, scale=float(value.get("scale", 1)), edge_mm=value.get("edge_mm"))


@dataclass
class Config:
    path: Path
    address: str | None = None
    offsets: dict[str, tuple[float, float]] = field(default_factory=dict)  # by address
    rolls: dict[str, Label] = field(default_factory=dict)  # by RFID barcode

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        path = path or default_path()
        if not path.exists():
            return cls(path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return cls(
                path,
                raw.get("address"),
                {k: (float(x), float(y)) for k, (x, y) in raw.get("offsets_mm", {}).items()},
                {k: _roll(v) for k, v in raw.get("rolls", {}).items()},
            )
        except (ValueError, TypeError, AttributeError, KeyError) as exc:
            raise ValueError(f"cannot read the settings in {path}: {exc}") from exc

    def known(self, label: Label) -> Label:
        """The same size with the scale and edge that were saved for it, if there are any."""
        for saved in self.rolls.values():
            if str(saved) == str(label):
                return saved
        return label

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        document = {
            "address": self.address,
            "offsets_mm": self.offsets,
            "rolls": {
                barcode: {"size": str(label), "scale": label.scale, "edge_mm": label.edge_mm}
                for barcode, label in self.rolls.items()
            },
        }
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.path)
