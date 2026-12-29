"""The professional tools, checked against answers that are known beforehand."""
import base64
import json
import math
import struct
import time
from pathlib import Path

import numpy as np
import pytest

from gascoustic.gui import jobs_tools
from gascoustic.net.linear import LinearResponse
from gascoustic.net.network import Network
from gascoustic.studio import calibrate as cal
from gascoustic.studio import geometry, settings, sound
from gascoustic.studio.acoustics import contours, transmission_loss, wave_diagram, way_out
from gascoustic.studio.analysis import analyse_cylinder
from gascoustic.studio.evaluate import Cancelled, chamber, description, evaluate, record_cycle, simulate, verify
from gascoustic.studio.optimise import Goal, cma_es, nelder_mead, optimise
from gascoustic.studio.studies import Factor, Study, latin_hypercube, load_table
from gascoustic.units import ConfigError

RATE = 16000.0


@pytest.fixture(scope="module")
def raw():
    return description("single_450")[0]


@pytest.fixture(scope="module")
def run(raw):
    return simulate(raw, {}, {"rpm": 5000}, rate=24000.0, smooth=True)


# --- settings, studies, optimiser ---------------------------------------------------------------------------
def test_settings_by_path_keep_the_text():
    raw, text, _ = description("i4_2.0")
    assert settings.get(raw, "exhaust.system[2].muffler.shell") == "150 mm"
    new = settings.patched(text, {"engine.bore": "88 mm", "exhaust.system[1].pipe.length": "1.1 m"})
    assert "bore: 88 mm" in new and "length: 1.1 m" in new and "# BTDC / ABDC" in new  # comments survive
    assert len(new.splitlines()) == len(text.splitlines())


def test_factors():
    assert Factor.of("engine.bore=82:90:2 mm").values == [82, 84, 86, 88, 90]
    assert Factor.of("x=0:1/3").values == [0, 0.5, 1] and Factor.of("fuel=gasoline,e85").values == ["gasoline", "e85"]
    F = [Factor.of("a=0:1"), Factor.of("b=10:20")]
    P = np.array(latin_hypercube(F, 20))
    assert sorted((P[:, 0] * 20).astype(int)) == list(range(20)) and P[:, 1].min() >= 10 and P[:, 1].max() <= 20


def test_study_continues_after_a_stop(raw, tmp_path):
    f, seen = tmp_path / "s.json", []
    s = Study(raw, ["throttle=0.4,1", "rpm=4000,7000"], ["torque"], rate=RATE)
    with pytest.raises(Cancelled):
        s.run(f, 1, lambda: len(seen) >= 2, lambda *a: seen.append(a))
    before = len(load_table(f).rows)
    seen.clear()
    t = s.run(f, 2, None, lambda *a: seen.append(a))
    assert 2 <= before < 4 and len(seen) == 4 - before and len(t.rows) == 4
    y = t.column("torque")
    assert y[2] > y[0] and y[3] > y[1]  # more throttle, more torque
    assert t.effects()["torque"]["effects"][0][0] in ("throttle", "rpm")
    with pytest.raises(ConfigError, match="bore"):
        Study(raw, ["engine.bor=80:90"])


def test_optimiser_finds_known_optima():
    f = lambda x: float(np.sum(100 * (4 * x[1:] - 2 - (4 * x[:-1] - 2) ** 2) ** 2 + (3 - 4 * x[:-1]) ** 2))  # noqa: E731  Rosenbrock, best at 0.75
    many = lambda X: [f(np.asarray(x)) for x in X]  # noqa: E731
    x, *_ = cma_es(many, 3, np.full(3, 0.2), 0.3, 3000, 1, tol=1e-6)
    x, *_ = nelder_mead(many, x, 0.02, 200, 1e-7)
    assert np.abs(x - 0.75).max() < 1e-4
    edge = lambda X: [(max(math.hypot(x[0] - 0.5, x[1] - 0.5) - 0.3, 0.0), float(x[0] + x[1])) for x in X]  # noqa: E731  a limit decides
    x, *_ = cma_es(edge, 2, np.full(2, 0.5), 0.3, 1500, 1, tol=1e-6)
    assert np.abs(x - (0.5 - 0.3 / math.sqrt(2))).max() < 1e-2


