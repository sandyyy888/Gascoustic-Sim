"""Mistakes that an independent review found. Each test fails on the version it was written for."""
import copy
import math

import numpy as np
import pytest

from gascoustic.config import build_project, load
from gascoustic.net import layout as L
from gascoustic.session import Session

RPM = 30 / math.pi


def session(parts, pipes=None, links=None, rate=24000.0, **kw):
    for k, p in enumerate(parts.values()):
        p.setdefault("at", [150 * k, 0])
    return Session(build_project({"name": "t", "parts": parts, "pipes": pipes or {}, "links": links or [], **kw}, "t", strict=False), rate)


def problems(parts, pipes=None, links=None):
    for k, p in enumerate(parts.values()):
        p.setdefault("at", [150 * k, 0])
    return [i.text for i in build_project({"parts": parts, "pipes": pipes or {}, "links": links or []}, "t", strict=False).built.model.issues if i.level == "error"]


@pytest.mark.parametrize("pressure,hole", [("0.5 bar", "38 mm"), ("1.5 bar", "30 mm"), ("3 bar", "38 mm")])
def test_restrictor_makes_no_mass(pressure, hole):
    s = session({"a": {"type": "supply", "pressure": pressure}, "m": {"type": "orifice", "diameter": hole}},
                {"p": {"from": "a.port", "to": "m.in", "length": 0.4, "diameter": 0.04}, "q": {"from": "m.out", "to": [900, 0], "length": 0.3, "diameter": 0.04}}, simulation={"flow_noise": 0})
    s.run(0.2)
    m, flow = s.sim.model, []
    for _ in range(200):
        s.sim.run(frames=4)
        flow.append([m.ports_f[s.sim.port_index[k], L.PF_MDOT] for k in (("p", "a"), ("q", "b"))])
    into, out = np.mean(flow, 0)
    assert abs(into) > 0.1 and out == pytest.approx(-into, rel=2e-3)


def test_blower_against_a_closed_throttle_stays_cool():
    s = session({"v": {"type": "volume", "volume": "5 L"}, "b": {"type": "blower"}, "o": {"type": "orifice", "diameter": "8 mm"}, "d": {"type": "dyno", "speed": "3000 rpm"}},
                {"i": {"from": [0, 0], "to": "b.in", "length": 0.4, "diameter": 0.06}, "x": {"from": "b.out", "to": "v.port:.2", "length": 0.2, "diameter": 0.06}, "t": {"from": "v.port:.6", "to": "o.in", "length": 0.2, "diameter": 0.03}},
                [["b.shaft", "d.shaft"]])
    s.run(1.5)
    assert s.sim.pipe_state("i")["T"].max() < 700 and s.sim.pipe_state("x")["T"].max() < 1200
    assert abs(s.sim.model.necks_f[0, L.KF_MDOT]) < 1.0  # the stored flow does not swing


@pytest.mark.parametrize("to", ["free", "branch"])
def test_box_muffler_with_two_pipes_at_one_opening_stays_silent(to):
    s = session({"box": {"type": "box_muffler"}}, {"p": {"from": [-300, 0], "to": "box.in" if to == "free" else [300, 0], "length": 0.4, "diameter": 0.05}, "q": {"from": [-300, 90], "to": "box.in", "length": 0.5, "diameter": 0.05}},
                [] if to == "free" else [["box.in", "p@40%"]], rate=16000.0)
    s.run(0.4)
    assert abs(s.sim.pipe_state("q")["u"]).max() < 0.05


@pytest.mark.parametrize("kind,port", [("orifice", "in"), ("quarter_wave", "in"), ("x_pipe", "in1"), ("volume", "port:0.3"), ("turbine", "in"), ("mouth_hole", "bore")])
def test_parts_bolted_to_a_box_muffler(kind, port):
    s = session({"a": {"type": "supply", "pressure": "0.2 bar"}, "box": {"type": "box_muffler"}, "z": {"type": kind}}, {"p": {"from": "a.port", "to": "box.out", "length": 0.3, "diameter": 0.04}}, [["box.in", f"z.{port}"]])
    s.run(0.3)
    assert s.sim.node_state("box")["p"] > 1.05e5
    if kind == "volume":
        assert s.sim.node_state("z")["p"] > 1.05e5


