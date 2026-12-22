"""The C core of the driver must agree with the Python package."""

import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import FIXTURES, load_pbm
from PIL import Image

from niimbot_d101.encode import Page, blocks
from niimbot_d101.render import Label, to_page

DRIVER = Path(__file__).parent.parent / "driver"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or not shutil.which("cc"), reason="needs Linux and a C compiler"
)


@pytest.fixture(scope="session")
def tool(tmp_path_factory):
    path = tmp_path_factory.mktemp("driver") / "test_d101"
    sources = [DRIVER / "test_d101.c", DRIVER / "d101.c"]
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-o", path, *sources], check=True)
    return path


def run(*args, data=None):
    return subprocess.run(
        [str(a) for a in args], input=data, capture_output=True, check=True
    ).stdout


def test_encoder(tool, tmp_path):
    noise = random.Random(2)
    rows = [noise.choice((0, 1 << 70, 7 << 100, noise.getrandbits(192))) for _ in range(431)]
    page = b"".join(row.to_bytes(24, "big") for row in rows for _ in range(2))[: 431 * 24]
    (tmp_path / "noise.pbm").write_bytes(b"P4\n192 431\n" + page)
    expected = b"".join(block.data for block in blocks(Page.from_bytes(page)))
    assert bytes.fromhex(run(tool, "encode", tmp_path / "noise.pbm").decode()) == expected


def test_encoder_with_the_worked_example(tool):
    name = "worked_example_192x8.pbm"
    expected = b"".join(block.data for block in blocks(load_pbm(name)))
    assert bytes.fromhex(run(tool, "encode", FIXTURES / name).decode()) == expected


@pytest.mark.parametrize(
    "size", [(400, 200), (399, 199), (240, 112), (240, 96), (200, 400), (199, 399)]
)
@pytest.mark.parametrize("offset", [(0, 0), (16, -8)])
def test_page(tool, size, offset):
    noise = random.Random(1).choices((0, 255), k=size[0] * size[1])
    canvas = Image.frombytes("L", size, bytes(noise))
    got = run(tool, "page", *size, *offset, 2, data=canvas.tobytes())
    portrait = size[1] > size[0]
    across, length = sorted(size)
    label = Label(across / 8, length / 8)
    page = to_page(canvas, label, portrait=portrait, offset_mm=(offset[0] / 8, offset[1] / 8))
    assert got == b"".join(page.rows)


@pytest.mark.parametrize("method", [0, 1])
def test_dither_keeps_the_mean_grey(tool, method):
    grey = Image.linear_gradient("L").resize((192, 192))
    page = run(tool, "page", 192, 192, 0, 0, method, data=grey.tobytes())
    black = int.from_bytes(page, "big").bit_count() / 192**2
    assert abs(black - 0.5) < 0.05