def test_goals_and_optimising_an_engine(raw):
    g = Goal.of("power >= 100 kW at rpm=6000")
    assert g.value == 1e5 and g.points == [{"rpm": 6000}] and len(Goal.of("max torque at rpm=3000:6000:1000").points) == 4
    b = optimise(raw, ["engine.compression_ratio=9:12"], ["max torque at rpm=5000"], 8, 2, RATE, polish=False)
    assert 10 < b.after.values[0] <= 12.5 and b.after.score <= b.before.score


# --- measurements ---------------------------------------------------------------------------------------------
def test_awkward_files():
    m = cal.read_measurement("# bench\nDrehzahl;Torque;Leistung\n1/min;lb-ft;PS\n3000;30,5;20\n4000;33;27,5\n")
    assert m.kind == "curve" and m.x.tolist() == [3000, 4000]
    assert m.y["torque"] == pytest.approx([41.352, 44.742], rel=1e-3) and m.y["power"] == pytest.approx([14710, 20226], rel=1e-3)
    c = cal.read_measurement("CA [deg] ; pcyl1 [bar]\n-10;12,5\n0;40,1\n", rpm=2000)
    assert c.kind == "cycle" and c.y["pressure"].tolist() == pytest.approx([12.5e5, 40.1e5]) and c.point == {"rpm": 2000}
    with pytest.raises(ConfigError, match="found the columns"):
        cal.read_measurement("a,b\n1,2\n")


def test_calibration_recovers_known_settings(monkeypatch):
    """Linear stand-in for the engine, so that hundreds of runs are free: truth, bad reading, honest intervals."""
    x, truth, rng = np.linspace(1, 10, 14), np.array([1.2, 1.7]), np.random.default_rng(0)
    model = lambda a, b: 100 * (a + 0.1 * b * np.sin(x))  # noqa: E731
    monkeypatch.setattr(cal, "_simulate_all", lambda raw, sets, *a, **k: [[{"torque": model(s["engine.a"], s["engine.b"])}] for s in sets])
    monkeypatch.setattr(cal, "verify", lambda *a, **k: None)
    raw, inside = {"engine": {"a": 1.0, "b": 1.0}}, 0
    for _ in range(60):
        f = cal.calibrate(raw, [cal.Measurement("curve", x, {"torque": model(*truth) + rng.normal(0, 1.5, 14)}, "t")], ["engine.a=0:3", "engine.b=0:4"])
        inside += int(np.all(np.abs(np.array(f.values) - truth) <= f.interval))
    assert inside >= 48  # both inside their 95 % interval at once
    y = model(*truth) + rng.normal(0, 1.0, 14)
    y[5] *= 1.3
    f = cal.calibrate(raw, [cal.Measurement("curve", x, {"torque": y}, "t")], ["engine.a=0:3", "engine.b=0:4"])
    assert f.values == pytest.approx(truth, rel=0.08) and any("contradicts" in w for w in f.warnings)


def test_calibration_of_a_real_model(raw):
    speeds, true = [4000.0, 6000.0, 8000.0], {"engine.intake_valves.cd": 0.7}
    rows = [evaluate(raw, true, {"rpm": r}, ("torque", "ve"), 24000.0, smooth=True) for r in speeds]
    m = cal.Measurement("curve", np.array(speeds), {k: np.array([r[k] for r in rows]) for k in ("torque", "ve")}, "bench")
    f = cal.calibrate(raw, [m], ["engine.intake_valves.cd=0.55:0.95"], 24000.0, 2)
    assert f.values[0] == pytest.approx(0.7, abs=0.015) and f.cost[1] < 0.01 * f.cost[0]


# --- cylinder and waves ---------------------------------------------------------------------------------------
def test_burn_rate_and_energy_from_pressure(run):
    a = analyse_cylinder(run.session)
    c, b = chamber(run.session, "cyl1"), a["burn"]
    assert a["imep"]["net"] == pytest.approx(c["imep"], rel=0.02)
    assert np.abs(b["burned"] - b["simulated"]).max() < 0.06 and b["total"] == pytest.approx(1, abs=0.02)
    e = a["balance"]
    assert sum(e[k] for k in ("work", "friction", "coolant", "unburned", "exhaust")) == pytest.approx(1) and 0.25 < e["exhaust"] < 0.5
    g = a["gas"]
    assert 11 < g["CO2"] < 14 and 3 < g["CO"] < 6 and g["O2"] < 0.1 and 200 < g["NO_ppm"] < 4000  # typical at lambda 0.88