def test_sensor_on_a_part_as_a_whole():
    s = session({"v": {"type": "volume"}, "k": {"type": "sensor"}, "crank": {"type": "crankshaft"}}, {"p": {"from": "v.port:0.5", "to": [500, 0], "length": 0.3, "diameter": 0.03}}, [["k.tip", "v"]])
    s.run(0.02)


def test_cylinder_without_a_crankshaft():
    s = session({"c": {"type": "cylinder"}, "v": {"type": "valve"}}, {"p": {"from": "v.port", "to": [500, 0], "length": 0.3, "diameter": 0.03}}, [["v.seat", "c.head:0.3"]])
    s.run(0.02)
    assert s.engine() is None and s.project.kind != "engine"


def test_rotor_and_piston_engine_side_by_side():
    r, c, k = {"type": "rotor"}, {"type": "cylinder"}, {"type": "crankshaft"}
    for parts in ({"r": r, "c": c, "k": k}, {"c": c, "r": r, "k": k}):
        session(copy.deepcopy(parts), {"p": {"from": [0, 0], "to": [100, 0], "length": 0.3, "diameter": 0.03}}, [["c.crank", "k.pins"]]).run(0.01)
        session(copy.deepcopy(parts), {"p": {"from": [0, 0], "to": [100, 0], "length": 0.3, "diameter": 0.03}}, [["r.shaft", "k.pins"]]).run(0.01)


def wheel(s, row=1):
    return float(s.sim.model.crank[row, L.X_OMEGA])


@pytest.mark.parametrize("ratio", [1.0, -1.0])
def test_loads_brake_in_both_directions(ratio):
    s = session({"f": {"type": "flywheel", "inertia": 0.1}, "g": {"type": "gear", "ratio": ratio}, "q": {"type": "load"}}, {"p": {"from": [0, 0], "to": [100, 0], "length": 0.3, "diameter": 0.03}}, [["f.b", "g.a"], ["g.b", "q.shaft"]])
    s.sim.model.crank[1, L.X_OMEGA] = 100.0
    s.run(0.3)
    assert 0 < wheel(s) < 100


def test_car_does_not_roll_away_with_the_brake_on():
    s = session({"m": {"type": "motor"}, "car": {"type": "vehicle", "slope": 0.1, "brake": 1.0}}, {"p": {"from": [0, 0], "to": [100, 0], "length": 0.3, "diameter": 0.03}}, [["m.shaft", "car.shaft"]])
    s.program = None
    for k in list(s.net.controls):
        if k.endswith(".clutch"):
            s.sim.set(k, 0.0, now=True)
    s.run(2.0)
    assert abs(s.sim.model.crank[s.project.built.bound["car"]["wheel"], L.X_OMEGA]) * 0.31 < 0.6


def test_electric_car_moves():
    s = session({"m": {"type": "motor", "demand": 1.0}, "car": {"type": "vehicle"}}, {"p": {"from": [0, 0], "to": [100, 0], "length": 0.3, "diameter": 0.03}}, [["m.shaft", "car.shaft"]])
    s.run(3.0)
    assert s.sim.model.crank[s.project.built.bound["car"]["wheel"], L.X_OMEGA] * 0.31 > 1.0


def test_narrow_intake_does_not_break_the_solver():
    raw = copy.deepcopy(load("single_450").raw)
    for p in raw["pipes"].values():
        if p["to"] == "iv1.port":
            p.update(diameter="20 mm", length="300 mm")
    raw["run"] = {"rpm": "6000 rpm"}
    s = Session(build_project(raw), 24000.0)
    s.run(0.6)
    assert s.engine()["imep"] > 0


