import pytest
from fake_printer import FakePrinter
from PIL import Image, ImageDraw

from niimbot_d101 import CoverOpenError, LabelPrinter


def test_script_prints_many_labels_on_one_connection(tmp_path):
    (tmp_path / "l.toml").write_text('[[item]]\ntype="text"\ntext="Box {n}"\n')
    fake = FakePrinter()
    with LabelPrinter(label="14x30", transport=fake) as printer:
        for number in range(3):
            printer.print_text(f"Box {number}")
        printer.print_layout(tmp_path / "l.toml", {"n": 7}, copies=2)
        printer.print_image(Image.new("RGB", (50, 50), "black"))
        canvas = printer.label.canvas()
        ImageDraw.Draw(canvas).rectangle((0, 0, 50, 50), fill=0)
        printer.print_canvas(canvas)
    assert [job[0] for job in fake.jobs] == [1, 1, 1, 2, 1, 1]
    assert fake.sent.count(0xC1) == 1
    assert fake.jobs[0][2] == 5  # label type from the roll
    assert fake.closed


def test_unknown_roll_size_closes_the_link():
    fake = FakePrinter()
    with pytest.raises(ValueError, match="size of this roll"):
        LabelPrinter(transport=fake).__enter__()
    assert fake.closed


def test_errors_can_be_handled():
    fake = FakePrinter()
    fake.cover_open = True
    with LabelPrinter(label="14x30", transport=fake) as printer, pytest.raises(CoverOpenError):
        printer.print_text("x")


def test_canvas_of_another_size_is_refused():
    with (
        LabelPrinter(label="14x30", transport=FakePrinter()) as printer,
        pytest.raises(ValueError, match="size"),
    ):
        printer.print_canvas(Image.new("L", (10, 10)))