def test_wave_diagram_shows_the_speed_of_sound():
    raw = {"nodes": {}, "pipes": [{"id": "tube", "from": "wall", "to": "wall", "length": "4 m", "diameter": "50 mm",
                                   "initial": {"pressure": 101325}}]}
    net = Network()
    net.pipe("tube", "wall", "wall", length=4.0, diameter=0.05, init={"p": [(0, 101425), (0.2, 101425), (0.3, 101325), (4, 101325)]})
    s = net.build(24000.0)
    r = s.run(frames=200, snap_every=1)
    p = net.get_pipe("tube")
    z = r.snaps[0][:, 0, p.start:p.start + p.n]
    x = p.h * (np.arange(p.n) + 0.5)
    i, j = np.searchsorted(x, (1.0, 2.5))
    lag = (np.argmax(z[:, j] > 101350) - np.argmax(z[:, i] > 101350)) / s.rate
    assert (x[j] - x[i]) / lag == pytest.approx(343.2, rel=0.02) and raw


def test_way_out_and_diagram(run):
    way = way_out(run.session.net, "cyl1")
    assert way[0] == "exhaust1" and way[-1] == "tailpipe"
    w = wave_diagram(record_cycle(run.session), way)
    assert w["z"].shape == (len(w["t"]), len(w["x"])) and w["z"].max() > 1.3e5 and w["pipes"][-1]["to"] == pytest.approx(w["x"][-1])


# --- silencers and sound -----------------------------------------------------------------------------------------
def test_transmission_loss_of_a_chamber():
    net = Network()
    for n in ("a", "b"):
        net.node(n, "junction")
    kw = {"acoustic_loss": 0.0}
    net.pipe("in", "wall", "a", length=1.0, diameter=0.05, **kw)
    net.pipe("c", "a", "b", length=0.3, diameter=0.16, **kw)
    net.pipe("out", "b", "ambient", length=0.7, diameter=0.05, **kw)
    f = np.array([100.0, 250, 480, 900])
    m, k = (0.16 / 0.05) ** 2, 2 * math.pi * f / float(net.fluid.sound_speed(293.15))
    assert LinearResponse(net).transmission_loss(f, "in", "out") == pytest.approx(10 * np.log10(1 + 0.25 * (m - 1 / m) ** 2 * np.sin(k * 0.3) ** 2), abs=0.02)


def test_absorptive_silencer_is_not_transparent():
    t = transmission_loss(description("i4_2.0")[0])
    at = lambda f: float(np.interp(f, t["f"], t["tl"]))  # noqa: E731
    assert t["outlet"] == "tailpipe" and at(1000) > 25 and at(1000) > at(200) > 0 and 1500 < t["limit"] < 4000


def test_loudness_and_orders():
    t = np.arange(48000) / 48000
    tone = lambda f, db: 2e-5 * 10 ** (db / 20) * math.sqrt(2) * np.sin(2 * np.pi * f * t)  # noqa: E731
    for f, db, sone in ((250, 80, 14.655), (1000, 60, 4.019), (4000, 40, 1.549)):  # ISO 532-1, test signals 2 to 4
        assert sound.loudness(tone(f, db), 48000)[0] == pytest.approx(sone, rel=0.03)
    N, spec = sound.loudness(tone(1000, 60), 48000)
    assert sound.sharpness(N, spec) == pytest.approx(1.0, abs=0.08)
    o, db = sound.orders(tone(100, 90), 48000, 3000, 6)
    assert o[np.argmax(db)] == 2 and db.max() == pytest.approx(90, abs=0.2)
    assert sound.third_octaves(tone(1000, 70), 48000)[16] == pytest.approx(70, abs=0.2)


def test_contours_of_a_cone():
    x = np.linspace(-1, 1, 40)
    (_, lines), = contours(x, x, np.hypot(x[:, None], x[None, :]), (0.5,))
    assert np.hypot(*np.concatenate(lines).T) == pytest.approx(0.5, abs=0.01)