@pytest.mark.parametrize("share", ["0%", "100%"])
def test_branch_at_the_very_end_of_a_pipe(share):
    s = session({"a": {"type": "supply", "pressure": "0.5 bar"}, "c1": {"type": "cap"}, "c2": {"type": "cap"}}, {"p": {"from": "c1.port", "to": "c2.port", "length": 1.0, "diameter": 0.04}, "f": {"from": "a.port", "to": f"p@{share}", "length": 0.3, "diameter": 0.04}})
    s.run(0.4)
    assert s.sim.pipe_state("p")["p"].mean() > 1.4e5


def test_free_valve_opens_once_per_cycle_for_as_long_as_it_says():
    s = session({"k": {"type": "crankshaft"}, "d": {"type": "dyno", "speed": "3000 rpm"}, "a": {"type": "supply", "pressure": "0.2 bar"}, "v": {"type": "valve", "role": "free", "opens": "100 deg", "closes": "300 deg", "dynamics": False}},
                {"p": {"from": "a.port", "to": "v.port", "length": 0.3, "diameter": 0.03}, "q": {"from": "v.seat", "to": [900, 0], "length": 0.3, "diameter": 0.03}}, [["k.out", "d.shaft"]])
    lift, k = [], s.project.built.bound["v"]["valve"]
    for _ in range(int(0.04 * s.rate)):
        s.sim.run(frames=1)
        lift.append(s.sim.model.valves_f[k, L.VF_NOW] > 1e-7)
    lift = np.array(lift)
    assert np.count_nonzero(np.diff(lift.astype(int)) == 1) == 1 and lift.mean() * 720 == pytest.approx(200, abs=12)


def test_locked_clutch_holds():
    s = session({"m": {"type": "motor", "demand": 1.0, "torque": "50 Nm"}, "k": {"type": "clutch", "torque": "400 Nm"}, "f": {"type": "flywheel", "inertia": 0.1}}, {"p": {"from": [0, 0], "to": [100, 0], "length": 0.3, "diameter": 0.03}}, [["m.shaft", "k.a"], ["k.b", "f.a"]], rate=14000.0)
    s.run(1.0)
    w = np.sort(np.abs(s.sim.model.crank[1:3, L.X_OMEGA])) * RPM
    assert w[0] > 500 and w[1] - w[0] < 20


def test_mistakes_are_named():
    pipe = {"p": {"from": [0, 0], "to": [100, 0], "length": 0.3, "diameter": 0.03}}
    assert any("larger than" in t for t in problems({"c": {"type": "cylinder", "cycle": "two-stroke"}, "k": {"type": "crankshaft"}, "v": {"type": "volume", "volume": "300 cc"}}, pipe, [["c.crank", "k.pins"], ["c.under", "v.port:0.1"]]))
    assert problems({"c": {"type": "cylinder", "cycle": "two-stroke"}, "k": {"type": "crankshaft"}}, pipe, [["c.crank", "k.pins"], ["c.under", "c.side:0.5"]])
    assert problems({"b": {"type": "knob"}, "v": {"type": "valve"}}, pipe, [["b.out", "v.cam"]])
    assert not problems({"m": {"type": "motor", "demand": -1.0}, "f": {"type": "flywheel"}}, pipe, [["m.shaft", "f.a"]])


def test_every_table_has_room_for_its_columns():
    """The kernels do not check array bounds: a column past the end would overwrite other memory."""
    import re
    from pathlib import Path

    text = Path(L.__file__).read_text(encoding="utf-8")
    groups = [(re.findall(r"[A-Z][A-Z0-9_]*", names), int(n)) for names, n in re.findall(r"^\(([A-Z][A-Z0-9_,\s#:;a-z.]*?)\) = range\((\d+)\)", text, re.M | re.S)]
    size = {}
    for const, prefix in (("NNI", "NI_"), ("NNF", "NF_"), ("NPI", "PI_"), ("NPF", "PF_"), ("NVI", "VI_"), ("NVF", "VF_"), ("NKI", "K_"), ("NKF", "KF_"), ("NCI", "CI_"), ("NCF", "CF_"), ("NX", "X_"), ("ND", "D_"), ("NGEO", "G_"),
                          ("NTI", "TI_"), ("NTF", "TF_"), ("NLI", "LI_"), ("NLF", "LF_"), ("NQI", "QI_"), ("NQF", "QF_"), ("NJI", "JI_"), ("NJF", "JF_"), ("NR", "R_")):
        if hasattr(L, const):
            top = max(v for k, v in vars(L).items() if k.startswith(prefix) and isinstance(v, int) and not k[len(prefix):].startswith("_"))
            size[const] = top
            extra = 4 if const in ("NPF", "NKF") else 1  # the last entry holds four filter states
            assert getattr(L, const) >= top + extra, const
    assert len(size) >= 10 and groups


