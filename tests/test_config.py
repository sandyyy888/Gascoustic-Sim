import pytest
import yaml

from gascoustic.config import ConfigError, load, parse_text, preset_names, probe_line, read_text, replace_block
from gascoustic.units import parse


@pytest.mark.parametrize("text,dim,want", [("86 mm", "length", 0.086), ("1.2 bar", "pressure", 1.2e5), ("20 degC", "temperature", 293.15), ("212 F", "temperature", 373.15),
                                           ("0.5 barg", "pressure", 151325.0), ("2 l", "volume", 2e-3), ("50 %", "number", 0.5), (3, "length", 3.0), ("-1e-3 m", "length", -1e-3)])
def test_units(text, dim, want):
    assert parse(text, dim) == pytest.approx(want)


@pytest.mark.parametrize("bad,dim", [("86 furlong", "length"), ("abc", "length"), (True, "number"), (None, "length")])
def test_bad_units(bad, dim):
    with pytest.raises(ConfigError):
        parse(bad, dim)


@pytest.mark.parametrize("name", preset_names())
def test_presets_load(name):
    p = load(name)
    assert p.name and p.kind in ("engine", "network", "field")


def test_typo_gets_a_hint():
    text, _ = read_text("i4_2.0")
    with pytest.raises(ConfigError, match="bore"):
        parse_text(text.replace("bore:", "boore:", 1))
    with pytest.raises(ConfigError, match="Did you mean 'flute'"):
        read_text("fluet")


def test_not_a_mapping():
    with pytest.raises(ConfigError):
        parse_text("- just\n- a list")
    with pytest.raises(ConfigError):
        parse_text("a: [1, 2")


def test_no_is_nitric_oxide_not_false():
    assert parse_text("gas: {N2: 0.9, NO: 0.1}\npipes: [{id: a, from: closed, to: open, length: 1 m, diameter: 20 mm}]").net


def test_hand_placed_probes_survive_in_the_text():
    text, _ = read_text("single_450")
    p = parse_text(text)
    p.net.probe("mine", pipe="exhaust1", x=0.1234, kind="temperature", label='Pipe, "hot" side')
    new = replace_block(text, "probes", [probe_line(q) for q in p.net.probes])
    q = parse_text(new)
    assert [(a["id"], a["kind"], a["label"]) for a in q.net.probes] == [(a["id"], a["kind"], a["label"]) for a in p.net.probes]
    assert q.net.probes[-1]["x"] == pytest.approx(0.1234, abs=1e-4)
    assert parse_text(replace_block(new, "probes", [])).net.probes == []  # none stays none


def test_replace_block_keeps_the_rest():
    src = "a: 1  # keep\nprobes:\n  - {id: x}\n\n  # inside\n  - {id: y}\n\n# about b\nb: 2\n"
    out = replace_block(src, "probes", ["{id: z}"])
    assert yaml.safe_load(out) == {"a": 1, "probes": [{"id": "z"}], "b": 2}
    assert "# keep" in out and "# about b\nb: 2" in out
    assert yaml.safe_load(replace_block(src, "strokes", ["{w: 1}"]))["strokes"] == [{"w": 1}]