# --- geometry from CAD ----------------------------------------------------------------------------------------------
def _bend(nseg=40, nphi=28, r0=20.0, r1=26.0, R=80.0):
    """Closed, tapered quarter bend, millimetres."""
    a = np.linspace(0, math.pi / 2, nseg + 1)
    ph = np.arange(nphi) * 2 * math.pi / nphi
    r = r0 + (r1 - r0) * a / a[-1]
    V = [[(R + r[i] * math.cos(q)) * math.cos(a[i]), (R + r[i] * math.cos(q)) * math.sin(a[i]), r[i] * math.sin(q)] for i in range(nseg + 1) for q in ph]
    F = []
    for i in range(nseg):
        for j in range(nphi):
            p, q = i * nphi + j, i * nphi + (j + 1) % nphi
            F += [(p, q, p + nphi), (q, q + nphi, p + nphi)]
    k = len(V)
    V += [[R, 0, 0], [0, R, 0]]
    F += [(k, (j + 1) % nphi, j) for j in range(nphi)] + [(k + 1, nseg * nphi + j, nseg * nphi + (j + 1) % nphi) for j in range(nphi)]
    return np.array(V, float), F, R * math.pi / 2


def _stl(V, F):
    return b"solid is a word many programs put here".ljust(80) + struct.pack("<I", len(F)) + b"".join(struct.pack("<12fH", 0, 0, 0, *V[list(t)].ravel(), 0) for t in F)


def test_pipe_from_cad(tmp_path):
    V, F, length = _bend()
    (tmp_path / "bend.stl").write_bytes(_stl(V, F))
    p = geometry.pipe_from_file(tmp_path / "bend.stl")
    assert p.length * 1e3 == pytest.approx(length, rel=0.002) and p.bend == pytest.approx(90, abs=3) and not p.note
    ends = sorted(p.diameter[[0, -1]] * 1e3)
    assert ends == pytest.approx([40, 52], rel=0.012) and p.volume == pytest.approx(math.pi * 0.0231**2 * length / 1e3, rel=0.02)
    obj = "".join("v {} {} {}\n".format(*v) for v in V) + "".join("f {} {} {}\n".format(*(i + 1 for i in t)) for t in F[:-56])  # both ends open
    (tmp_path / "skin.obj").write_text(obj)
    assert geometry.pipe_from_file(tmp_path / "skin.obj").length == pytest.approx(p.length, rel=0.002)
    (tmp_path / "bad.stl").write_text("solid nothing")
    with pytest.raises(ConfigError):
        geometry.pipe_from_file(tmp_path / "bad.stl")


# --- report, command line, window --------------------------------------------------------------------------------
def test_report(tmp_path):
    from gascoustic.studio.report import make_report

    raw = description("single_450")[0]
    raw["name"] = "<script>alert(1)</script>"
    t = make_report(raw, tmp_path / "r.html", rpm=5000, speeds=[4000, 6000], rate=RATE).read_text(encoding="utf-8")
    assert "Plausibility" in t and t.count("<svg") > 10 and "<script" not in t and "nan" not in t.lower().replace("nanum", "").split("<pre>")[0].split("base64")[0]


def test_commands(tmp_path, capsys):
    from gascoustic.cli import main

    assert main(["study", "single_450", "--vary", "rpm=4000,6000", "--read", "torque", "--rate", "16000", "-o", str(tmp_path / "s.csv")]) == 0
    assert (tmp_path / "s.csv").read_text().startswith("rpm,Torque [Nm]")
    assert main(["muffler", "i4_2.0", "-o", str(tmp_path / "t.csv")]) == 0 and main(["analyse", "single_450", "--rpm", "5000", "--rate", "16000"]) == 0
    out = capsys.readouterr().out
    assert "transmission loss" in out and "burning" in out
    assert main(["study", "single_450", "--vary", "engine.bor=1:2"]) == 2


class Window:
    """Stands in for the live thread behind the browser."""

    def __init__(self, text):
        self.text, self.session, self.job, self.quit, self.paused, self.got, self.posted = text, None, None, False, False, [], []

    def send(self, m):
        json.dumps(m, allow_nan=False)  # everything must be readable by the browser
        self.got.append(m)

    def post(self, m):
        self.posted.append(m)

    def ask(self, tool, wait=60, **args):
        self.got.clear()
        jobs_tools.start_tool(self, tool, **args)
        end = time.monotonic() + wait
        while time.monotonic() < end:
            m = next((q for q in list(self.got) if q["type"] == "tool" and q["state"] in ("done", "failed", "cancelled")), None)
            if m:
                return m
            time.sleep(0.01)
        raise TimeoutError(tool)


