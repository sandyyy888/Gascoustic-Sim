import csv

import pytest

from gascoustic.cli import main


def test_lists_and_info(capsys):
    assert main(["presets"]) == 0 and main(["info", "v8_crossplane"]) == 0
    out = capsys.readouterr().out
    assert "flute" in out and "exhaust8" in out and "controls:" in out


def test_render_engine(tmp_path, capsys):
    assert main(["render", "single_450", "-s", "0.1", "--rate", "20000", "--rpm", "3000:4000", "--throttle", "0.6", "--probe", "exhaust1:50%:temperature", "-o", str(tmp_path)]) == 0
    assert "torque" in capsys.readouterr().out
    assert (tmp_path / "tailpipe_mic.wav").stat().st_size > 5000
    rows = list(csv.reader(open(tmp_path / "probes.csv")))
    k = rows[0].index("exhaust1:50%:temperature.temperature[K]")
    assert len(rows) == 2001 and 350 < float(rows[-1][k]) < 1600


def test_render_field(tmp_path):
    f = tmp_path / "f.yaml"
    f.write_text("field: {x: [0 mm, 30 mm], y: [0 mm, 20 mm], cell: 1 mm, initial: [{pulse: {center: [15 mm, 10 mm], width: 3 mm}}]}\nprobes: [{id: a, at: [25 mm, 10 mm]}]\n")
    assert main(["render", str(f), "-s", "0.0002", "-o", str(tmp_path / "o")]) == 0
    names = {p.suffix for p in (tmp_path / "o").iterdir()}
    assert {".csv", ".wav"} <= names and (".mp4" in names or ".png" in names)


def test_sweep(tmp_path):
    assert main(["sweep", "single_450", "--rpm", "3000:5000:2000", "--rate", "20000", "-o", str(tmp_path / "s.csv")]) == 0
    rows = list(csv.DictReader(open(tmp_path / "s.csv")))
    assert [round(float(r["rpm"])) for r in rows] == [3000, 5000] and all(float(r["torque"]) > 10 for r in rows)


def test_new_does_not_overwrite(tmp_path, capsys):
    f = tmp_path / "mine.yaml"
    assert main(["new", "flute", str(f)]) == 0
    f.write_text("mine")
    assert main(["new", "flute", str(f)]) == 2 and f.read_text() == "mine"


@pytest.mark.parametrize("args", [["render", "nosuch"], ["render", "single_450", "--set", "throtle=1"], ["sweep", "flute"], ["validate", "nosuch"], ["render", "single_450", "--probe", "exhaust9:1mm"]])
def test_mistakes_are_explained(args, capsys):
    assert main(args) == 2
    assert capsys.readouterr().err.startswith("error: ")
