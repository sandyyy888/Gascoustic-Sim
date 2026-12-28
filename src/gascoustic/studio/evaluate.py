"""One description at one operating point: the building block of every study, fit and chart.

    run = simulate(raw, {"engine.bore": "88 mm"}, {"rpm": 4000, "throttle": 1.0})
    run.value("torque"), run.value("dba@tailpipe_mic"), run.value("exhaust1:30mm:temperature:max")

`evaluate` does the same and returns just the numbers. All values are SI; `Output` knows how to
show them. Everything that touches the solver's arrays is in this file.
"""
from __future__ import annotations

import copy
import difflib
import math
from dataclasses import dataclass, field

import numpy as np

from ..audio.signal import spl, spl_a
from ..config import QUANTITIES, Project, build_project
from ..net import layout as L
from ..session import UNITS, Block, Session
from ..units import ConfigError, parse
from . import settings

RATE = 24000.0

# name -> (label, unit shown, factor from SI, US unit, factor to it)
FIGURES = {
    "torque": ("Torque", "Nm", 1.0, "lb-ft", 0.737562),
    "power": ("Power", "kW", 1e-3, "hp", 1 / 745.69987),
    "bmep": ("Mean effective pressure", "bar", 1e-5, "psi", 1 / 6894.757),
    "imep": ("Indicated mean effective pressure", "bar", 1e-5, "psi", 1 / 6894.757),
    "fmep": ("Friction mean effective pressure", "bar", 1e-5, "psi", 1 / 6894.757),
    "bsfc": ("Fuel per kWh", "g/kWh", 1.0, "lb/hp-h", 1 / 608.2774),
    "fuel_kg_h": ("Fuel flow", "kg/h", 1.0, "lb/h", 2.204623),
    "ve": ("Volumetric efficiency", "%", 100.0, "%", 100.0),
    "residual": ("Residual gas", "%", 100.0, "%", 100.0),
    "pmax": ("Peak cylinder pressure", "bar", 1e-5, "psi", 1 / 6894.757),
    "tmax": ("Peak cylinder temperature", "K", 1.0, "K", 1.0),
    "t_exhaust": ("Temperature at exhaust opening", "K", 1.0, "K", 1.0),
    "knock": ("Knock index (1 = knocks)", "", 1.0, "", 1.0),
    "spark": ("Ignition before TDC", "deg", 1.0, "deg", 1.0),
    "ca50": ("Half burned after TDC", "deg", 1.0, "deg", 1.0),
    "misfires": ("Misfiring cylinders", "", 1.0, "", 1.0),
    "lambda": ("Air/fuel ratio, lambda", "", 1.0, "", 1.0),
    "rpm": ("Engine speed", "rpm", 1.0, "rpm", 1.0),
}
ALIASES = {"ignition": "spark", "peak_pressure": "pmax", "consumption": "bsfc", "speed": "rpm", "noise": "dba", "volumetric_efficiency": "ve",
           "fuel": "fuel_kg_h"}
SOUNDS = {"dba": ("Noise", "dB(A)"), "spl": ("Sound level", "dB"), "sone": ("Loudness", "sone"), "acum": ("Sharpness", "acum"),
          "pitch": ("Pitch", "Hz")}
STATS = {"mean": np.mean, "min": np.min, "max": np.max, "swing": np.ptp, "rms": lambda y: np.sqrt(np.mean((y - np.mean(y)) ** 2))}
SHOWN = {"Pa": ("kPa", 1e-3), "kg/s": ("g/s", 1e3)}
ENGINE_CONTROLS = ("rpm", "throttle", "spark", "lambda", "load", "ign", "fuel", "limit", "idle")


class Cancelled(Exception):
    """Raised inside a calculation when its owner asked it to stop."""


def check(cancel):
    if cancel is not None and cancel():
        raise Cancelled


