"""Every part from the sidebar must work, alone, in chains and in combinations nobody has built."""
import copy
import random

import numpy as np
import pytest

from gascoustic.config import build_project, load
from gascoustic.net import layout as L
from gascoustic.parts.library import TYPES
from gascoustic.session import Session

GAS = [t for t in TYPES.values() if any(p.kind == "gas" for p in t.ports)]


def place(model, kind, id, x, y, **settings):
    model["parts"][id] = {"type": kind, "at": [x, y], **settings}


def ends(t):
    return [p for p in t.ports if p.kind == "gas"]


def runs(raw, seconds=0.03, rate=24000):
    p = build_project(raw, "test", strict=False)
    bad = [i.text for i in p.built.model.issues if i.level == "error"]
    if bad:
        return None, bad
    s = Session(p, rate)
    s.run(seconds)
    m = s.sim.model
    real = m.G[L.G_IV] > 0
    assert np.isfinite(m.S[:, real]).all() and np.isfinite(m.nodes_f).all() and (m.S[L.RHO, real] > 0).all()
    return s, []


@pytest.mark.parametrize("kind", [t.id for t in GAS])
def test_part_between_two_pipes(kind):
    """2 bar on one side, the open air on the other: the part must pass gas or hold it, and stay finite."""
    t = TYPES[kind]
    raw = {"parts": {}, "pipes": {}, "links": []}
    place(raw, kind, "it", 0, 0)
    for k, q in enumerate(ends(t)):
        port = f"it.{q.id}" + (":0.5" if q.strip else "")
        raw["pipes"][f"pipe{k}"] = {"from": [int(-400 + 800 * k), 300 * k], "to": port, "length": "0.4 m", "diameter": "40 mm"}
        if k == 0:
            raw["pipes"]["pipe0"]["start"] = [[0, 2, 100], [400, 2, 100]]
    if not raw["pipes"]:
        pytest.skip("no gas port")
    s, bad = runs(raw)
    assert s is not None or all(isinstance(b, str) and len(b) > 10 for b in bad)


@pytest.mark.parametrize("kind", list(TYPES))
def test_part_alone_is_never_a_crash(kind):
    raw = {"parts": {}, "pipes": {"p": {"from": [0, 500], "to": [300, 500], "length": "0.3 m", "diameter": "30 mm"}}, "links": []}
    place(raw, kind, "it", 0, 0)
    runs(raw, 0.01)


@pytest.mark.parametrize("seed", range(12))
def test_random_engines(seed):
    """An engine whose exhaust and intake are a random chain of parts."""
    rng = random.Random(seed)
    raw = copy.deepcopy(load("single_450").raw)
    inline = [t.id for t in GAS if len(ends(t)) == 2 and {q.id for q in ends(t)} == {"in", "out"} and not any(q.kind == "shaft" for q in t.ports)]
    tail = next(k for k, p in raw["pipes"].items() if isinstance(p["to"], list))
    at = raw["pipes"][tail]["to"]
    here = None
    for j in range(rng.randint(1, 4)):
        kind, id = rng.choice(inline), f"x{j}"
        place(raw, kind, id, at[0] + 200 * (j + 1), at[1])
        if here is None:
            raw["pipes"][tail]["to"] = f"{id}.in"
        elif rng.random() < 0.3:
            raw["links"].append([here, f"{id}.in"])
        else:
            raw["pipes"][f"y{j}"] = {"from": here, "to": f"{id}.in", "length": f"{rng.uniform(0.02, 1.5):.3f} m", "diameter": f"{rng.uniform(15, 90):.1f} mm"}
        here = f"{id}.out"
    s, bad = runs(raw, 0.25)
    assert s is not None, bad
    assert s.engine()["imep"] > 1e5  # it still burns