PIPE = {"p": {"from": [0, 0], "to": [100, 0], "length": 0.3, "diameter": 0.03}}


class Window:
    """The live thread without its loop: commands go in, messages come out."""

    def __init__(self, raw):
        from gascoustic.gui.live import Live
        from gascoustic.parts.text import to_yaml

        self.out = []
        self.live = Live(self.out.append)
        self.live.do_open_text(to_yaml(raw))

    @property
    def m(self):
        return self.live.session.sim.model


def test_edits_survive_a_rebuild():
    raw = copy.deepcopy(load("single_450").raw)
    w = Window(raw)
    dyno = next(k for k, p in raw["parts"].items() if p["type"] == "dyno")
    crank = next(k for k, p in raw["parts"].items() if p["type"] == "crankshaft")
    inj = next(k for k, p in raw["parts"].items() if p["type"] == "injector")
    w.live.do_param(dyno, "speed", "4000 rpm")
    assert w.m.ctrl[L.U_RPM] == pytest.approx(4000)
    w.live.do_param(crank, "redline", "9000 rpm")
    w.live.do_param("exhaust1", "length", "600 mm")  # any other rebuild afterwards
    assert w.m.ctrl[L.U_LIMIT] == pytest.approx(9000 * 1.03) and w.m.ctrl[L.U_RPM] == pytest.approx(4000)
    w.live.do_param(inj, "lambda", 1.2)
    w.live.do_param("exhaust1", "length", "610 mm")
    assert w.m.inj_f[0, L.JF_LAMBDA] * w.m.ctrl[L.U_LAMBDA] == pytest.approx(1.2)
    w.live.do_param(dyno, "hold", False)
    assert w.m.crank[0, L.X_MODE] == L.MODE_FREE
    w.live.do_set("throttle", 0.4)  # a slider that was moved stays where it is
    w.live.do_param("exhaust1", "length", "620 mm")
    assert w.m.ctrl[L.U_THROTTLE] == pytest.approx(0.4)


def test_level_of_detail_while_the_drawing_has_a_mistake():
    w = Window(copy.deepcopy(load("single_450").raw))
    w.live.do_param("cyl1", "bore", "9 furlong")
    w.out.clear()
    w.live.do_detail(20000)
    assert not [m for m in w.out if isinstance(m, dict) and m["type"] == "error"] and w.live.session.rate == 20000


def test_parts_with_numbers_as_names():
    from gascoustic.gui.live import Live

    out = []
    live = Live(out.append)
    live.do_open_text("name: n\nparts:\n  1: {type: volume, at: [0, 0]}\npipes:\n  2: {from: '1.port:0.2', to: [300, 0], length: 300 mm, diameter: 30 mm}\n")
    live.do_param("1", "volume", "3 L")
    live.do_param("2", "length", "400 mm")
    assert not [m for m in out if isinstance(m, dict) and m["type"] == "error"] and live.session.net.get_pipe("2").length == pytest.approx(0.4)


def test_geared_dyno_and_its_live_slider():
    s = session({"m": {"type": "motor"}, "g": {"type": "gear", "ratio": 0.5}, "d": {"type": "dyno", "speed": "3000 rpm"}}, PIPE, [["m.shaft", "g.a"], ["g.b", "d.shaft"]])
    s.run(0.3)
    row, x = s.project.built.builder.row(s.project.built.model.parts["d"])
    assert s.sim.model.crank[row, L.X_OMEGA] * abs(x) * RPM == pytest.approx(3000, rel=0.01)
    kind, name, scale = s.project.built.live["d", "speed"]
    s.sim.set(name, 4000 * scale)
    s.run(0.4)
    assert s.sim.model.crank[row, L.X_OMEGA] * abs(x) * RPM == pytest.approx(4000, rel=0.01)