@dataclass
class Output:
    """Something to read from a run: "torque", "dba@tailpipe_mic", "order2@tailpipe_mic",
    or a statistic of a probe, "exhaust_port:max" or "exhaust1:30mm:temperature:mean"."""

    text: str
    kind: str  # "figure", "sound", "order" or "probe"
    name: str
    place: str = ""  # microphone or probe
    order: float = 0.0
    label: str = ""
    unit: str = ""
    factor: float = 1.0
    us: tuple = ("", 1.0)

    @staticmethod
    def of(text) -> "Output":
        if isinstance(text, Output):
            return text
        t = str(text).strip()
        name, _, place = t.partition("@")
        name = ALIASES.get(name, name)
        if name in FIGURES and not place:
            a = FIGURES[name]
            return Output(name, "figure", name, "", 0, a[0], a[1], a[2], a[3:])
        if name in SOUNDS:
            a = SOUNDS[name]
            return Output(t, "sound", name, place, 0, a[0] + (f" at {place}" if place else ""), a[1], 1.0, (a[1], 1.0))
        if name.startswith("order") and name[5:].replace(".", "", 1).isdigit():
            return Output(t, "order", name, place, float(name[5:]), f"Engine order {float(name[5:]):g}" + (f" at {place}" if place else ""), "dB", 1.0, ("dB", 1.0))
        where, _, stat = t.rpartition(":")
        if where and stat in STATS:
            return Output(t, "probe", stat, where, 0, f"{stat.capitalize()} of {where}", "", 1.0)
        known = [*FIGURES, *SOUNDS, *ALIASES]
        near = difflib.get_close_matches(name, known, 1)
        raise ConfigError(f"unknown output '{t}'" + (f". Did you mean '{near[0]}'?" if near else "")
                          + ". Use a figure (torque, power, bsfc, ve, pmax, knock...), dba@MICROPHONE, order2@MICROPHONE, "
                          + "or PLACE:STATISTIC such as exhaust1:30mm:temperature:max")

    def show(self, value, us=False):
        """(number, unit) as people read it."""
        u, f = self.us if us and self.us[0] else (self.unit, self.factor)
        return (float("nan") if value is None else value * f), u


@dataclass
class Run:
    """A finished simulation of one operating point, with everything recorded on the way."""

    project: Project
    session: Session
    block: Block
    figures: dict
    point: dict
    cycles: int
    cache: dict = field(default_factory=dict)

    @property
    def rate(self):
        return self.session.rate

    @property
    def rpm(self):
        return self.figures.get("rpm", 0.0)

    def mic(self, id=""):
        """Index of a microphone; without a name the first one."""
        ids = [m.id for m in self.session.mics]
        if not ids:
            raise ConfigError("this description has no microphone")
        if not id:
            return 0
        if id not in ids:
            raise ConfigError(f"there is no microphone '{id}' (microphones: {', '.join(ids)})")
        return ids.index(id)

    def sound(self, id=""):
        return self.block.mics[self.mic(id)]

    def probe(self, place):
        """(signal, unit) of a probe or of a place that was asked for when the run was started."""
        id = place_id(self.session.net, place)
        if id not in self.block.probes:
            raise ConfigError(f"nothing was recorded at '{place}'")
        return self.session.probe_signal(self.block, id)

    def value(self, output):
        o = Output.of(output)
        if o.kind == "figure":
            if o.name not in self.figures:
                raise ConfigError(f"'{o.text}' needs an engine")
            return self.figures[o.name]
        if o.kind == "probe":
            y, u = self.probe(o.place)
            o.unit, o.factor = SHOWN.get(u, (u, 1.0))
            o.us = ("psi", 1 / 6894.757) if u == "Pa" else (o.unit, o.factor)
            return float(STATS[o.name](y))
        x = self.sound(o.place)
        if o.kind == "order":
            return order_level(x, self.rate, o.order * self.rpm / 60)
        if o.name == "dba":
            return float(spl_a(x, self.rate))
        if o.name == "spl":
            return float(spl(x))
        if o.name == "pitch":
            return pitch(x, self.rate)
        from .sound import loudness, sharpness

        if "sone" not in self.cache:
            self.cache["sone"] = {}
        if o.place not in self.cache["sone"]:
            self.cache["sone"][o.place] = loudness(x, self.rate)
        N, specific = self.cache["sone"][o.place]
        return N if o.name == "sone" else sharpness(N, specific)


# --- places and points -------------------------------------------------------------------------------
def place_id(net, text) -> str:
    """Probe id for "ID", "PIPE:X[:QUANTITY]" or "NODE[:QUANTITY]"; adds the probe if it is new."""
    text = str(text)
    ids = {p["id"] for p in net.probes}
    if text in ids:
        return text
    parts = text.split(":")
    quantity = "pressure"
    if len(parts) > 1 and parts[-1] in QUANTITIES:
        quantity = parts.pop()
    if parts[0] in net.nodes and len(parts) == 1:
        net.probe(text, node=parts[0], kind=quantity)
        return text
    pipes = {p.id: p for p in net.pipes}
    if parts[0] not in pipes:
        near = difflib.get_close_matches(parts[0], [*ids, *pipes, *net.nodes], 1)
        raise ConfigError(f"there is no probe, pipe or volume '{parts[0]}'" + (f". Did you mean '{near[0]}'?" if near else ""))
    p, x = pipes[parts[0]], parts[1] if len(parts) > 1 else "50%"
    pos = p.length * float(x.rstrip("% ")) / 100 if x.strip().endswith("%") else parse(x, "length", text)
    net.probe(text, pipe=p.id, x=min(max(pos, 0.0), p.length), kind=quantity)
    return text


