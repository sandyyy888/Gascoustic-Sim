"""Load a YAML description (or a named preset) into a ready-to-build project.

A file describes an engine, a free network of pipes and nodes, or a 2D field; all share probes,
microphones and automation. See docs/CONFIG.md for the full reference.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

import numpy as np
import yaml

from .audio.mic import make_microphone
from .gas.thermo import WorkingFluid, humid_air, make_mixture
from .net.network import End, Network, mixture_state
from .units import ConfigError, Spec, parse


class _Loader(yaml.SafeLoader):
    """YAML 1.1 turns NO, yes, on... into booleans, which would eat nitric oxide. Keep them text."""


_Loader.yaml_implicit_resolvers = {
    k: [(t, r) for t, r in v if t != "tag:yaml.org,2002:bool"] for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()}
_Loader.add_implicit_resolver("tag:yaml.org,2002:bool", __import__("re").compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))


@dataclass
class Project:
    name: str
    description: str
    kind: str  # "engine", "network" or "field"
    raw: dict
    net: Network | None = None
    mic_specs: list = field(default_factory=list)
    automation: list = field(default_factory=list)
    notes: dict = field(default_factory=dict)  # playable notes: name -> {control: value}
    settings: dict = field(default_factory=dict)
    field2d: dict | None = None

    def microphones(self, sources):
        return build_microphones(self.mic_specs, sources, self.kind, self.net)


def preset_names():
    root = resources.files("gascoustic").joinpath("presets")
    return sorted(p.name[:-5] for p in root.iterdir() if p.name.endswith(".yaml"))


def read_text(source) -> tuple[str, str]:
    """Text of a config given a path or a preset name."""
    p = Path(str(source))
    if p.suffix in (".yaml", ".yml") or p.exists():
        if not p.exists():
            raise ConfigError(f"file not found: {p}")
        return p.read_text(encoding="utf-8"), p.stem
    if str(source) in preset_names():
        return resources.files("gascoustic").joinpath("presets", f"{source}.yaml").read_text(encoding="utf-8"), str(source)
    import difflib

    hint = difflib.get_close_matches(str(source), preset_names(), 1)
    raise ConfigError(f"'{source}' is neither a file nor a preset." + (f" Did you mean '{hint[0]}'?" if hint else "")
                      + f" Presets: {', '.join(preset_names())}")


def load(source) -> Project:
    text, stem = read_text(source)
    return parse_text(text, stem)


def parse_text(text: str, stem="untitled") -> Project:
    try:
        data = yaml.load(text, Loader=_Loader)
    except yaml.YAMLError as e:
        raise ConfigError(f"the file is not valid YAML: {e}") from None
    if not isinstance(data, dict):
        raise ConfigError("the file must contain a mapping of settings")
    return build_project(data, stem)


def replace_block(text: str, key: str, lines: list[str]) -> str:
    """Swap one top-level list of a description for new entries, leaving everything else, comments
    included, as the user wrote it."""
    src = text.rstrip("\n").split("\n")
    a = next((i for i, ln in enumerate(src) if ln.startswith(f"{key}:")), None)
    new = [f"{key}:"] + [f"  - {ln}" for ln in lines] if lines else [f"{key}: []"]
    if a is None:
        return "\n".join(src + new) + "\n"
    b = a + 1
    while b < len(src) and (not src[b].strip() or src[b][0] in " \t-#"):
        b += 1
    while b > a + 1 and (not src[b - 1].strip() or src[b - 1].startswith("#")):
        b -= 1  # a comment or blank line in front of the next block belongs to that block
    return "\n".join(src[:a] + new + src[b:]) + "\n"


def probe_line(p: dict) -> str:
    """A pipe or node probe the way it is written in a description."""
    import json

    where = f"pipe: {json.dumps(p['pipe'])}, x: {p['x'] * 1e3:.1f} mm" if p.get("pipe") else f"node: {json.dumps(p['node'])}"
    return f"{{id: {json.dumps(p['id'])}, {where}, quantity: {p['kind']}, label: {json.dumps(p['label'], ensure_ascii=False)}}}"


def build_project(data: dict, stem="untitled") -> Project:
    s = Spec(data)
    name, desc = str(s.raw("name", stem)), str(s.raw("description", "")).strip()
    settings = s.sub("simulation")
    opts = {
        "sim_rate": settings.get("rate", "frequency", 48000.0, 4000, 2e6),
        "cfl": settings.get("cfl", "number", 0.92, 0.05, 1.0),
        "seed": int(settings.get("seed", "number", 1)),
        "loss_modes": int(settings.get("loss_modes", "number", 0)) or None,
        "flow_noise": settings.get("flow_noise", "number", 1.0, 0),
        "mixing": settings.flag("turbulent_mixing", True),
        "duration": settings.get("duration", "time", 0.0),
        "warmup": settings.get("warmup", "time", -1.0),
    }
    settings.done()
    if "field" in data:
        for k in ("field", "probes", "strokes", "ambient", "gas"):
            s.raw(k)
        s.done()
        return Project(name, desc, "field", data, settings=opts, field2d=data)
    if "engine" in data:
        from .engine.build import build_engine

        for k in ("intake", "exhaust", "run", "ambient"):
            s.raw(k)
        net = build_engine(Spec(data))
        s.used.add("engine")
        kind = "engine"
        if "network" in data:
            add_network(net, s.sub("network"))
    else:
        amb = s.sub("ambient")
        p, T = amb.positive("pressure", "pressure", 101325.0), amb.positive("temperature", "temperature", 293.15)
        rh = amb.get("humidity", "number", 0.0, 0, 1)
        amb.done()
        gas = s.raw("gas", "air")
        if isinstance(gas, (list, tuple)):
            comps = [humid_air(T, p, rh) if g == "air" else make_mixture(g) for g in gas]
            fluid = WorkingFluid(comps, [str(g) if isinstance(g, str) else f"gas{i}" for i, g in enumerate(gas)])
        else:
            fluid = WorkingFluid([humid_air(T, p, rh) if gas == "air" else make_mixture(gas)], ["air" if gas == "air" else str(gas)])
        net = Network(fluid, p, T, loss_modes=6)
        add_network(net, s, top=True)
        kind = "network"
    if opts["loss_modes"]:
        from .net.network import LOSS_MODES

        if opts["loss_modes"] not in LOSS_MODES:
            raise ConfigError("simulation.loss_modes must be 4, 6 or 8")
        net.loss_modes = opts["loss_modes"]
    net.mixing = opts["mixing"]
    net.flow_noise = opts["flow_noise"] if kind == "engine" else 0.0
    add_probes(net, s.raw("probes"), kind)
    mics = s.raw("microphones", [])
    auto = parse_automation(s.raw("automation", []), net)
    notes = {str(k): {str(c): parse(x, "number", f"notes.{k}.{c}") for c, x in v.items()} for k, v in (s.raw("notes", {}) or {}).items()}
    for k, v in notes.items():
        for c in v:
            if c not in net.controls:
                raise ConfigError(f"notes.{k}: there is no control named '{c}' (controls: {', '.join(net.controls)})")
    for i, item in enumerate(s.raw("score", []) or []):
        if not isinstance(item, (list, tuple)) or len(item) != 2 or str(item[0]) not in notes:
            raise ConfigError(f"score[{i}]: expected [note, seconds] with a note from notes, got {item!r}")
    s.done()
    return Project(name, desc, kind, data, net, mics, auto, notes, opts)


# --- free networks --------------------------------------------------------------------------------
def _end(net, s: Spec, key, pipe):
    """A pipe end: a node name, "open", "closed", or a block with a node and an opening."""
    v = s.raw(key)
    if v is None:
        raise ConfigError(f"{s._at(key)} is required: a node name, open or closed")
    e = Spec(v if isinstance(v, dict) else {"node": v}, s._at(key))
    node = str(e.raw("node"))
    if node == "closed":
        node = f"{pipe}:{key}"
        net.node(node, "wall")
    rad = e.raw("radiation")
    if node in ("open", "flanged"):
        rad = rad or ("flanged" if node == "flanged" else "unflanged")
        node = "ambient"
    if node not in net.nodes:
        raise ConfigError(f"{s._at(key)}: there is no node named '{node}' (nodes: {', '.join(net.nodes)})")
    valve = -1
    if e.has("opening"):
        valve = add_valve(net, e.sub("opening"))
    d = e.raw("direction")
    out = End(node, valve=valve, loss=e.get("loss", "number", 0.5, 0), radiation=rad,
              dir=tuple(parse(x, "number", e._at("direction")) for x in d) if d else None)
    e.done()
    return out


def add_valve(net, s: Spec):
    """An opening: fixed, following a live control, or a pressure-driven reed."""
    if s.has("reed"):
        r = s.sub("reed")
        tension = net.control(str(r.raw("tension_control")), r.get("tension", "number", 1.0, 0.05, 20), 0.2, 6, "Lip tension") if r.has("tension_control") else -1
        r.used.update(("tension", "tension_control"))
        k = net.valve("reed", 0.0, control=tension, frequency=r.positive("frequency", "frequency"), damping=r.get("damping", "number", 0.3, 0),
                      gain=r.get("lift_per_pascal", "number", None), rest=r.get("rest", "length", 0.0),
                      xmax=r.length("max_lift", 5e-3), width=r.length("width", 0.012))
        r.done()
        s.done()
        return k
    area = s.positive("area", "area", math.pi / 4 * s.length("diameter") ** 2 if s.has("diameter") else None)
    if s.has("control"):
        c = str(s.raw("control"))
        slot = net.control(c, s.get("initial", "number", 1.0, 0, 1))
        k = net.valve("control", area, control=slot, min=area * s.get("leak", "number", 0.0, 0, 1))
    else:
        k = net.valve("const", area)
    s.done()
    return k


def add_network(net: Network, s: Spec, top=False):
    nodes = s.sub("nodes")
    fluid = net.fluid
    for id, body in nodes.d.items():
        nodes.used.add(id)
        n = Spec(body if isinstance(body, dict) else {"type": body}, f"nodes.{id}")
        kind = n.choice("type", ("junction", "volume", "atmosphere", "wall"), "junction")
        kw = {"p": n.positive("pressure", "pressure", net.p), "T": n.positive("temperature", "temperature", net.T)}
        try:
            kw["Y1"], kw["Y2"] = mixture_state(fluid, n.raw("gas"))
        except ValueError as e:
            raise ConfigError(f"nodes.{id}.gas: {e}") from None
        if kind == "volume":
            kw["V"] = n.positive("volume", "volume")
            kw["hA"] = n.get("heat_loss", "number", 0.0, 0)
            kw["Tw"] = n.positive("wall_temperature", "temperature", net.T)
        elif n.has("volume"):
            kw["V"] = n.positive("volume", "volume")
        if n.has("blow"):  # a reservoir whose overpressure follows a control: a player's mouth, a fan
            b = n.sub("blow")
            full = b.positive("pressure", "pressure")
            kw["blow"] = (net.control(str(b.raw("control", "blow")), b.get("initial", "number", 1.0, 0, 10), 0, 3, "Blowing pressure", "kPa", full / 1e3),
                          full, kw["p"])
            kw["p"] += b.get("initial", "number", 1.0, 0, 10) * kw["blow"][1]
            b.done()
            if kind != "atmosphere":
                raise ConfigError(f"nodes.{id}: only an atmosphere node can have a blow control")
        pos = n.raw("position")
        if pos:
            kw["pos"] = [parse(x, "length", f"nodes.{id}.position") for x in pos]
        net.node(str(id), kind, **kw)
        n.done()
    for i, body in enumerate(s.raw("pipes", [])):
        p = Spec(body, f"pipes[{i}]")
        id = str(p.raw("id", f"pipe{i + 1}"))
        p.where = f"pipes.{id}"
        a, b = _end(net, p, "from", id), _end(net, p, "to", id)
        from .engine.build import EngineBuilder

        L, prof = EngineBuilder.geometry(p)
        init = Spec(p.raw("initial", {}), f"pipes.{id}.initial")
        ini = {}
        for key, k, dim in (("pressure", "p", "pressure"), ("temperature", "T", "temperature"), ("velocity", "u", "speed")):
            v = init.raw(key)
            if isinstance(v, list):
                ini[k] = [(parse(x, "length", init._at(key)), parse(y, dim, init._at(key))) for x, y in v]
            elif v is not None:
                ini[k] = parse(v, dim, init._at(key))
        if init.has("gas"):
            g = init.raw("gas")
            if isinstance(g, list):  # [[x, name], ...]: name fills the pipe from x onwards
                xs = [parse(x, "length", init._at("gas")) for x, _ in g] + [L]
                y1, y2 = [], []
                for j, (_, nm) in enumerate(g):
                    a1, a2 = mixture_state(fluid, nm)
                    for x in (xs[j], xs[j + 1] - 1e-6):
                        y1.append((x, a1)), y2.append((x, a2))
                ini["Y1"], ini["Y2"] = y1, y2
            else:
                ini["Y1"], ini["Y2"] = mixture_state(fluid, g)
        init.done()
        wall = p.raw("wall_temperature", "ambient")
        Tw = None if wall == "adiabatic" else net.T if wall == "ambient" else parse(wall, "temperature", p._at("wall_temperature"))
        dT = p.get("design_temperature", "temperature", 0.0)
        net.pipe(id, a, b, length=L, profile=prof, channels=int(p.positive("channels", "number", 1)),
                 roughness=p.get("roughness", "length", 5e-6, 0), wall_temperature=Tw,
                 friction=p.get("friction", "number", 1.0, 0), acoustic_loss=p.get("acoustic_loss", "number", 1.0, 0),
                 heat=p.get("heat", "number", 1.0, 0), bend_loss=0.3 * p.get("bends", "angle", 0.0, 0) / 90,
                 resistivity=p.get("packing", "resistivity", 0.0, 0), init=ini, design_temperature=dT or None,
                 dx=p.get("cell", "length", 0.0) or None, group=str(p.raw("group", "")),
                 path=[[parse(x, "length", "path"), parse(y, "length", "path")] for x, y in p.raw("path")] if p.has("path") else None)
        p.done()
    for i, body in enumerate(s.raw("holes", [])):
        h = Spec(body, f"holes[{i}]")
        id = str(h.raw("id", f"hole{i + 1}"))
        h.where = f"holes.{id}"
        a, b = str(h.raw("from")), str(h.raw("to", "open"))
        rad = None
        if b in ("open", "flanged"):
            rad, b = ("flanged" if b == "flanged" else "unflanged"), "ambient"
        for n in (a, b):
            if n not in net.nodes:
                raise ConfigError(f"holes.{id}: there is no node named '{n}'")
        d = h.length("diameter", 0.0) if h.has("diameter") else 0.0
        area = h.positive("area", "area", math.pi / 4 * d * d if d else None)
        valve = -1
        if h.has("control"):
            slot = net.control(str(h.raw("control")), h.get("initial", "number", 1.0, 0, 1))
            valve = net.valve("control", area, control=slot, min=0.0)
        elif h.has("reed"):
            valve = add_valve(net, Spec({"reed": h.raw("reed")}, f"holes.{id}"))
        kw = {}
        kind = "plain"
        if h.has("jet"):
            j = h.sub("jet")
            kind = "jet"
            full = j.positive("pressure", "pressure", 600.0)
            kw = dict(window=j.length("window"), channel=j.length("height"), offset=j.get("offset", "length", 0.0),
                      convection=j.positive("convection", "number", 0.4), full_pressure=full,
                      turbulence=j.get("turbulence", "number", 0.02, 0),
                      control=net.control(str(j.raw("control", "blow")), j.get("initial", "number", 1.0, 0, 10), 0, 6, "Blowing pressure", "Pa", full))
            lip = net.control(str(j.raw("lip_control", "lip")), j.get("lip", "number", 1.0, 0.2, 2), 0.3, 1.5, "Lips to edge", "mm", kw["window"] * 1e3)
            if lip != kw["control"] + 1:
                raise ConfigError(f"holes.{id}.jet: every jet needs its own 'control' and 'lip_control' names")
            j.done()
        net.neck(id, a, b, area, length=h.get("length", "length", 0.0, 0), cd=h.positive("cd", "number", 0.61 if kind == "jet" else 0.7),
                 valve=valve, radiation=rad, kind=kind, end_correction=h.get("end_correction", "number", 0.6, 0),
                 resistance=h.get("resistance", "number", 0.0, 0), **kw)
        h.done()
    for i, body in enumerate(s.raw("perforations", [])):
        h = Spec(body, f"perforations[{i}]")
        net.perforation(str(h.raw("a")), str(h.raw("b")), h.get("start_a", "length", 0.0), h.get("start_b", "length", 0.0),
                        h.length("length"), h.get("porosity", "number", 0.2, 0.001, 0.9), h.length("hole"), h.length("thickness", 1.5e-3))
        h.done()
    if not top:
        s.done()


# --- probes, microphones, automation --------------------------------------------------------------
def add_probes(net, items, kind):
    for i, body in enumerate(items or []):
        p = Spec(body, f"probes[{i}]")
        id = str(p.raw("id", f"probe{i + 1}"))
        p.where = f"probes.{id}"
        pipe, node = p.raw("pipe"), p.raw("node")
        if (pipe is None) == (node is None):
            raise ConfigError(f"probes.{id}: give either a pipe (with x) or a node")
        x = 0.0
        if pipe is not None:
            try:
                L = net.get_pipe(str(pipe)).length
            except ValueError as e:
                raise ConfigError(f"probes.{id}: {e}") from None
            v = p.raw("x", 0.0)
            x = L * float(v.rstrip("% ")) / 100 if isinstance(v, str) and v.strip().endswith("%") else parse(v, "length", p._at("x"))
            if not -1e-9 <= x <= L * (1 + 1e-9):
                raise ConfigError(f"probes.{id}.x = {v} is outside pipe '{pipe}' (length {L * 1e3:.0f} mm)")
        elif node not in net.nodes:
            raise ConfigError(f"probes.{id}: there is no node named '{node}'")
        q = p.choice("quantity", QUANTITIES, "pressure")
        net.probe(id, pipe=pipe and str(pipe), x=x, node=node, kind=q, label=str(p.raw("label", id)))
        p.done()
    if items is None and kind == "engine":
        first = net.cylinders[0]["node"]
        net.probe("cylinder", node=first, label="Rotor 1, first chamber" if net.meta.get("rotors") else "Cylinder 1 pressure")
        net.probe("exhaust_port", pipe="exhaust1", x=0.03, label="Exhaust port 1")
        net.probe("intake_port", pipe="intake1", x=net.get_pipe("intake1").length - 0.03, label="Intake port 1")
        t = net.get_pipe("tailpipe") if any(p.id == "tailpipe" for p in net.pipes) else net.pipes[-1]
        net.probe("tailpipe", pipe=t.id, x=0.5 * t.length, label="Tailpipe")


QUANTITIES = ("pressure", "sound", "temperature", "density", "velocity", "mach", "mass_flow", "total_pressure", "sound_speed",
              "gas1", "gas2", "dynamic_pressure", "reynolds")


def build_microphones(specs, sources, kind, net):
    """Microphones with positions relative to the sound sources; sensible defaults for engines."""
    if not sources:
        return []
    ex = [i for i, s in enumerate(sources) if net.get_pipe(s["label"]).group == "exhaust"] if kind == "engine" else []
    inn = [i for i in range(len(sources)) if i not in ex] if kind == "engine" else []
    place = {}
    if kind == "engine":  # exhaust exits at the origin pointing back (+x), intake 2.5 m ahead
        for k, i in enumerate(ex):
            place[i] = ([0.0, (k - (len(ex) - 1) / 2) * 0.5, 0.0], [1, 0, 0])
        for k, i in enumerate(inn):
            place[i] = ([-2.5, (k - (len(inn) - 1) / 2) * 0.1, 0.4], [-1, 0, 0])
    else:
        for i, s in enumerate(sources):
            place[i] = ([0.0, 0.0, 0.0], [1, 0, 0])
    custom = {}
    out = []
    if not specs:
        if kind == "engine":
            a = math.radians(45)
            y0 = place[ex[0]][0][1] if ex else 0.0
            y1 = place[ex[-1]][0][1] if ex else 0.0
            out.append(make_microphone("tailpipe_mic", [0.5 * math.cos(a), y1 + 0.5 * math.sin(a), 0.0], place, sources,
                                       label="0.5 m from the tailpipe, 45 deg"))
            if inn:
                yi = place[inn[0]][0]
                out.append(make_microphone("engine_bay", [yi[0] - 0.35, yi[1] + 0.35, yi[2]], place, sources, label="0.5 m from the intake"))
            out.append(make_microphone("behind_5m", [5.0, 0.0 if y0 == y1 else 0.6, 0.9], place, sources, ground=-0.3, label="5 m behind, over asphalt"))
        else:
            out.append(make_microphone("listener", [0.7, 0.7, 0.0], place, sources, label="1 m away"))
        return out
    for i, body in enumerate(specs):
        m = Spec(body, f"microphones[{i}]")
        id = str(m.raw("id", f"mic{i + 1}"))
        m.where = f"microphones.{id}"
        if m.has("position"):
            pos = [parse(x, "length", m._at("position")) for x in m.raw("position")]
            if len(pos) != 3:
                raise ConfigError(f"{m._at('position')} needs three coordinates [x, y, z]")
        else:
            r, a = m.length("distance", 1.0), math.radians(m.get("angle", "angle", 45.0))
            o = np.zeros(3)
            if m.has("near"):
                want = str(m.raw("near"))
                hit = [k for k, s in enumerate(sources) if s["label"] == want]
                if not hit:
                    raise ConfigError(f"{m._at('near')}: no sound source '{want}' (sources: {', '.join(s['label'] for s in sources)})")
                o, ax = np.array(place[hit[0]][0]), place[hit[0]][1]
                pos = (o + r * np.array([math.cos(a) * ax[0], math.sin(a), 0.0])).tolist()
            else:
                pos = [r * math.cos(a), r * math.sin(a), 0.0]
        g = m.raw("ground")
        out.append(make_microphone(id, pos, custom or place, sources, None if g is None else parse(g, "length", m._at("ground")), str(m.raw("label", id))))
        m.done()
    return out


def parse_automation(items, net):
    """Timed control moves: [{at: 1 s, control: throttle, value: 1, over: 0.2 s}, ...]."""
    from .net import layout as L

    known = set(net.controls) | (set(L.ENGINE_CONTROLS) if net.cylinders else set())
    out = []
    for i, body in enumerate(items or []):
        a = Spec(body, f"automation[{i}]")
        c = str(a.raw("control"))
        if c not in known:
            raise ConfigError(f"automation[{i}]: unknown control '{c}' (controls: {', '.join(sorted(known))})")
        out.append((a.get("at", "time", 0.0, 0), c, a.get("value", "number"), a.get("over", "time", 0.0, 0)))
        a.done()
    return sorted(out)
