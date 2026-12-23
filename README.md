# niimbot-d101

Print text, QR codes and images on a NIIMBOT D101 label printer from Linux or Windows, without the phone app.

![A label with a QR code and text, as the preview shows it](docs/images/preview-layout.png)

| Part | State |
|---|---|
| Python tool and library `niimbot-d101` | Prints on the real printer from Linux and Windows. |
| Linux driver (printer application on PAPPL) | First version in [`driver/`](driver/README.md), with Debian packages in the [latest release](https://github.com/pepsi133/niimbot-d101-for-pc/releases/latest). It printed labels through CUPS. |
| Windows driver (the same program) | First version in [`driver/`](driver/README.md), ready to install from the [latest release](https://github.com/pepsi133/niimbot-d101-for-pc/releases/latest). It printed labels from Windows 11. |

Tested: install and offline use on Debian 13, Ubuntu 24.04 and Ubuntu 26.04, and real prints from Debian 13 and Windows 11.
The printer had firmware 8.06.

## 1. Install

This section installs the command line tool. To print from any program, install the [driver](driver/README.md).

You need Python 3.11 or later and a Bluetooth adapter. WSL and containers have no Bluetooth.

### Linux (Debian, Ubuntu)

```
sudo apt install pipx bluez
pipx install "niimbot-d101[qr,excel] @ https://github.com/pepsi133/niimbot-d101-for-pc/archive/refs/heads/main.zip"
pipx ensurepath
```

### Windows

Install Python from [python.org](https://www.python.org/downloads/windows/). Then, in PowerShell:

```
py -m pip install pipx
py -m pipx install "niimbot-d101[qr,excel] @ https://github.com/pepsi133/niimbot-d101-for-pc/archive/refs/heads/main.zip"
py -m pipx ensurepath
```

On both systems, open a new terminal after that. `niimbot-d101 --version` must print a version. To update later, run the
`install` command again with `--force`.

## 2. Pair the printer

Switch the printer on. It has no pairing mode, and you do not press a button for the pairing. The printer serves one host at a
time, so the last connected device must disconnect first. Close the phone app.

### Linux

Start `bluetoothctl` and type these commands. Use the address that the scan shows for `D101-...`:

```
scan bredr
pair 00:11:22:33:44:55
scan off
quit
```

`pair` asks `Confirm passkey ... (yes/no)`. Type `yes`. Use `scan bredr`, not `scan on`: the printer also has a Bluetooth LE
address with the same name, and that one does not work here.

![The commands and their output in a terminal](docs/images/linux-1-pair.png)

*A real session. The addresses and the printer name are replaced by examples.*

### Windows

1. Open **Settings > Bluetooth & devices > Add device > Bluetooth**.
2. Select `D101-...`. There is no PIN.

![Settings, Devices, with the button Add device](docs/images/windows-1-add-device.png)

![The list of devices with the printer](docs/images/windows-2-select.png)

![Your device is ready to go](docs/images/windows-3-ready.png)

Windows then shows the printer as "Not connected". That is normal: the tool connects only while it works.

## 3. Print the first label

```
niimbot-d101 find
niimbot-d101 config --set-address 00:11:22:33:44:55
niimbot-d101 status
niimbot-d101 config --roll-size 25x50
niimbot-d101 print text "First line" "Second line"
```

`find` shows the address of the paired printer. For `--roll-size`, use the size on the box of your labels, width x length
in mm.

![The commands before the first print, on Linux](docs/images/linux-2-first-use.png)

The commands are the same on Windows. With `--dry-run --preview label.png` you see the label without a print:

![PowerShell with the version and a dry run](docs/images/windows-4-terminal.png)

## Use

```
niimbot-d101 print text "First line" "Second line" --label 25x50
niimbot-d101 print image photo.png --label 25x50 --dither floyd-steinberg
niimbot-d101 print layout label.toml --label 25x50 --copies 2
niimbot-d101 print cable "SW1 port 12\nuplink" --tail "SW1-12"
```

- **Label size** is width x length in mm, as on the box. The printer cannot report it. Run
  `niimbot-d101 config --roll-size 25x50` once per roll type. The tool then recognizes that roll by its RFID barcode,
  and `--label` is not needed.
- **Cable labels:** `print cable` puts the text on both sides of the flag. Wrap the narrow tail around the cable, then fold
  the flag at the cutout, so that the two sides stick to each other. The tail is usually hidden, so it stays blank unless
  you use `--tail`. `--back` sets another text for the
  second side. See `docs/CABLE-LABELS.md`.
- **Preview:** `--preview label.png` saves the label as you will read it. The print head does not reach the grey strips.
  With `--dry-run`, the tool does not connect and does not print.
- **Alignment:** `niimbot-d101 calibrate` lets the printer learn the label gaps. It feeds two to three blank labels.
- **Offset:** `niimbot-d101 print pattern` prints a frame with mm rulers. Correct what you measure with
  `niimbot-d101 config --offset X Y`, in mm. Hold the label so that landscape text reads normally: X moves the print
  to the right, Y moves it down. The offset is saved per printer.
  `docs/MEASURING.md` shows how to measure it, and how to
  save a length scale for a roll that prints too long or too short.
- **Safe area:** keep about 1 mm free at both short ends. On some rolls, the head does not reach a
  strip at one long edge (the top in reading direction). The preview shows known strips in grey.
- **After a roll change:** the first label can start too early or too late. The printer finds the label edge itself after
  one print. `calibrate` does the same without a print.

## Layout file

Positions are in mm from the top left corner, in reading direction.

```toml
[[item]]
type = "qr"
data = "https://example.org"
box = [1, 2, 20, 20]      # x, y, width, height

[[item]]
type = "text"
text = "Shelf 4\nScrews M3"
box = [23, 2, 26, 9]      # optional: font, size (dots), align

[[item]]
type = "image"
file = "logo.png"         # relative to this file
box = [23, 12, 26, 11]    # optional: fit, dither
```

## Print many labels

### From a Python script

Install the package in the environment of your script, with `pip install` and the same address as above. Save the printer address and the roll size
once with `niimbot-d101 config`. Then:

```python
from niimbot_d101 import LabelPrinter

with LabelPrinter() as printer:              # or LabelPrinter(label="25x50")
    for number in range(1, 21):
        printer.print_text(f"Box {number}")

    printer.print_layout("label.toml", {"name": "Screws", "place": "A4"}, copies=2)
    printer.print_image("logo.png")

    canvas = printer.label.canvas()          # a Pillow image: draw what you want
    printer.print_canvas(canvas)
```

All labels use one connection. An open cover raises `CoverOpenError`, and other problems raise other subclasses of
`D101Error`.

### From a CSV or Excel file

Write `{column}` in the layout file where a value of the row belongs, for example `text = "{name}\n{place}"`. The first
row of the file holds the column names. Each other row gives one label.

```
niimbot-d101 print layout label.toml --data parts.csv --label 25x50 --dry-run --preview all.png
niimbot-d101 print layout label.toml --data parts.csv --copies-column qty
niimbot-d101 print layout label.toml --data parts.xlsx --rows 4-
```

If a job stops, the message tells you which `--rows` to continue with.

## If something does not work

| Problem | What to do |
|---|---|
| `niimbot-d101` is not found | Open a new terminal after `pipx ensurepath`. |
| `python` opens the Microsoft Store | Use `py`. |
| "the printer does not answer" | Press the power button. The printer switches itself off after about an hour. Close the phone app, and move the printer closer. |
| "the printer is not paired" | Pair it again. On Linux, first type `remove 00:11:22:33:44:55` in `bluetoothctl`. If one Bluetooth adapter moves between two systems, each move needs a new pairing. No button is necessary. |
| "this system has no Bluetooth" | You are in WSL or in a container, or there is no adapter, or it is switched off. |
| "the size of this roll is not known" | `niimbot-d101 config --roll-size 25x50`, with the size on the box. |
| `status` finds no RFID tag | Close the cover. For a roll without a tag, use `--label` with each print. |
| The first label after a roll change is shifted | Print it again, or run `niimbot-d101 calibrate`. |
| All labels are shifted, too long or too short | See `docs/MEASURING.md`. |

Add `-v` before the command to see each message to and from the printer: `niimbot-d101 -v status`. That output contains the
serial number of the roll, so do not publish it.

## Develop

```
git clone https://github.com/pepsi133/niimbot-d101-for-pc
cd niimbot-d101-for-pc
python -m venv .venv && .venv/bin/pip install -e '.[dev,qr]'
.venv/bin/pytest
```

On Debian and Ubuntu, `python -m venv` needs the package `python3-venv`. The tests need no printer. `docs/PROTOCOL.md` describes the protocol.

## License

Apache License 2.0, see `LICENSE`. Commercial use is allowed. If you pass this software or a changed version on, keep
`LICENSE` and `NOTICE`. `NOTICE` names this repository. There is no warranty, and the authors are not liable for damage.

This is an independent project. It is not made, endorsed or supported by NIIMBOT. "NIIMBOT" and "D101" are used only to
say which printer the software works with. The repository contains no code and no files from the manufacturer's app.
