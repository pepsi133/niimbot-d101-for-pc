# Cable labels

A cable label has two equal sides with a cutout between them, and a narrow tail.

```
niimbot-d101 config --roll-size 12.5x109 --roll-scale 1.02 --roll-edge 0
niimbot-d101 print cable "SW1 port 12\nuplink" --tail "SW1-12"
```

![The flat label: the text two times, then the tail](images/cable-flat.png)

| Front | Back |
|---|---|
| ![Flag on a pen, front](images/cable-flag-front.jpg) | ![The same flag, back](images/cable-flag-back.jpg) |

## Put it on

1. Wrap the narrow tail around the cable.
2. Fold the label at the cutout, so that the two sides stick to each other and cover the end of the tail.

## Text

- The same text goes on both sides. After the fold, it stands upright on both.
- `--back TEXT` puts another text on the second side.
- `--tail TEXT` prints on the tail. The cable hides most of it, so do not put anything important there. Without this option,
  the tail stays blank.
- `\n` starts a new line. The text is as large as possible, and has the same size on both sides.

From Python:

```python
from niimbot_d101 import LabelPrinter

ports = {"SW1 port 12": "uplink", "SW1 port 13": "camera"}
with LabelPrinter() as printer:
    for port, use in ports.items():
        printer.print_cable(f"{port}\n{use}")
```

## Other sizes

The default is made for 12.5x109 mm labels with two sides of 37 mm. For other labels, give the length of one side with
`--flag`. To find the length scale of a new roll, see `MEASURING.md`.