def split(raw, overrides):
    """Separate changes of the description from live controls (names without a dot)."""
    desc, live = {}, {}
    variables = raw.get("variables") or {}
    for k, v in (overrides or {}).items():
        if any(c in k for c in ".["):
            desc[k] = v
        elif k in variables:
            desc[f"variables.{k}"] = v
        elif k in raw:
            desc[k] = v
        else:
            live[k] = v
    return desc, live


def hold(session, rpm):
    """Run the engine at a fixed speed, as on a dynamometer."""
    m = session.sim.model
    row = m.crank if m.crank.ndim == 1 else m.crank[0]
    session.sim.set("rpm", rpm, now=True)
    row[L.X_MODE] = 0
    row[L.X_OMEGA] = rpm * math.pi / 30


def start(raw, overrides=None, point=None, places=(), rate=RATE, smooth=False) -> tuple[Project, Session]:
    """Build a session at an operating point, not yet warmed up."""
    desc, live = split(raw, overrides)
    project = build_project(settings.changed(raw, desc) if desc else copy.deepcopy(raw), str(raw.get("name", "untitled")))
    if project.net is None:
        raise ConfigError("this tool works on engines and pipe networks, not on 2D fields")
    for text in places:
        place_id(project.net, text)
    s = Session(project, rate)
    s.auto = []  # a steady point: nothing moves by itself
    want = {**live, **(point or {})}
    if project.kind == "engine":
        hold(s, float(parse(want.pop("rpm", s.sim.get("rpm")), "rpm", "rpm")))
        if smooth:  # every cycle alike, for derivatives and fits
            s.sim.model.cyl_f[:, L.CF_COV] = 0.0
    for k, v in want.items():
        if k == "rpm":
            raise ConfigError("rpm needs an engine")
        try:
            s.sim.set(k, parse(v, "number", k), now=True)
        except ValueError as e:
            raise ConfigError(str(e)) from None
    return project, s


def cycle_frames(session) -> int:
    """Samples of one complete engine cycle at the current speed."""
    return max(int(round(session.rate * 60 * session.net.meta["nrev"] / max(session.sim.rpm, 60.0))), 16)


def simulate(raw, overrides=None, point=None, places=(), rate=RATE, cycles=4, seconds=0.0, smooth=False, cancel=None) -> Run:
    """Warm up, then record whole cycles (at least `cycles`, and at least `seconds`)."""
    check(cancel)
    project, s = start(raw, overrides, point, places, rate, smooth)
    s.warm_up()
    check(cancel)
    if project.kind != "engine":
        s.run(0.4)  # let a note settle
        b = s.run(max(seconds, 0.4))
        return Run(project, s, b, {}, dict(point or {}), 0)
    n = cycle_frames(s)
    k = max(int(cycles), math.ceil(seconds * s.rate / n), 1)
    blocks, rows = [], []
    for _ in range(k):
        blocks.append(s.run(n / s.rate))
        rows.append(s.engine())
        check(cancel)
    fig = {q: float(np.mean([r[q] for r in rows])) for q in rows[0]}
    return Run(project, s, Block.join(blocks), fig, dict(point or {}), k)


def needs(outputs):
    """(places to record, seconds to listen) for a list of outputs."""
    o = [Output.of(x) for x in outputs]
    return [x.place for x in o if x.kind == "probe"], 0.3 if any(x.kind in ("sound", "order") for x in o) else 0.0


def evaluate(raw, overrides=None, operating_point=None, outputs=("torque", "power"), rate=RATE, smooth=False, cancel=None) -> dict:
    """Simulate one description at one operating point; returns {output: value in SI units}.

    overrides: {setting path or live control: value}, for example {"engine.bore": "88 mm",
    "throttle": 0.5}. operating_point: live controls, for example {"rpm": 4000}.
    """
    places, seconds = needs(outputs)
    run = simulate(raw, overrides, operating_point, places, rate, 4, seconds, smooth, cancel)
    return {(o.text if isinstance(o, Output) else str(o)): run.value(o) for o in outputs}


# --- small sound measures -------------------------------------------------------------------------------
def order_level(x, rate, f):
    """Level of the component at frequency f, dB re 20 uPa (Hann window)."""
    x = np.asarray(x, float) - np.mean(x)
    w = np.hanning(len(x))
    z = np.sum(x * w * np.exp(-2j * np.pi * f * np.arange(len(x)) / rate)) * 2 / w.sum()
    return 20 * math.log10(max(abs(z) / math.sqrt(2), 1e-9) / 2e-5)


def pitch(x, rate):
    """Strongest tone below 5 kHz, Hz."""
    n = max(1 << 17, len(x))
    X = np.abs(np.fft.rfft((x - np.mean(x)) * np.hanning(len(x)), n))
    f = np.fft.rfftfreq(n, 1 / rate)
    m = (f > 20) & (f < 5000)
    return float(f[m][np.argmax(X[m])])


def unit_of(place_quantity):
    return UNITS.get(place_quantity, "")