@pytest.fixture()
def window():
    return Window(description("single_450")[1])


def test_tools_answer_the_window(window):
    c = window.ask("context")["result"]
    assert c["engine"] and "engine.bore" in [n["path"] for n in c["numbers"]] and c["ends"] == ["exhaust1", "tailpipe"]
    m = window.ask("study", factors=["rpm=4000,6000"], outputs=["torque"], rate=RATE)
    assert m["state"] == "done" and len(m["result"]["rows"]) == 2 and m["result"]["rows"][0]["y"][0] > 30
    assert window.posted == [{"cmd": "pause", "value": False}]  # the live simulation goes on afterwards
    assert "engine.bor" in window.ask("study", factors=["engine.bor=1:2"])["text"]
    with pytest.raises(ValueError, match="unknown tool"):
        jobs_tools.start_tool(window, "nosuch")
    v = window.ask("volumes")["result"]["cylinders"][0]
    V = np.array(v["V"])
    assert V.max() - V.min() == pytest.approx(v["vdisp"], rel=0.01) and len(V) == 720


def test_a_running_tool_can_be_stopped(window):
    jobs_tools.start_tool(window, "study", factors=["rpm=3000:9000:100"], outputs=["torque"])
    with pytest.raises(ValueError, match="already running"):
        jobs_tools.start_tool(window, "study", factors=["rpm=3000"])
    jobs_tools.start_tool(window, "cancel")
    window.job.join(30)
    assert window.got[-1]["state"] == "cancelled"


BAD_NAMES = ["../../evil.csv", "..", "/etc/evil.csv", "..\\..\\evil.csv", "C:\\Windows\\evil.csv", "evil.csv/..", "con.csv", "a\x00b.csv", "x.csv:stream.csv", "", None, "evil.py", ".csv"]


@pytest.mark.parametrize("name", BAD_NAMES)
def test_uploads_stay_in_their_folder(name, tmp_path):
    box = tmp_path / "deep" / "box"
    box.mkdir(parents=True)
    try:
        f = jobs_tools._file({"name": name, "text": "rpm,torque\n1000,50\n"}, box)
    except ConfigError:
        f = None
    everything = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert everything == ([] if f is None else [f])  # nothing anywhere else
    if f is not None:
        assert f.resolve().parent == box.resolve() and f.name == "upload_0.csv"  # the sent name is not used at all


def test_uploads_are_limited(window, tmp_path, monkeypatch):
    monkeypatch.setattr(jobs_tools, "MAX_FILE", 1000)
    ok = {"name": "a.csv", "text": "rpm,torque\n1000,50\n2000,60\n"}
    for item in ({"name": "a.csv", "text": "1" * 1001}, {"name": "a.csv", "text": "\u20ac" * 900}, {"name": "a.stl", "b64": base64.b64encode(b"1" * 1001).decode()}):
        with pytest.raises(ConfigError, match="too large"):
            jobs_tools._file(item, tmp_path)
    for item in ({"name": "a.stl", "b64": "not base64!"}, {"name": "a.csv", "text": 5}, "a.csv", None):
        with pytest.raises(ConfigError):
            jobs_tools._file(item, tmp_path)
    assert not list(tmp_path.iterdir())
    assert window.ask("read_data", files=[ok] * 13)["state"] == "failed"
    r = window.ask("read_data", files=[ok, {"name": "../b.exe", "text": "x"}, "junk"])["result"]["files"]
    assert r[0]["kind"] == "curve" and "problem" in r[1] and "problem" in r[2]
    assert window.ask("compare", other="/etc/passwd")["state"] == "failed"  # only built-in examples by name


def test_window_modules_agree():
    """Every tool the page asks for exists, and the page loads the files that are there."""
    import re

    static = Path(jobs_tools.__file__).with_name("static")
    js = "".join((static / f).read_text(encoding="utf-8") for f in ("tools.js", "tools-live.js"))
    asked = set(re.findall(r"run\('(\w+)'", js))
    assert asked and asked <= set(jobs_tools.TOOLS), asked - set(jobs_tools.TOOLS)
    for f in ("tools.css", "tools-charts.js", "tools-live-worker.js", "tools-mount.js"):
        assert (static / f).stat().st_size > 500


def test_part_descriptions_need_no_engine():
    assert verify(description("flute")[0]).kind == "network"
