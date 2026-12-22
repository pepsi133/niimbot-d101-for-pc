import pytest
from conftest import load_hex, load_pbm

from niimbot_d101.encode import Page, blocks

ROW_CMDS = (0x83, 0x84, 0x85)


def test_row_packets_match_the_worked_example():
    expected = [f for f in load_hex("worked_example_192x8_tx.hex") if f[2] in ROW_CMDS]
    got = blocks(load_pbm("worked_example_192x8.pbm"))
    assert [p for b in got for p in b.packets] == expected


def test_a_run_stops_at_the_block_border():
    got = blocks(Page((bytes(24),) * 400))
    assert [(b.last_row, len(b.packets)) for b in got] == [(199, 1), (399, 1)]


def test_every_row_is_covered_once():
    rows = tuple((i // 7 % 3).to_bytes(24, "big") for i in range(431))
    covered = []
    for block in blocks(Page(rows)):
        for p in block.packets:
            first, repeat = int.from_bytes(p[4:6], "big"), p[6] if p[2] == 0x84 else p[9]
            covered += range(first, first + repeat)
    assert covered == list(range(431))


def test_a_long_run_is_split_at_255_rows():
    (block,) = blocks(Page((bytes(24),) * 256), block_rows=300)
    assert [p[6] for p in block.packets] == [255, 1]


def test_page_checks_its_size():
    with pytest.raises(ValueError):
        Page(())
    with pytest.raises(ValueError):
        Page((bytes(25),))
