import pytest
from PIL import Image, ImageDraw

from niimbot_d101 import render
from niimbot_d101.render import Label, dither, draw_text, fit_image, to_page

LABEL = Label(25, 50)


def black_dots(page):
    return [
        (row, column)
        for row, data in enumerate(page.rows)
        for column in range(192)
        if data[column // 8] & 0x80 >> column % 8
    ]


def test_label_size():
    assert Label.parse("25x50") == LABEL
    assert LABEL.canvas().size == (400, 200)
    assert LABEL.canvas(portrait=True).size == (200, 400)
    for bad in ("25", "25x500", "0x50", "axb"):
        with pytest.raises(ValueError):
            Label.parse(bad)


def test_landscape_left_edge_is_row_0_and_top_is_column_191():
    canvas = LABEL.canvas()
    canvas.putpixel((0, 4), 0)  # first printable line of a 200-dot label
    assert black_dots(to_page(canvas, LABEL)) == [(0, 191)]


def test_portrait_is_not_turned():
    canvas = LABEL.canvas(portrait=True)
    canvas.putpixel((4 + 10, 7), 0)
    assert black_dots(to_page(canvas, LABEL, portrait=True)) == [(7, 10)]


def test_offset_moves_right_and_down():
    canvas = LABEL.canvas()
    canvas.putpixel((0, 4), 0)
    assert black_dots(to_page(canvas, LABEL, offset_mm=(1, 0.5))) == [(8, 187)]


def test_narrow_label_sits_at_column_191():
    label = Label(14, 30)
    canvas = label.canvas()
    left, top, right, bottom = label.printable_box()
    assert (left, top, right, bottom) == (0, 11, 240, 112)
    canvas.putpixel((0, top), 0)
    page = to_page(canvas, label)
    assert page.height == 240
    assert black_dots(page) == [(0, 191)]


def test_narrow_portrait_label():
    label = Label(14, 30)
    canvas = label.canvas(portrait=True)
    left, _, right, _ = label.printable_box(portrait=True)
    assert (left, right) == (0, 101)
    canvas.putpixel((right - 1, 0), 0)
    assert black_dots(to_page(canvas, label, portrait=True)) == [(0, 191)]


@pytest.mark.parametrize("method", render.DITHERS)
def test_dither_keeps_the_mean_grey_and_pure_tones(method):
    grey = Image.linear_gradient("L").resize((64, 64))
    result = dither(grey, method)
    assert set(result.tobytes()) == {0, 255}
    mean = sum(result.tobytes()) / 64**2
    assert abs(mean - 127) < 12
    for tone in (0, 255):
        flat = Image.new("L", (9, 7), tone)
        assert dither(flat, method).tobytes() == flat.tobytes()


@pytest.mark.parametrize("method", ["atkinson"])
def test_smooth_letter_edges_stay_straight(method):
    canvas = Image.new("L", (30, 30), 255)
    ImageDraw.Draw(canvas).rectangle((10, 0, 20, 29), fill=0)
    ImageDraw.Draw(canvas).line((9, 0, 9, 29), fill=140)
    columns = dither(canvas, method).transpose(Image.Transpose.ROTATE_90)
    assert all(len(set(columns.crop((0, y, 30, y + 1)).tobytes())) == 1 for y in range(30))


def test_transparent_areas_are_white():
    picture = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    assert set(fit_image(picture, (20, 30)).tobytes()) == {255}


def test_text_fills_the_box_and_stays_inside():
    canvas = LABEL.canvas()
    box = (8, 12, 392, 188)
    size = draw_text(canvas, "Zażółć\ngęślą", box, align="center")
    left, top, right, bottom = canvas.point(lambda v: 255 - v).getbbox()
    assert size > 40
    assert left >= box[0] and top >= box[1] and right <= box[2] and bottom <= box[3]
    assert set(canvas.tobytes()) == {0, 255}


def test_text_that_does_not_fit():
    with pytest.raises(ValueError):
        draw_text(LABEL.canvas(), "x" * 500, (0, 0, 400, 200))


def test_pattern_frame_is_on_the_outer_dots():
    page = to_page(render.test_pattern(LABEL), LABEL)
    assert page.rows[0] == page.rows[-1] == b"\xff" * 24
    assert all(row[0] & 0x80 and row[-1] & 1 for row in page.rows)


def test_preview_marks_the_strips_out_of_reach():
    canvas = LABEL.canvas()
    ImageDraw.Draw(canvas).rectangle((0, 0, 399, 199), fill=0)
    assert LABEL.printable_box() == (0, 4, 400, 196)
    picture = render.preview(canvas, LABEL, scale=1)
    assert [picture.getpixel((0, y)) for y in (3, 4, 195, 196)] == [190, 0, 0, 190]


def test_length_scale_makes_the_page_shorter():
    label = Label(12.5, 109, scale=1.02)
    assert label.canvas().size == (855, 100)
    pattern = render.test_pattern(label)
    line = [x for x in range(300, 900) if x < pattern.width and pattern.getpixel((x, 20)) == 0]
    assert label.feed_dots(100) in line


def test_cable_flag_has_text_on_both_sides_and_an_empty_tail():
    label = Label(12.5, 109, scale=1.02)
    fold, shoulder = label.feed_dots(37), label.feed_dots(74)
    canvas = render.cable_canvas(label, "SW1\nport 4")
    first = canvas.crop((0, 0, fold, 100)).point(lambda v: 255 - v)
    second = canvas.crop((fold, 0, shoulder, 100)).point(lambda v: 255 - v)
    left, _, right, _ = first.getbbox()
    assert left >= 12 and right <= fold - 12
    assert abs(sum(first.tobytes()) - sum(second.tobytes())) == 0
    tail = (shoulder, 0, canvas.width, 100)
    assert set(canvas.crop(tail).tobytes()) == {255}
    assert 0 in render.cable_canvas(label, "A", "B", "C").crop(tail).tobytes()
    with pytest.raises(ValueError, match="do not fit"):
        render.cable_canvas(Label(25, 50), "A")
