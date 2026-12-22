import pytest
from PIL import Image

from niimbot_d101 import cli
from niimbot_d101.config import Config

ADDRESS = "00:11:22:33:44:55"


def test_dry_run_writes_a_preview(home, capsys):
    out = home / "p.png"
    args = ["print", "text", "Hello", "--label", "25x50", "--dry-run", "--preview", str(out)]
    assert cli.main(args) == 0
    assert Image.open(out).size == (1200, 600)
    assert "nothing sent" in capsys.readouterr().out


def test_layout_with_text_qr_and_image(home):
    pytest.importorskip("qrcode")
    Image.linear_gradient("L").save(home / "g.png")
    (home / "l.toml").write_text(
        '[[item]]\ntype="qr"\ndata="hello"\nbox=[1,2,20,20]\n'
        '[[item]]\ntype="text"\ntext="Hi"\nbox=[22,2,26,8]\n'
        '[[item]]\ntype="image"\nfile="g.png"\nbox=[22,12,20,10]\n'
    )
    assert cli.main(["print", "layout", str(home / "l.toml"), "--label", "25x50", "--dry-run"]) == 0


def test_layout_error_names_the_item(home, capsys):
    (home / "l.toml").write_text('[[item]]\ntype="text"\ntxt="Hi"\n')
    assert cli.main(["print", "layout", str(home / "l.toml"), "--label", "25x50", "--dry-run"]) == 1
    assert "item 1: unknown key 'txt'" in capsys.readouterr().err


def test_roll_size_is_learned_and_used(printer, capsys):
    assert cli.main(["config", "--set-address", ADDRESS]) == 0
    assert cli.main(["print", "text", "Hi"]) == 1
    assert "size of this roll is not known" in capsys.readouterr().err
    assert 0x01 not in printer.sent
    assert cli.main(["config", "--roll-size", "15x30", "--offset", "-0.5", "1"]) == 0
    config = Config.load()
    assert str(config.rolls["123"]) == "15x30" and config.offsets[ADDRESS] == (-0.5, 1.0)
    assert cli.main(["config", "--roll-scale", "1.02", "--roll-edge", "0.5"]) == 0
    label = Config.load().rolls["123"]
    assert (str(label), label.scale, label.edge_mm) == ("15x30", 1.02, 0.5)
    assert cli.main(["print", "text", "Hi", "--copies", "2"]) == 0
    assert printer.copies == 2 and printer.last_row == 234


def test_calibrate_takes_the_type_from_the_roll(printer):
    assert cli.main(["--address", ADDRESS, "calibrate"]) == 0
    assert printer.sent[-1] == 0x8E


def test_missing_address(capsys):
    assert cli.main(["info"]) == 1
    assert "no printer address" in capsys.readouterr().err


def test_find_shows_how_to_save_the_address(monkeypatch, capsys):
    monkeypatch.setattr(cli, "paired_printers", lambda: [(ADDRESS, "D101-TEST")])
    assert cli.main(["find"]) == 0
    assert f"config --set-address {ADDRESS}" in capsys.readouterr().out


def test_find_without_a_paired_printer(monkeypatch, capsys):
    monkeypatch.setattr(cli, "paired_printers", list)
    assert cli.main(["find"]) == 1
    assert "Pair it first" in capsys.readouterr().err
