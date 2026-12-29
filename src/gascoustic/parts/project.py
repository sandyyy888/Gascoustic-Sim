"""From a description made of parts to something that can run: probes, sensors, microphones, live data."""
from __future__ import annotations

import difflib
import math

import numpy as np

from ..audio.mic import make_microphone
from ..net import layout as L
from ..units import UNITS, ConfigError, Spec, parse
from .build import Builder, Built
from .library import PIPE
from .model import Issue, Model, Place
from .signals import Program

RPM = 30 / math.pi
NODE_KINDS = {"pressure", "temperature", "density", "gas1", "gas2", "sound"}


def compile_model(raw: dict, tolerance=0.0, seed=1) -> Built:
    """Check and build. Problems are in .model.issues; an error means the result must not be run."""
    model = Model(raw)
    b = Builder(model, tolerance, seed)
    built = b.build()
    built.builder = b
    if not model.parts and not model.pipes:
        model.info("The workbench is empty. Drag parts from the left onto it.")
    if not model.errors:
        add_probes(built)
        shells(built)
        built.program = Program(model, built.net, lambda p: sensor(built, p))
    return built


def signal_info(built, place: Place, quantity):
    """(label, dimension, unit) of a quantity at a pipe or part."""
    kind = PIPE if place.kind == "pipe" else built.model.parts[place.id].type
    table = {s[0]: s[1:] for s in kind.signals}
    table.setdefault("sound", ("Sound pressure", "pressure", "Pa"))
    if quantity not in table:
        hint = difflib.get_close_matches(quantity, list(table), 1)
        raise ConfigError(f"'{quantity}' cannot be measured there" + (f"; did you mean '{hint[0]}'?" if hint else "") + f" (possible: {', '.join(table)})")
    return table[quantity]


def measuring_point(built: Built, place: Place, quantity) -> dict:
    """Where the solver keeps a quantity: arguments for Network.probe()."""
    info = signal_info(built, place, quantity)
    if place.kind == "pipe":
        s = built.builder.segment(place.id, place.x)
        return {"pipe": s.net, "x": place.x - s.x0 + s.offset, "kind": quantity}
    p = built.model.parts[place.id]
    w = built.bound[p.id]
    tap = None
    ratio = abs(w.get("ratio", 1.0))
    row = w.get("rotor", -1)
    if p.type.id in ("crankshaft", "dyno", "flywheel", "gear"):
        row, ratio = built.builder.row(p, {"crankshaft": "pins", "dyno": "shaft"}.get(p.type.id, "a"))
        ratio = abs(ratio)
    if quantity in ("speed", "angle", "torque", "power") and (row >= 0 or "machine" in w):
        if quantity == "speed":
            tap = (L.A_ROT, row, L.X_OMEGA), ratio * RPM
        elif quantity == "angle":
            tap = (L.A_ROT, row, L.X_ANGLE), ratio
        elif quantity == "power":
            tap = (L.A_ROT, row, L.X_POWER), 1.0
        elif "machine" in w:
            tap = (L.A_TURBO, w["machine"], L.TF_TORQUE), 1.0
        elif "load" in w:
            tap = (L.A_LOAD, w["load"], L.LF_NOW), 1.0
        elif "clutch" in w:
            tap = (L.A_CLUTCH, w["clutch"], L.QF_NOW), 1.0 / max(ratio, 1e-9)
        else:
            tap = (L.A_ROT, row, L.X_TAVG), 1.0 / max(ratio, 1e-9)
    elif quantity == "road_speed" and "wheel" in w:
        tap = (L.A_ROT, w["wheel"], L.X_OMEGA), p["wheel_radius"]
    elif quantity == "gear" and "wheel" in w:
        tap = (L.A_CTRL, built.net.controls[f"{p.id}.gear"]["slot"], 0), 1.0
    elif "machine" in w and quantity in ("efficiency", "pressure_ratio", "surge"):
        tap = (L.A_TURBO, w["machine"], {"efficiency": L.TF_EFF, "pressure_ratio": L.TF_PR, "surge": L.TF_SURGE}[quantity]), *((1 / 0.6, -0.4 / 0.6) if quantity == "surge" else (1.0,))
    elif quantity in ("mass_flow", "pressure_ratio") and "neck" in w:
        tap = (L.A_NECK, w["neck"], L.KF_MDOT if quantity == "mass_flow" else L.KF_PR), 1.0
    elif quantity == "mass_flow" and "mouth" in w:
        return {"pipe": w["mouth"][0], "x": w["mouth"][1], "kind": "mass_flow"}
    elif quantity in ("lift", "area", "seating") and "valve" in w:
        v = w["valve"]
        tap = (L.A_VALVE, v, {"lift": L.VF_X, "area": L.VF_NOW, "seating": L.VF_VSEAT}[quantity]), 1.0
    elif "cyl" in w and quantity in ("burned", "turbulent_speed", "knock", "side_force", "wall_heat"):
        tap = (L.A_CYL, w["cyl"], {"burned": L.CF_BURNED, "turbulent_speed": L.CF_UP, "knock": L.CF_KNOCK, "side_force": L.CF_SIDE, "wall_heat": L.CF_QNOW}[quantity]), 1.0
    elif quantity == "volume" and "node" in w:
        tap = (L.A_NODE, list(built.net.nodes).index(w["node"]), L.NF_V), 1.0
    elif quantity in NODE_KINDS:
        node = w.get("node")
        if node is None and place.port:
            node = built.builder.node(place.key)
        if node is None:
            node = next((built.builder.node((p.id, q.id)) for q in p.type.ports if q.kind == "gas"), None)
        if node is not None:
            return {"node": node, "kind": quantity}
    if tap is None:
        raise ConfigError(f"'{info[0]}' is not available for '{p.title}' as it is connected now")
    where, scale, offset = (*tap, 0.0)[:3]
    return {"tap": where, "kind": quantity, "scale": scale, "offset": offset, "dim": info[1]}