def test_clutch_readings_behind_a_gear():
    s = session({"m": {"type": "motor", "demand": 1.0, "torque": "20 Nm"}, "g": {"type": "gear", "ratio": 0.5}, "k": {"type": "clutch"}, "f": {"type": "flywheel", "inertia": 5}}, PIPE, [["m.shaft", "g.a"], ["g.b", "k.a"], ["k.b", "f.a"]],
                probes=[{"id": "n", "part": "k", "quantity": "speed"}, {"id": "t", "part": "k", "quantity": "torque"}])
    s.run(0.5)
    b = s.run(0.1)
    motor = s.sim.model.crank[s.project.built.bound["m"]["rotor"], L.X_OMEGA] * RPM * abs(s.project.built.bound["m"].get("ratio", 1.0))
    assert s.probe_signal(b, "n")[0][-1] == pytest.approx(0.5 * motor, rel=0.03)
    assert abs(np.mean(s.probe_signal(b, "t")[0])) == pytest.approx(40, rel=0.1)  # half the speed, twice the torque


@pytest.mark.parametrize("rod", ["crank_a", "crank_b"])
def test_opposed_pistons_on_one_crank_push_it(rod):
    s = session({"c": {"type": "opposed_cylinder"}, "k": {"type": "crankshaft", "inertia": 0.05}}, PIPE, [[f"c.{rod}", "k.pins"]], run={"rpm": "1500 rpm", "mode": "free"})
    s.sim.set("starter", 0.0, now=True)
    seen = []
    for _ in range(40):
        s.run(0.002)
        seen.append(s.sim.rpm)
    assert max(seen) - min(seen) > 20  # the gas between the pistons slows and drives the shaft


def test_camshaft_takes_its_time():
    raw = copy.deepcopy(load("single_450").raw)
    raw["parts"]["intake_cam"]["response"] = "200 ms"
    s = Session(build_project(raw), 16000.0)
    slot = s.net.controls["intake_cam.shift"]["slot"]
    s.sim.set("intake_cam.shift", 20.0)
    s.run(0.05)
    early = s.sim.model.ctrl_f[slot]
    s.run(1.0)
    assert 1 < early < 8 and s.sim.model.ctrl_f[slot] == pytest.approx(20, abs=0.5)


def test_rotary_valve_behind_an_odd_gear_keeps_its_rhythm():
    s = session({"k": {"type": "flywheel"}, "d": {"type": "dyno", "speed": "3000 rpm"}, "g": {"type": "gear", "ratio": 0.7}, "a": {"type": "supply", "pressure": "0.2 bar"}, "v": {"type": "rotary_valve"}},
                {"p": {"from": "a.port", "to": "v.in", "length": 0.3, "diameter": 0.03}, "q": {"from": "v.out", "to": [900, 0], "length": 0.3, "diameter": 0.03}}, [["d.shaft", "k.a"], ["k.b", "g.a"], ["g.b", "v.shaft"]])
    k, opened = s.project.built.bound["v"]["valve"], []
    was = False
    for _ in range(int(0.7 * s.rate)):
        s.sim.run(frames=1)
        now = s.sim.model.valves_f[k, L.VF_NOW] > 1e-7
        if now and not was:
            opened.append(s.sim.time)
        was = now
    gaps = np.diff(opened)[1:]  # it may have started open
    assert len(gaps) > 8 and np.ptp(gaps) < 3 / s.rate


