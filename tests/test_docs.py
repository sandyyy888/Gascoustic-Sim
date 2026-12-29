"""Every YAML block of the configuration reference must really work."""
import re
from pathlib import Path

import numpy as np
import pytest
import yaml

from gascoustic.config import _Loader, build_project
from gascoustic.field2d.sim import FieldSim
from gascoustic.session import Session

TEXT = (Path(__file__).parents[1] / "docs" / "CONFIG.md").read_text(encoding="utf-8")
BLOCKS = [yaml.load(b, Loader=_Loader) for b in re.findall(r"```yaml\n(.*?)```", TEXT, re.S)]


def block(key, n=0):
    return [b for b in BLOCKS if key in b][n]


def test_parts():
    net, sensor = block("variables"), next(b for b in BLOCKS if "vane" in (b.get("parts") or {}))
    raw = {**net, "parts": {**net["parts"], **sensor["parts"]}, **block("notes")}
    p = build_project(raw)
    s = Session(p, 24000)
    for name in p.notes:
        for k, v in p.notes[name].items():
            s.sim.set(k, v)
        assert np.isfinite(s.run(0.03).mics).all()
    assert p.net.get_pipe("feed").profile[0][1] == pytest.approx(0.02)


def test_engine():
    d = {**block("simulation", 1), **block("engine"), **block("intake", 1), **block("exhaust")}
    p = build_project(d)
    s = Session(p, 20000)
    b = s.run(0.03)
    assert len(s.mics) == 3 and {"port", "middle", "inside"} <= set(b.probes) and np.isfinite(b.mics).all()


def test_two_stroke():
    s = Session(build_project(dict(block("engine", 1))), 20000)
    assert np.isfinite(s.run(0.03).mics).all()


def test_field():
    s = FieldSim(block("field"), "cpu")
    s.advance(steps=4)
    assert np.isfinite(s.image()[0][s.mask == 0]).all()


def test_field_part():
    text = (Path(__file__).parents[1] / "docs" / "parts" / "2d.md").read_text(encoding="utf-8")
    for b in re.findall(r"```yaml\n(.*?)```", text, re.S):
        s = FieldSim(yaml.load(b, Loader=_Loader), "cpu")
        s.advance(steps=20)
        assert np.isfinite(s.image("mach")[0][s.mask == 0]).all() and len(s.force(*s.force_box)) == 4


@pytest.mark.parametrize("bad", [{"notes": {"A": {"nosuch": 1}}}, {"notes": {"A": {"air.level": 1}}, "score": [["B", 1]]}])
def test_bad_notes_are_explained(bad):
    net = block("variables")
    with pytest.raises(ValueError, match="nosuch|score"):
        build_project({**net, "links": [], **bad})