def shown_factor(dim, unit):
    f = UNITS.get(dim, {}).get(unit.lower().replace("²", "2").replace("³", "3")) if unit else 1.0
    if f is None:
        f = 1.0
    return f if isinstance(f, tuple) else (f, 0.0)


def add_probe(built: Built, id, place: Place, quantity="pressure", label=None):
    at = {"pipe": place.id, "x": place.x} if place.kind == "pipe" else {"part": place.id}
    name = built.model.pipes[place.id].label or place.id if place.kind == "pipe" else built.model.parts[place.id].title
    built.net.probe(id, **measuring_point(built, place, quantity), at=at,
                    label=label or (f"{name}, {place.x * 1e3:.0f} mm" if place.kind == "pipe" else name))


def add_probes(built: Built):
    m = built.model
    listed = m.raw.get("probes")
    for i, body in enumerate(listed or []):
        s = Spec(body, f"probes[{i}]")
        id = str(s.raw("id", f"probe{i + 1}"))
        s.where = f"probes.{id}"
        try:
            if s.has("pipe"):
                pid = str(s.raw("pipe"))
                place = m.place(f"{pid}@{s.raw('x', 0.0) if isinstance(s.raw('x', 0.0), str) else str(s.raw('x', 0.0)) + ' m'}", id, "x")
            else:
                part = str(s.raw("part") or s.raw("node") or "")
                if part not in m.parts:
                    raise ConfigError(f"there is no part named '{part}'" if part else "give either a pipe (with x) or a part")
                place = Place("port", part)
            if place.kind != "free":
                add_probe(built, id, place, str(s.raw("quantity", "pressure")), s.raw("label"))
            s.done()
        except ConfigError as e:
            m.issues.append(Issue("error", f"Probe '{id}': {e}", id))
    for p in m.parts.values():
        if p.type.id != "probe":
            continue
        place = next((b for a, b in m.links if a.id == p.id), None)
        if place is None:
            m.warn("is not placed on anything", p.id, "tip")
            continue
        try:
            add_probe(built, p.id, place, p["quantity"], p["name"] or None)
        except (ConfigError, ValueError) as e:
            m.error(str(e), p.id, "quantity")


