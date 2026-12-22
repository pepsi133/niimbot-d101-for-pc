import datetime

import pytest

from niimbot_d101 import cli
from niimbot_d101.records import fill, load_records, select

LAYOUT = '[[item]]\ntype="text"\ntext="{Name}\\n{Place}"\n'


@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_csv(tmp_path, delimiter):
    path = tmp_path / "a.csv"
    rows = [["Name", "Place"], ["Śruby M3", "A1"], ["", ""], ["Nuts", ""]]
    path.write_text("\ufeff" + "\r\n".join(delimiter.join(row) for row in rows), "utf-8")
    assert load_records(path) == [
        {"Name": "Śruby M3", "Place": "A1"},
        {"Name": "Nuts", "Place": ""},
    ]


def test_csv_in_another_encoding_is_explained(tmp_path):
    path = tmp_path / "a.csv"
    path.write_bytes("Name\nŚruby".encode("cp1250"))
    with pytest.raises(ValueError, match="CSV UTF-8"):
        load_records(path)


def test_excel(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    book.active.append(["Name", "Count", "Date"])
    book.active.append(["Bolts", 5.0, datetime.datetime(2030, 1, 2)])
    book.create_sheet("Other").append(["x"])
    book.save(tmp_path / "a.xlsx")
    assert load_records(tmp_path / "a.xlsx") == [
        {"Name": "Bolts", "Count": "5", "Date": "2030-01-02"}
    ]
    with pytest.raises(ValueError, match="no sheet"):
        load_records(tmp_path / "a.xlsx", "Missing")


def test_fill():
    assert fill("{a}-{ b } {{x}}", {"a": "1", "b": "2"}) == "1-2 {x}"
    with pytest.raises(ValueError, match="The columns are: a"):
        fill("{c}", {"a": "1"})


def test_select():
    rows = [{"n": str(i)} for i in range(1, 6)]
    assert [n for n, _ in select(rows, "2-3")] == [2, 3]
    assert [n for n, _ in select(rows, "4-")] == [4, 5]
    assert [n for n, _ in select(rows, "5")] == [5]
    for bad in ("0", "6", "x"):
        with pytest.raises(ValueError):
            select(rows, bad)


@pytest.fixture
def files(tmp_path):
    (tmp_path / "l.toml").write_text(LAYOUT)
    (tmp_path / "d.csv").write_text("Name,Place,Qty\nBolts,A1,2\nNuts,,0\nCaps,B2,1\n")
    return ["print", "layout", str(tmp_path / "l.toml"), "--data", str(tmp_path / "d.csv")]


def test_mass_print(files, printer, capsys):
    args = ["--address", "00:11:22:33:44:55", *files, "--label", "15x30"]
    assert cli.main([*args, "--copies-column", "Qty"]) == 0
    assert [job[0] for job in printer.jobs] == [2, 1]
    assert "printed 3 label(s)" in capsys.readouterr().out


def test_mass_print_tells_where_to_continue(files, printer, capsys):
    printer.fail_after = 1
    args = ["--address", "00:11:22:33:44:55", *files, "--label", "15x30"]
    assert cli.main(args) == 1
    assert "stopped at row 2: the cover is open" in capsys.readouterr().err


def test_error_names_the_row(files, capsys, tmp_path):
    (tmp_path / "l.toml").write_text(LAYOUT.replace("Place", "Plaza"))
    assert cli.main([*files, "--label", "15x30", "--dry-run"]) == 1
    assert "row 1: l.toml, item 1: no column 'Plaza'" in capsys.readouterr().err
