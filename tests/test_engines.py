import numpy as np
import pytest

from gascoustic.config import load, preset_names
from gascoustic.net import layout as L
from gascoustic.net.simulation import SimulationError
from gascoustic.session import Session

ENGINES = [n for n in preset_names() if load(n).kind == "engine"]


@pytest.mark.parametrize("name", ENGINES)
def test_every_engine_runs_and_pulls(name):
    s = Session(load(name), 20000)
    if name == "sports_car":  # it stands at idle; pull away
        s.sim.set("throttle", 1.0)
    s.warm_up()
    b = s.run(0.1 if name != "sports_car" else 2.0)
    e = s.engine()
    assert np.isfinite(b.mics).all() and np.abs(b.mics).max() < 5e3
    assert e["misfires"] == 0 and e["torque"] > 0 and 0.2 < e["ve"] < 2.4
    assert 1e6 < e["pmax"] < 2.6e7 and e["knock"] < 1.5
    assert 150 < e["bsfc"] < 700


def test_same_seed_same_sound():
    a, b = (Session(load("single_450"), 20000).run(0.15).mics for _ in range(2))
    assert np.array_equal(a, b)


def test_idle_and_rev():
    s = Session(load("i4_2.0"), 16000)
    m = s.sim.model
    m.crank[0, L.X_MODE], m.crank[0, L.X_OMEGA] = 1, 0.0
    s.sim.set("throttle", 0.0, now=True)
    s.sim.set("starter", 1.0, now=True)
    s.run(5.0)
    idle = s.sim.rpm
    assert 600 < idle < 1300
    s.sim.set("throttle", 1.0)
    s.run(1.5)
    assert 4000 < s.sim.rpm < 1.15 * s.net.meta["redline"]  # revs up, and the limiter holds it


def test_broken_state_is_reported():
    s = Session(load("single_450"), 20000)
    s.run(0.01)
    s.sim.model.S[L.ENE, s.net.get_pipe("exhaust1").start + 5] = np.nan
    with pytest.raises(SimulationError):
        s.run(0.01)


def test_unknown_control():
    s = Session(load("single_450"), 20000)
    with pytest.raises(ValueError, match="throttle"):
        s.sim.set("throtle", 1.0)