def sensor(built: Built, p):
    """Function that reads what a sensor part measures, in the unit the library shows for it."""
    m, net = built.model, built.net
    place = next((b for a, b in m.links if a.key == (p.id, "tip")), None)
    if place is None:
        m.warn("is not mounted on anything", p.id, "tip")
        return lambda sim: 0.0
    try:
        q = measuring_point(built, place, p["quantity"])
        _, dim, unit = signal_info(built, place, p["quantity"])
    except ConfigError as e:
        m.error(str(e), p.id, "quantity")
        return lambda sim: 0.0
    k, off = shown_factor(dim, unit)
    if "tap" in q:
        (array, row, col), a, b = q["tap"], q["scale"], q["offset"]
        name = {L.A_NODE: "nodes_f", L.A_VALVE: "valves_f", L.A_NECK: "necks_f", L.A_CYL: "cyl_f", L.A_ROT: "crank", L.A_TURBO: "turbo_f", L.A_LOAD: "loads_f", L.A_CLUTCH: "links_f"}.get(array)
        if name is None:
            return lambda sim: float(sim.model.ctrl[row])
        return lambda sim: (float(getattr(sim.model, name)[row, col]) * a + b - off) / k
    kind = q["kind"]

    def read(sim):
        from ..session import quantity

        w = sim.model
        ch = np.zeros((1, L.PROBE_CH))
        if q.get("node") is not None:
            r = w.nodes_f[sim.node_names.index(q["node"])]
            ch[0] = r[L.NF_P], r[L.NF_T], r[L.NF_P] / (r[L.NF_R] * r[L.NF_T]), 0.0, r[L.NF_Y1], r[L.NF_Y2], r[L.NF_K]
            area = d = 0.0
        else:
            pipe = net.get_pipe(q["pipe"])
            i = pipe.start + min(max(int(q["x"] / pipe.h), 0), pipe.n - 1)
            s = w.S[:, i]
            y1, y2 = s[L.SP1] / s[L.RHO], s[L.SP2] / s[L.RHO]
            ch[0] = s[L.RHO] * float(net.fluid.R(y1, y2)) * s[L.TEM], s[L.TEM], s[L.RHO], s[L.MOM] / s[L.RHO], y1, y2, s[L.TKE] / s[L.RHO]
            d = float(pipe.diameter(q["x"]))
            area = pipe.channels * math.pi / 4 * d * d
        return (float(quantity(kind, ch, net.fluid, area, d)[0]) - off) / k

    return read


# --- names of live inputs ---------------------------------------------------------------------------------------
def find_control(net, name):
    """A live input by its full name (flap1.open), or by a part or setting name alone if that is clear."""
    if name in net.controls:
        return name
    hits = [c for c in net.controls if c.split(".")[0] == name] or [c for c in net.controls if c.split(".")[-1] == name]
    return hits[0] if len(hits) == 1 else None


# --- microphones ----------------------------------------------------------------------------------------------------
def openings(built: Built, sources):
    """(position, outward axis, side) of every opening. Exhaust ends sit at the origin and point back,
    the intake is 2.5 m ahead; without an engine everything is at the origin."""
    side = []
    for s in sources:
        q = next((p for p in built.net.pipes if p.id == s["label"]), None)
        if q is not None:
            side.append(q.group)
        else:
            part = s["label"].split(".")[0]
            hot = part in built.model.parts and any(built.builder.is_hot(built.builder.group((part, q.id))) for q in built.model.parts[part].type.ports if q.kind == "gas")
            side.append("exhaust" if hot else "intake")
    place = {}
    ex = [i for i, k in enumerate(side) if k == "exhaust"]
    if built.engine:
        for i, k in enumerate(side):
            if k == "exhaust":
                place[i] = ([0.0, (ex.index(i) - (len(ex) - 1) / 2) * 0.5, 0.0], [1, 0, 0])
            else:
                n = side[:i].count("intake") + side[:i].count("")
                place[i] = ([-2.5, 0.1 * n, 0.4], [-1, 0, 0])
    else:
        place = {i: ([0.0, 0.0, 0.0], [1, 0, 0]) for i in range(len(sources))}
    return place, side