def test_turbine_spun_too_fast_gives_the_gas_what_it_takes():
    s = session({"a": {"type": "supply", "pressure": "0.1 bar", "temperature": "600 degC"}, "t": {"type": "turbine"}, "d": {"type": "dyno", "speed": "90000 rpm"}}, {"p": {"from": "a.port", "to": "t.in", "length": 0.3, "diameter": 0.05, "wall": "none"}, "q": {"from": "t.out", "to": [900, 0], "length": 0.3, "diameter": 0.05, "wall": "none"}}, [["t.shaft", "d.shaft"]])
    s.run(0.4)
    m, shaft, gas = s.sim.model, [], []
    for _ in range(400):
        s.sim.run(frames=1)
        shaft.append(m.turbo_f[0, L.TF_TORQUE] * m.turbo_f[0, L.TF_SPEED])
        gas.append(-m.necks_f[0, L.KF_DH] * max(m.necks_f[0, L.KF_MDOT], 0) * m.turbo_f[0, L.TF_MECH])
    assert np.mean(shaft) == pytest.approx(np.mean(gas), rel=0.05)


def test_compressor_at_rest_moves_no_air():
    s = session({"c": {"type": "compressor"}}, {"p": {"from": [0, 0], "to": "c.in", "length": 0.4, "diameter": 0.05}, "q": {"from": "c.out", "to": [900, 0], "length": 0.4, "diameter": 0.05}})
    s.run(0.6)
    assert abs(s.sim.pipe_state("p")["u"].mean()) < 0.02


def test_live_view_needs_one_step_per_sample():
    """Two steps where 1.02 would do made a slow laptop fall behind, and the sound broke up."""
    s = Session(load("v8_flatplane"), 12000.0, live=True)
    s.sim.set("rpm", 5600, now=True)
    s.sim.model.crank[0, L.X_OMEGA] = 5600 / RPM
    s.run(0.2)
    before = s.sim.total_steps
    s.sim.run(frames=600)
    assert (s.sim.total_steps - before) / 600 < 1.15


def test_live_grid_gives_the_same_torque():
    found = []
    for rate, live in ((32000.0, False), (8000.0, True)):
        s = Session(load("i4_2.0"), rate, live=live)
        s.sim.set("rpm", 4000, now=True)
        s.sim.model.crank[0, L.X_OMEGA] = 4000 / RPM
        s.run(0.6)
        found.append(np.mean([(s.run(0.03), s.engine()["torque"])[1] for _ in range(8)]))
    assert found[1] == pytest.approx(found[0], rel=0.04)


@pytest.mark.parametrize("name", ["single_450", "flute"])
def test_live_thread_survives_restless_hands(name):
    import time

    from gascoustic.gui.live import Live

    out = []
    live = Live(out.append)
    live.clients = 1
    live.start()
    live.post({"cmd": "file", "source": name})
    stream = lambda: sum(not isinstance(m, dict) for m in list(out))  # noqa: E731
    end = time.monotonic() + 240  # the first start may have to compile
    while stream() < 5 and time.monotonic() < end:
        time.sleep(0.05)
    pipe = next(iter(live.project.raw["pipes"]))
    for k in range(40):
        live.post([{"cmd": "param", "id": pipe, "key": "diameter", "value": f"{30 + k / 4} mm"}, {"cmd": "listen", "kind": "mic", "id": 0}, {"cmd": "probe_add", "quantity": "sound", "pipe": pipe, "x": 0.01},
                   {"cmd": "detail", "rate": 12000 if k % 8 else 16000}, {"cmd": "pause", "value": k % 10 < 5}][k % 5])
        time.sleep(0.02)
    live.post({"cmd": "pause", "value": False})
    while (live.todo or not live.q.empty()) and time.monotonic() < end:
        time.sleep(0.05)
    time.sleep(0.5)
    n = stream()
    time.sleep(1.0)
    assert stream() > n + 20 and not [m for m in out if isinstance(m, dict) and m["type"] == "error"]
    live.quit = True


def test_only_the_newest_slider_value_counts():
    from gascoustic.gui.live import same_target

    a = {"cmd": "param", "id": "p", "key": "length", "value": 1}
    assert same_target(a, {**a, "value": 2}) and not same_target(a, {**a, "key": "diameter"}) and not same_target({"cmd": "restart"}, {"cmd": "restart"})
