import copy

import pytest
import yaml

from gascoustic.config import ConfigError, build_project, load, parse_text, preset_names, read_text, replace_block
from gascoustic.parts.text import to_yaml, wizard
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
    assert parse_text("gas: {N2: 0.9, NO: 0.1}\npipes: {a: {from: [0, 0], to: [300, 0], length: 1 m, diameter: 20 mm}}").net


def test_text_and_model_say_the_same():
    """What the window writes can be read again and builds the same machine."""
    for name in ("i4_2.0", "two_stroke_125", "flute", "rotary_4rotor"):
        a = load(name)
        b = parse_text(to_yaml(a.raw))
        assert b.raw["parts"].keys() == a.raw["parts"].keys() and [p.id for p in a.net.pipes] == [p.id for p in b.net.pipes]
        assert sum(p.length for p in b.net.pipes) == pytest.approx(sum(p.length for p in a.net.pipes), rel=1e-4)


WIZARD = [dict(), dict(cylinders=8, layout="v", exhaust="sport"), dict(cylinders=6, layout="v", induction="turbo"), dict(induction="blower"), dict(kind="two-stroke", cylinders=2), dict(kind="rotary", cylinders=2),
          dict(cylinders=1, exhaust="open"), dict(cylinders=2, layout="v", angle="45 deg"), dict(fuel="diesel", induction="turbo", compression_ratio=16.5, redline="4500 rpm"), dict(cylinders=6, layout="flat", valves=2)]


@pytest.mark.parametrize("spec", WIZARD, ids=lambda s: "-".join(map(str, s.values())) or "default")
def test_wizard_engines_have_no_problems(spec):
    p = build_project(wizard(spec), strict=False)
    assert p.kind == "engine" and not [i.text for i in p.built.model.issues if i.level != "info"]


def test_wizard_says_what_it_cannot_do():
    with pytest.raises(ConfigError, match="turbo"):
        wizard({"cylinders": 1, "induction": "turbo"})


@pytest.mark.parametrize("change,where,says", [
    (lambda m: m["parts"]["cyl1"].update(bore="9 furlong"), "cyl1", "furlong"), (lambda m: m["parts"]["cyl1"].update(boore="90 mm"), "cyl1", "bore"),
    (lambda m: m["links"].append(["cyl1.crank", "nosuch.pins"]), "", "nosuch"), (lambda m: m["links"].append(["crank.out", "intake1@50%"]), "", "shaft"),
    (lambda m: m["pipes"]["exhaust1"].update(length="-3 mm"), "exhaust1", "Length"), (lambda m: m["parts"].update(x={"type": "warp_drive"}), "x", "warp_drive")])
def test_problems_name_the_part(change, where, says):
    raw = copy.deepcopy(load("single_450").raw)
    change(raw)
    bad = [i for i in build_project(raw, strict=False).built.model.issues if i.level == "error"]
    assert bad and any(says.lower() in i.text.lower() for i in bad) and (not where or any(i.id == where for i in bad)), [i.text for i in bad]
    with pytest.raises(ConfigError):
        build_project(raw)


def test_variables_drive_settings():
    raw = copy.deepcopy(load("single_450").raw)
    raw["variables"] = {"primary": "700 mm"}
    raw["pipes"]["exhaust1"]["length"] = "=primary*1.1"
    p = build_project(raw)
    assert p.net.get_pipe("exhaust1").length == pytest.approx(0.77 + 0.06, abs=1e-6)  # with the channel in the head


def test_replace_block_keeps_the_rest():
    src = "a: 1  # keep\nprobes:\n  - {id: x}\n\n  # inside\n  - {id: y}\n\n# about b\nb: 2\n"
    out = replace_block(src, "probes", ["{id: z}"])
    assert yaml.safe_load(out) == {"a": 1, "probes": [{"id": "z"}], "b": 2}
    assert "# keep" in out and "# about b\nb: 2" in out
    assert yaml.safe_load(replace_block(src, "strokes", ["{w: 1}"]))["strokes"] == [{"w": 1}]