def source_of(built, sources, name):
    """Openings that belong to a pipe or part of the drawing."""
    names = {name, *(s.net for s in built.segments.get(name, []))}
    return [k for k, s in enumerate(sources) if s["label"] in names or s["label"].split(".")[0] == name]


def shells(built: Built, most=6):
    """Hidden probes inside the bodies that let sound through their walls: mufflers and exhaust pipes."""
    net, found = built.net, []
    for p in built.model.parts.values():
        if p.type.id in ("absorber", "chamber_muffler"):
            q = max((q for q in net.pipes if q.id.startswith(f"{p.id}.")), key=lambda q: q.diameter(q.length / 2), default=None)
            if q is not None:
                found.append((p["shell"] * p["length"], {"pipe": q.id, "x": q.length / 2, "node": None}, p["shell"], p["thickness"], [-0.5, 0.0, 0.0]))
        elif p.type.id == "box_muffler":
            found.append((p["width"] * p["length"], {"pipe": None, "x": 0.0, "node": p.id}, p["width"], p["thickness"], [-0.5, 0.0, 0.0]))
    if built.engine:
        for id, d in built.model.pipes.items():
            q = next((q for q in net.pipes if q.id == id), None)
            if q is not None and q.group == "exhaust" and d["breakout"] > 0:
                D = float(q.diameter(q.length / 2))
                found.append((D * q.length * d["breakout"], {"pipe": id, "x": q.length / 2, "node": None}, D, d["thickness"], [-1.5 if q.a.valve >= 0 else -0.8, 0.0, 0.0], d["breakout"]))
    found.sort(key=lambda t: -t[0])
    net.hidden = [{"id": f"~wall{k}", **where, "kind": "pressure", "label": "", "shell": (D, t), "amount": amount[0] if amount else 1.0, "at": at} for k, (_, where, D, t, at, *amount) in enumerate(found[:most])]


def microphones(built: Built, sources):
    if not sources:
        return []
    m = built.model
    place, side = openings(built, sources)
    out = []

    solid = {q["id"]: q["at"] for q in built.net.hidden}
    if built.engine:
        solid["body"] = [-2.2, 0.0, 0.2]
    for i, s in enumerate(sources):
        s["front"] = side[i] != "exhaust" and built.engine

    def one(id, label, near, r, angle, height, position=None, ground=None):
        o, ax = np.zeros(3), np.array([1.0, 0, 0])
        if near:
            hit = source_of(built, sources, near)
            if not hit:
                raise ConfigError(f"microphone '{id}': no sound leaves at '{near}' (openings: {', '.join(s['label'] for s in sources)})")
            o, ax = np.array(place[hit[0]][0]), np.array(place[hit[0]][1])
        elif built.engine and "exhaust" in side:
            o = np.array(place[len(side) - 1 - side[::-1].index("exhaust")][0])
        a = math.radians(angle)
        pos = list(position) if position else (o + r * np.array([math.cos(a) * ax[0], math.sin(a), 0.0])).tolist()
        if height is not None:
            ground = pos[2] - height
        mic = make_microphone(id, pos, place, sources, ground, label or id)
        mic.distance = r or float(np.linalg.norm(np.array(pos)))
        for k, at in solid.items():
            far = [max(float(np.linalg.norm(np.array(pos) - at)), 0.3)]
            if ground is not None:
                far.append(float(np.linalg.norm(np.array(pos) - [at[0], at[1], 2 * ground - at[2]])))
            mic.others[k] = far
        out.append(mic)

    for i, body in enumerate(m.raw.get("microphones") or []):
        s = Spec(body, f"microphones[{i}]")
        id = str(s.raw("id", f"mic{i + 1}"))
        s.where = f"microphones.{id}"
        pos = [parse(x, "length", s._at("position")) for x in s.raw("position")] if s.has("position") else None
        if pos is not None and len(pos) != 3:
            raise ConfigError(f"{s._at('position')} needs three coordinates [x, y, z]")
        g = s.raw("ground")
        one(id, str(s.raw("label", id)), s.raw("near"), s.length("distance", 1.0), s.get("angle", "angle", 45.0), s.get("height", "length") if s.has("height") else None, pos,
            None if g is None else parse(g, "length", s._at("ground")))
        s.done()
    for p in m.parts.values():
        if p.type.id == "microphone":
            one(p.id, p["name"] if p["name"] != "Microphone" else f"{p['distance']:g} m from {p['near'] or 'the exhaust' if built.engine else p['near'] or 'the opening'}, {p['angle']:.0f} deg", p["near"], p["distance"], p["angle"], p["height"])
            out[-1].speed = p["pass_speed"]
    if not out:
        if built.engine and "exhaust" in side:
            one("tailpipe_mic", "0.5 m from the tailpipe, 45 deg", None, 0.5, 45.0, None)
            inn = next((i for i, k in enumerate(side) if k != "exhaust"), None)
            if inn is not None:
                y = place[inn][0]
                one("engine_bay", "0.5 m from the intake", None, 0, 0, None, [y[0] - 0.35, y[1] + 0.35, y[2]])
            one("behind_5m", "5 m behind, over asphalt", None, 0, 0, None, [5.0, 0.0 if side.count("exhaust") < 2 else 0.6, 0.9], -0.3)
        else:
            one("listener", "1 m away", None, 1.0, 45.0, None)
    return out


# --- live data for the window -------------------------------------------------------------------------------------------
def bound(built: Built):
    """Where the window finds the live data of every pipe and part. Call after the solver was set up."""
    net = built.net
    nodes = list(net.nodes)
    pipes, parts = {}, {}

    def cells(q, a, b):
        i0 = min(int(round(a / q.h)), q.n - 1)
        return [q.start + i0, max(int(round(b / q.h)) - i0, 1)]

    for id, seg in built.segments.items():
        p = built.model.pipes[id]
        rows = [cells(net.get_pipe(s.net), s.offset, s.offset + s.x1 - s.x0) for s in seg]
        prof = built.builder.shape(p)
        L_ = prof[-1][0]
        pipes[id] = {"cells": rows, "start": rows[0][0], "n": rows[0][1], "length": L_, "d": [round(float(np.interp(x, *zip(*prof))), 6) for x in np.linspace(0, L_, 13)], "channels": p["channels"]}
    for id, w in built.bound.items():
        d = {k: v for k, v in w.items() if k not in ("node", "pipes", "chambers", "mouth", "main")}
        if "node" in w:
            d["node"] = nodes.index(w["node"])
        if "chambers" in w:
            d["nodes"] = [nodes.index(n) for n in w["chambers"]]
        if "pipes" in w:
            d["cells"] = [[net.get_pipe(n).start, net.get_pipe(n).n, role] for n, role in w["pipes"]]
        if built.model.parts[id].type.id in ("crankshaft", "flywheel", "dyno", "gear", "vehicle") and "rotor" not in d:
            r, x = built.builder.row(built.model.parts[id], {"crankshaft": "pins", "dyno": "shaft", "vehicle": "shaft"}.get(built.model.parts[id].type.id, "a"))
            d.update(rotor=r, ratio=x)
        parts[id] = d
    return {"pipes": pipes, "parts": parts, "nodes": nodes, "valves": list(built.builder.valve_part), "rotors": list(range(1 + len(net.shafts)))}
