"""Turn parts, pipes and links into the network the solver works on.

Every gas port is a terminal. Links and shared pipe ends join terminals into groups; each group
becomes one node of the network: a cylinder, a volume, the open air, or a plain meeting point. Parts
with an inlet and an outlet become necks between two nodes or short chains of pipes. Rotating ports are
joined the same way, with their gear ratios, into shafts.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from ..gas.thermo import WorkingFluid, humid_air, make_mixture
from ..net import layout as L
from ..net.network import NTAB, End, Network, mixture_state
from ..units import ConfigError, Spec
from . import maps
from .chamber3d import Box
from .model import Model, Part, PipeDef, Place

EDGES = {"sharp": 0.5, "rounded": 0.1, "bell": 0.02}
FRICTION = {"four-stroke": (0.35e5, 0.005, 9.0e3, 90.0), "two-stroke": (0.15e5, 0.004, 5.5e3, 60.0), "rotary": (0.28e5, 0.003, 9.0e3, 40.0)}
PERIOD = {"four-stroke": 720.0, "two-stroke": 360.0, "six-stroke": 1080.0}
AIR = "ambient"
# which side of the engine a pipe belongs to is found by walking away from these ports
HOT = {("rotor", "exhaust"), ("turbine", "in"), ("turbine", "out"), ("catalyst", "in"), ("filter_dpf", "in")}
COLD = {("rotor", "intake"), ("compressor", "in"), ("compressor", "out"), ("blower", "in"), ("blower", "out"), ("throttle", "in"), ("throttle", "out"),
        ("carburettor", "in"), ("carburettor", "out"), ("air_filter", "in"), ("air_filter", "out")}
SAME_NODE = {"collector": ("in", "out"), "resonator": ("in", "out"), "quarter_wave": ("in", "out"), "cylinder": ("head", "side", "side2"), "opposed_cylinder": ("bore_side", "bore_side2"),
             "x_pipe": ()}
THROUGH = {"throttle": ("in", "out"), "flap": ("in", "out"), "orifice": ("in", "out"), "relief_valve": ("in", "out"), "reed_valve": ("in", "out"),
           "rotary_valve": ("in", "out"), "compressor": ("in", "out"), "turbine": ("in", "out"), "blower": ("in", "out"), "carburettor": ("in", "out"),
           "cooler": ("in", "out"), "air_filter": ("in", "out"), "catalyst": ("in", "out"), "filter_dpf": ("in", "out"), "absorber": ("in", "out"),
           "chamber_muffler": ("in", "out"), "box_muffler": ("in", "out"), "valve": ("seat", "port"), "piston_port": ("cylinder", "port")}


# --- small helpers ------------------------------------------------------------------------------------
class Union:
    """Sets of things that belong together, each with a ratio to the first of its set."""

    def __init__(self):
        self.up, self.r = {}, {}

    def add(self, k):
        if k not in self.up:
            self.up[k], self.r[k] = k, 1.0
        return k

    def find(self, k):
        self.add(k)
        r = 1.0
        while self.up[k] != k:
            r *= self.r[k]
            k = self.up[k]
        return k, r

    def join(self, a, b, ratio=1.0):
        """b turns `ratio` times as fast as a. False if that contradicts what is known."""
        (ra, xa), (rb, xb) = self.find(a), self.find(b)
        if ra == rb:
            return abs(xb - xa * ratio) <= 1e-9 * abs(xb)
        self.up[rb], self.r[rb] = ra, xa * ratio / xb
        return True


def cam_lift(theta, opens, closes, shape=1.6):
    """Lift of a smooth cam between two seat angles, as a share of its largest."""
    s = (np.asarray(theta, float) - opens) / (closes - opens)
    return np.where((s > 0) & (s < 1), np.sin(np.pi * np.clip(s, 0, 1)) ** shape, 0.0)


def poppet_area(lift, diameter, count, cd, port_ratio=0.88, stem_ratio=0.22):
    """Effective flow area of poppet valves: curtain area at low lift, port throat at high lift."""
    curtain = math.pi * diameter * np.asarray(lift, float)
    throat = math.pi / 4 * diameter**2 * (port_ratio**2 - stem_ratio**2)
    with np.errstate(divide="ignore"):
        a = np.where(curtain > 0, (np.maximum(curtain, 1e-12) ** -3.0 + throat**-3.0) ** (-1 / 3), 0.0)
    return cd * count * a


def piston_position(theta_deg, r, l, offset=0.0):
    a = np.radians(theta_deg)
    s = r * np.sin(a) - offset
    return r + l - r * np.cos(a) - np.sqrt(l * l - s * s)


def butterfly(n=181):
    """Open share of a butterfly throttle over the pedal, with a gentle start."""
    a0 = math.radians(6.0)
    ang = a0 + np.linspace(0, 1, n) ** 1.5 * (math.pi / 2 - a0)
    return 1 - np.cos(ang) / math.cos(a0)


def circle(d):
    return math.pi / 4 * d * d


@dataclass
class Segment:
    """A stretch of a user's pipe that became one pipe of the network."""

    net: str
    x0: float  # range in the user's pipe
    x1: float
    offset: float = 0.0  # where x0 lies in the network's pipe


@dataclass
class Gate:
    """Something that opens between a chamber and a port: poppet valve, piston port, rotor port."""

    part: Part
    chamber: tuple  # terminal on the chamber's side
    valve: int = -1
    links: tuple = ()  # further (node, valve): the chambers of a rotor
    loss: float = 0.0
    stratify: float = 0.0
    port: tuple | None = None  # (length, diameter, wall temperature) of the channel in the head
    hot: bool = False


@dataclass
class Built:
    model: Model
    net: Network
    engine: bool
    segments: dict
    bound: dict
    live: dict  # (part, setting) -> how to change it while running
    program: object = None
    lam: float = 1.0
    builder: object = None


class Builder:
    def __init__(self, model: Model, tolerance=0.0, seed=1):
        self.m = model
        self.tol, self.rng = tolerance, np.random.default_rng(seed)
        self.parts = list(model.parts.values())
        self.segments: dict[str, list[Segment]] = {}
        self.live: dict[tuple, tuple] = {}
        self.where: dict[str, dict] = {p.id: {} for p in self.parts}  # what the window needs to know per part
        self.valve_part: list[str] = []
        self.fluid_and_air()
        self.group_gas()
        self.classify()
        self.shafts()

    def spread(self):
        """Real cylinders never breathe exactly alike; this is what puts half orders into the sound."""
        return float(1 + self.tol * np.clip(self.rng.standard_normal(), -2, 2))

    # --- basics ---------------------------------------------------------------------------------------------
    def of(self, *types):
        return [p for p in self.parts if p.type.id in types]

    def fluid_and_air(self):
        raw = self.m.raw
        a = Spec(raw.get("ambient") or {}, "ambient")
        self.p0, self.T0 = a.positive("pressure", "pressure", 101325.0), a.positive("temperature", "temperature", 293.15)
        rh = a.get("humidity", "number", 0.0, 0, 1)
        a.done()
        self.burns = [p for p in self.of("cylinder", "opposed_cylinder") if p["combustion"] != "none"] + self.of("rotor")
        self.engine = bool(self.of("cylinder", "opposed_cylinder", "rotor"))
        air = humid_air(self.T0, self.p0, rh)
        if self.burns:
            fluid = WorkingFluid.engine(raw.get("fuel") or "gasoline", air)
        else:
            gas = raw.get("gas") or "air"
            gas = gas if isinstance(gas, (list, tuple)) else [gas]
            fluid = WorkingFluid([air if g == "air" else make_mixture(g) for g in gas], [str(g) if isinstance(g, str) else f"gas{i}" for i, g in enumerate(gas)])
        self.net = Network(fluid, self.p0, self.T0, loss_modes=4 if self.engine else 6)
        self.net.octane = Spec(raw).get("octane", "number", 95.0)
        self.net.flow_noise = 1.0
        self.net.turbulence = self.engine or bool(self.of("turbine", "compressor", "blower", "throttle", "flap", "supply"))

    def gas_state(self, p: Part, key="gas"):
        try:
            y1, y2 = mixture_state(self.net.fluid, p[key] or None)
        except ValueError as e:
            self.m.error(str(e), p.id, key)
            y1 = y2 = 0.0
        return {"Y1": y1, "Y2": y2}

    def control(self, p: Part, key, value=None, lo=None, hi=None, label=None, unit=None, scale=1.0):
        """A slider for a live setting; returns its slot."""
        q = next(q for q in p.type.params if q.id == key)
        name = f"{p.id}.{key}"
        slot = self.net.control(name, p[key] if value is None else value, q.lo if lo is None else lo, q.hi if hi is None else hi,
                                label or (p.title if len([x for x in p.type.params if x.live]) == 1 else f"{p.title}: {q.label.lower()}"), q.unit if unit is None else unit, scale)
        self.live[(p.id, key)] = ("control", name, 1.0 / scale if scale else 1.0)
        return slot

    def cell(self, p: Part, key, array, row, column, scale=1.0):
        """A live setting that is a number in one of the solver's arrays."""
        self.live.setdefault((p.id, key), ("array", []))[1].append((array, row, column, scale))

    def input(self, p: Part, port):
        """Slot written by the signal that arrives at a port, or -1."""
        if (p.id, port) not in self.wired:
            return -1
        return self.net.control(f"{p.id}.{port}", 0.0, 0.0, 1.0, f"{p.title}: {port}")

    # --- which ports belong together ---------------------------------------------------------------------------
    def group_gas(self):
        self.gas = Union()
        m = self.m
        self.wired = {b.key for a, b in m.links if m.port(a).kind == "signal"}
        self.mounts = [(a, b) for a, b in m.links if a.kind == "port" and m.port(a).kind == "mount"]
        for p in self.parts:
            for q in p.type.ports:
                if q.kind == "gas":
                    self.gas.add((p.id, q.id))
            same = SAME_NODE.get(p.type.id, ())
            for b in same[1:]:
                self.gas.join((p.id, same[0]), (p.id, b))
        self.linked = set()
        for a, b in m.links:
            if m.port(a).kind == "gas":
                k = self.key(b)
                self.gas.join(a.key, k)
                self.linked |= {a.key, k}
        self.ends: dict[tuple, list] = {}
        for id, p in m.pipes.items():
            for side, place in (("a", p.a), ("b", p.b)):
                k = self.key(place, (id, side))
                self.ends.setdefault(self.group(k), []).append((id, side, place))
        # injectors on a pipe need a node there, unless the pipe leads straight to a valve
        self.owners: dict[tuple, list] = {}
        for p in self.parts:
            for port, node in self.own_nodes(p).items():
                self.owners.setdefault(self.group((p.id, port)), []).append((node, p))
        self.made: dict[tuple, str] = {}
        self.stubs: list[tuple] = []
        for (_, id, x) in [k for k in self.gas.up if k[0] == "@"]:  # a branch at the very end of a pipe belongs to that end
            q = m.pipes[id]
            total = self.length(q)
            if x < 1e-4 or x > total - 1e-4:
                self.gas.join(("@", id, x), self.key(q.a, (id, "a")) if x < 1e-4 else self.key(q.b, (id, "b")))
        self.ends = {}
        for id, p in m.pipes.items():  # groups may have changed
            for side, place in (("a", p.a), ("b", p.b)):
                self.ends.setdefault(self.group(self.key(place, (id, side))), []).append((id, side, place))
        self.owners = {}
        for p in self.parts:
            for port, node in self.own_nodes(p).items():
                self.owners.setdefault(self.group((p.id, port)), []).append((node, p))

    def key(self, place: Place, end=None):
        if place.kind == "port":
            return place.key
        if place.kind == "pipe":
            return ("@", place.id, round(place.x, 6))
        return ("~", *(end or ("", "")))

    def group(self, key):
        return self.gas.find(key)[0]

    @staticmethod
    def own_nodes(p: Part):
        """Ports that belong to a volume, a chamber, the air or a wall."""
        t = p.type.id
        if t == "cylinder":
            return {"head": p.id}
        if t == "opposed_cylinder":
            return {"bore_side": p.id}
        if t == "volume":
            return {"port": p.id}
        if t == "cap":
            return {"port": "wall"}
        if t == "supply":
            return {"port": p.id}
        if t == "open_air":
            plain = p["pressure"] is None and p["temperature"] is None
            return {"port": AIR if plain else p.id}
        if t in ("cooler", "air_filter"):
            return {"in": f"{p.id}.in", "out": f"{p.id}.out"}
        if t == "box_muffler":
            return {q.id: f"{p.id}#{q.id}" for q in p.type.ports}
        return {}

    def used(self, key):
        """Is anything attached to this port?"""
        return key in self.linked or any(place.kind == "port" and place.key == key for _, _, place in self.ends.get(self.group(key), []))

    def node(self, key):
        """Name of the network node a terminal belongs to; made when first needed."""
        g = self.group(key)
        if g in self.made:
            return self.made[g]
        own, boxes = {}, []
        for node, p in self.owners.get(g, []):
            if "#" in node:  # a port of a 3D box is a place in its wall, not a node
                boxes.append((p, node.split("#")[1]))
            else:
                own.setdefault(node, p)
        others = len(self.ends.get(g, [])) + sum(1 for k in self.gas.up if k[0] in self.m.parts and self.group(k) == g and self.m.parts[k[0]].type.id != "cap")
        if len(own) > 1 or others > 1:  # a cap closes what would be open; where several things meet it changes nothing
            own.pop("wall", None)
        if len(own) > 1:
            a, b = list(own.values())[:2]
            self.m.error(f"'{a.title}' and '{b.title}' touch each other directly; put a pipe, an orifice or a valve between them", a.id)
        if own:
            name = next(iter(own))
            if name == "wall":
                name = self.wall()
        else:
            members = [k for k in self.gas.up if k[0] in self.m.parts and self.group(k) == g]
            if g[0] == "~" or (not self.ends.get(g) and len(members) <= 1 and not self.on_pipe(g)):
                name = AIR  # a port nobody connected is open to the air
            else:
                name = self.meeting_point(g, members)
        self.made[g] = name
        for p, port in boxes:
            self.box_stub(p, port, name)
        return name

    def alone(self, g):
        """Does just one pipe end here, and nothing else?"""
        return len(self.ends.get(g, [])) == 1 and not self.on_pipe(g) and sum(1 for k in self.gas.up if k[0] in self.m.parts and self.group(k) == g) == 1

    def on_pipe(self, g):
        return any(k[0] == "@" for k in self.gas.up if self.group(k) == g)

    def wall(self):
        name = f"wall{sum(1 for n in self.net.nodes if n.startswith('wall'))}"
        return self.net.node(name, "wall")

    def meeting_point(self, g, members):
        first = next((k for k in members if self.m.parts[k[0]].type.id in ("junction", "collector", "resonator", "quarter_wave")), None)
        seat = any((self.m.parts[k[0]].type.id, k[1]) in (("valve", "seat"), ("piston_port", "cylinder")) for k in members)
        V = 0.0
        if first:
            p = self.m.parts[first[0]]
            name, V = p.id, p.v.get("volume", 0.0) if p.type.id in ("junction", "collector") else 0.0
        elif members:
            name = f"{members[0][0]}.{members[0][1]}"
        else:  # a branch in the middle of a pipe
            name = f"{g[1]}@{g[2] * 1e3:.0f}mm" if g[0] == "@" else f"{g[1]}.{g[2]}"
        if name in self.net.nodes:
            name += "'"
        if seat or (not self.ends.get(g) and not self.on_pipe(g)):
            # devices bolted to each other: the little room between them
            d = max([self.bore(self.m.parts[k[0]]) for k in members] or [0.04])
            return self.net.node(name, "volume", V=max(V, circle(d) * 0.8 * d), T=self.temperature(g))
        T = self.temperature(g)
        return self.net.node(name, "junction", V=V, T=T, Y1=1.0 if self.is_hot(g) and self.burns else 0.0)

    @staticmethod
    def bore(p: Part):
        for k in ("diameter", "inducer", "wheel", "core", "shell"):
            if isinstance(p.v.get(k), float) and p.v[k]:
                return p.v[k] * (0.7 if k in ("wheel", "shell") else 1.0)
        return 0.04

    # --- hot side, cold side ----------------------------------------------------------------------------------------
    def classify(self):
        """Walk outwards from the valves: whatever is closer to an exhaust valve is exhaust."""
        around: dict[tuple, list] = {}

        def edge(a, b):
            a, b = self.group(a), self.group(b)
            around.setdefault(a, []).append(b)
            around.setdefault(b, []).append(a)

        for id, p in self.m.pipes.items():
            marks = sorted({(0.0, self.key(p.a, (id, "a"))), (self.length(p), self.key(p.b, (id, "b"))),
                            *((k[2], k) for k in list(self.gas.up) if k[0] == "@" and k[1] == id)}, key=lambda t: t[0])
            for (_, a), (_, b) in zip(marks, marks[1:]):
                edge(a, b)
        for p in self.parts:
            t = THROUGH.get(p.type.id)
            if t and p.type.id not in ("valve", "piston_port", "flap"):
                edge((p.id, t[0]), (p.id, t[1]))
        todo = deque()
        for p in self.parts:
            for q in p.type.ports:
                if q.kind != "gas":
                    continue
                t, role = (p.type.id, q.id), p.v.get("role")
                if t in HOT or (q.id == "port" and p.type.id in ("valve", "piston_port") and role == "exhaust"):
                    todo.append((self.group((p.id, q.id)), "exhaust", 0))
                elif t in COLD or (q.id == "port" and p.type.id in ("valve", "piston_port") and role in ("intake", "transfer")):
                    todo.append((self.group((p.id, q.id)), "intake", 0))
        self.side: dict[tuple, tuple] = {}
        while todo:
            g, side, hops = todo.popleft()
            if g in self.side:
                continue
            self.side[g] = (side, hops)
            todo.extend((n, side, hops + 1) for n in around.get(g, []))

    def is_hot(self, g):
        return self.side.get(g, ("", 0))[0] == "exhaust"

    def temperature(self, g):
        side, hops = self.side.get(g, ("", 0))
        return max(1000.0 - 60.0 * hops, 550.0) * 0.8 if side == "exhaust" and self.burns else self.T0

    # --- rotation ----------------------------------------------------------------------------------------------------------
    def shafts(self):
        s = self.turn = Union()
        for p in self.parts:
            ports = [q.id for q in p.type.ports if q.kind == "shaft"]
            for q in ports:
                s.add((p.id, q))
            if p.type.id in ("crankshaft", "flywheel"):
                for q in ports[1:]:
                    s.join((p.id, ports[0]), (p.id, q))
            elif p.type.id == "gear":
                if p["ratio"] == 0:
                    self.m.error("the ratio cannot be zero", p.id, "ratio")
                else:
                    s.join((p.id, "a"), (p.id, "b"), p["ratio"])
        for a, b in self.m.links:
            if self.m.port(a).kind == "shaft" and not s.join(a.key, b.key):
                self.m.error(f"'{a.id}' and '{b.id}' are already joined through other gears with a different ratio, so nothing could turn", a.id, a.port)
        self.rows: dict[tuple, int] = {}
        self.base: dict[tuple, float] = {}
        self.engine_inputs: dict[str, float] = {}
        drivers = [(p.id, q) for p in self.of("crankshaft") for q in ("pins",)] + [(p.id, "shaft") for p in self.of("rotor")]
        drivers += [(p.id, q.id) for p in self.of("cylinder", "opposed_cylinder") for q in p.type.ports if q.kind == "shaft"]
        self.main = None
        for k in drivers:
            g = s.find(k)[0]
            if g not in self.rows and self.shaft_used(g):
                self.rows[g] = len(self.rows)
                self.base[g] = s.find(k)[1]  # the crankshaft's own speed counts, not that of some pulley
        self.engines = len(self.rows)
        if self.rows:
            self.main = next(iter(self.rows))
        base = 0 if self.rows else 1  # without an engine row 0 stays empty
        for k in list(s.up):
            g = s.find(k)[0]
            if g not in self.rows and self.shaft_used(g):
                self.rows[g] = len(self.rows) + base

    def shaft_used(self, g):
        """A shaft exists where something is linked, or where a crankshaft or rotor stands on its own."""
        members = [k for k in self.turn.up if self.turn.find(k)[0] == g]
        if any(self.m.parts[k[0]].type.id in ("crankshaft", "rotor") for k in members):
            return True
        return any(self.linked_shaft(self.m.parts[k[0]], k[1]) for k in members)

    def row(self, p: Part, port="shaft"):
        """(row of the shaft a port belongs to, its speed relative to that shaft)."""
        g, r = self.turn.find((p.id, port))
        return self.rows.get(g, -1), r / self.base.get(g, 1.0)

    def write_shafts(self):
        """Inertia, friction and speed of every shaft, once all cylinders and wheels are known."""
        n = max([*self.rows.values(), 0]) + 1
        J = np.zeros(n)
        for row, inertia in getattr(self, "vehicle_rows", {}).items():
            J[row] += inertia
        columns = [dict() for _ in range(n)]
        for p in self.parts:
            t = p.type.id
            for port in [q.id for q in p.type.ports if q.kind == "shaft"][:1]:
                r, x = self.row(p, port)
                if r < 0:
                    continue
                if t == "compressor":
                    J[r] += (p["inertia"] or maps.wheel_inertia(p["wheel"])) * x * x
                elif t == "turbine":
                    J[r] += (p["inertia"] or maps.wheel_inertia(p["wheel"], True)) * x * x
                elif t in ("blower", "flywheel", "motor", "load", "gear"):
                    J[r] += p["inertia"] * x * x
                elif t == "crankshaft" and p["inertia"]:
                    J[r] += p["inertia"] * x * x
        run = Spec(self.m.raw.get("run") or {}, "run")
        cs = next(iter(self.of("crankshaft")), None)
        rpm0, mode = run.positive("rpm", "rpm", 3000.0), run.choice("mode", ("dyno", "free"), "dyno")
        for r in range(self.engines):
            cyl = [c for c in self.net.cylinders if c["i"]["CI_ROT"] == r]
            if not cyl:
                continue
            cs = next((p for p in self.of("crankshaft") if self.row(p, "pins")[0] == r), None)
            vd = sum(c["f"]["CF_VDISP"] for c in cyl)
            kind = "rotary" if cyl[0]["i"]["CI_KIND"] == L.C_ROTARY else "two-stroke" if cyl[0]["f"]["CF_PERIOD"] == 360 else "four-stroke"
            fr = FRICTION[kind]
            given = [cs[k] if cs else None for k in ("friction_constant", "friction_pressure", "friction_speed", "friction_speed2")]
            fr = [a if b is None else b for a, b in zip(fr, given)]
            nrev = cyl[0]["f"]["CF_PERIOD"] / 360
            stroke = 4 * cyl[0]["f"]["CF_R"] if kind == "rotary" else float(np.mean([2 * c["f"]["CF_R"] for c in cyl]))
            if not (cs and cs["inertia"]):
                J[r] += {"four-stroke": 0.035 + 70 * vd, "two-stroke": 0.004 + 30 * vd, "rotary": 0.05 + 0.02 * len(cyl) / 3}[kind]
            columns[r] = {"X_ENGINE": 1.0, "X_FA": fr[0], "X_FB": fr[1], "X_FC": fr[2], "X_FD": fr[3], "X_VDISP": vd, "X_STROKE": stroke, "X_NREV": nrev,
                          "X_ACC": cs["accessories"] / (200 * math.pi) if cs else 0.0, "X_LOADSPD": 1.0}
            if r == 0:
                self.main_engine(cs, cyl, kind, vd, nrev)
        for r in range(n):
            columns[r].update(X_INERTIA=max(J[r], 1e-7), X_MODE=float(L.MODE_FREE))
        for p in self.of("dyno"):
            r, x = self.row(p)
            if r < 0:
                continue
            if r == 0 and self.engines:
                if "rpm" not in (self.m.raw.get("run") or {}):
                    rpm0 = p["speed"] / abs(x)
                self.where[p.id]["main"] = True
                if p["hold"] and mode == "dyno":
                    columns[0]["X_MODE"] = float(L.MODE_DYNO)
            else:
                columns[r].update(X_MODE=float(L.MODE_DYNO if p["hold"] else L.MODE_FREE), X_SRPM=float(self.control(p, "speed", p["speed"] / abs(x), 0, 1e5, scale=abs(x))), X_OMEGA=p["speed"] / abs(x) * math.pi / 30)
        self.has_dyno = any(self.where[p.id].get("main") for p in self.of("dyno"))
        # everything that is not the engine starts turning at the speed it is driven at
        if self.engines:
            columns[0]["X_OMEGA"] = rpm0 * math.pi / 30
            free = columns[0]["X_MODE"] == L.MODE_FREE
            self.net.crank = {**columns[0], **self.engine_inputs, "U_RPM": rpm0, "U_THROTTLE": run.get("throttle", "number", 1.0, 0, 1), "U_LOAD": run.get("load", "torque", 0.0), "U_STARTER": 1.0 if free and (cs is None or cs["starter"]) else 0.0}
            columns = columns[1:]
        else:
            columns = columns[1:]
            run.raw("throttle"), run.raw("load")
        run.done()
        for c in columns:
            self.net.shaft(**c)

    def main_engine(self, cs, cyl, kind, vd, nrev):
        red, idle = (cs["redline"], cs["idle"]) if cs else (7000.0, 900.0)
        ecu = next(iter(self.of("ecu")), None)
        limit = (ecu["limiter"] if ecu and ecu["limiter"] else red * 1.03)
        self.engine_inputs = {"U_SPARK": 0.0, "U_LAMBDA": self.lam, "U_IGN": 1.0, "U_FUEL": 1.0, "U_LIMIT": limit, "U_IDLE": idle,
                              "X_LIMFUEL": 1.0 if ecu and ecu["limiter_type"] == "fuel" else 0.0}
        for key, slot in (("redline", None), ("idle", L.U_IDLE)):
            if cs and slot is not None:
                self.live[(cs.id, key)] = ("slot", slot, 1.0)
        first = self.m.parts[cyl[0]["part"]]
        meta = self.net.meta
        meta.update(kind="engine", engine=kind, idle=idle, redline=red, displacement=vd * (2 / 3 if kind == "rotary" else 1), nrev=nrev, period=360.0 * nrev,
                    fuel=self.net.fluid.components[2].name, layout="parts", phases=[c["f"]["CF_PHASE"] for c in cyl])
        if kind == "rotary":
            rot = [p for p in self.of("rotor") if self.row(p, "shaft")[0] == 0]
            meta.update(rotors=len(rot), cylinders=len(rot), phases=[p["fires_at"] for p in rot], eccentricity=first["eccentricity"], radius=first["radius"], width=first["width"])
        else:
            meta.update(cylinders=len(cyl), bore=first["bore"], stroke=first["stroke"], compression_ratio=first["compression_ratio"])

    # --- everything in order ----------------------------------------------------------------------------------------------------
    def build(self) -> Built:
        net = self.net
        self.gates: dict[tuple, Gate] = {}  # terminal on the pipe's side -> gate
        self.lam = next((p["lambda"] for p in self.parts if p.type.id in ("injector", "carburettor")), 1.0)
        for p in self.parts:
            f = getattr(self, "make_" + p.type.id, None)
            if f and p.type.id in ("volume", "supply", "open_air", "cooler", "air_filter"):
                f(p)
        for p in self.of("cylinder", "opposed_cylinder", "rotor"):
            getattr(self, "make_" + p.type.id)(p)
        for p in self.of("valve", "piston_port"):
            getattr(self, "make_" + p.type.id)(p)
        self.fuel()
        self.trapped_angles()
        for p in self.of("box_muffler"):
            self.make_box_muffler(p)
        for id, p in self.m.pipes.items():
            self.pipe(id, p)
        self.open_gates()
        for p in self.parts:
            f = getattr(self, "make_" + p.type.id, None)
            if f and p.type.id not in ("volume", "supply", "open_air", "cooler", "air_filter", "cylinder", "opposed_cylinder", "rotor", "valve", "piston_port", "box_muffler"):
                f(p)
        self.sensing()
        self.write_shafts() if self.rows else None
        self.duct_areas()
        for note in net.notes:
            self.m.info(note)
        return Built(self.m, net, self.engine and bool(self.engines), self.segments, self.where, self.live, lam=self.lam)

    # --- nodes with contents ---------------------------------------------------------------------------------------------------------
    def make_volume(self, p):
        T = p["temperature"] or (self.temperature(self.group((p.id, "port"))) if self.is_hot(self.group((p.id, "port"))) else self.T0)
        state = self.gas_state(p)
        if p["gas"] is None and self.is_hot(self.group((p.id, "port"))) and self.burns:
            state["Y1"] = 1.0
        self.net.node(p.id, "volume", V=p["volume"], p=p["pressure"] or self.p0, T=T, hA=p["cooling"], Tw=p["wall_temperature"] or self.T0, **state)
        self.where[p.id]["node"] = p.id

    def make_supply(self, p):
        lo = 0.05 * self.p0
        if self.p0 + p["pressure"] < lo:
            self.m.error("that is less than a vacuum", p.id, "pressure")
        slot = self.control(p, "level") if self.input(p, "level") < 0 else self.input(p, "level")
        full = p["pressure"]
        self.net.node(p.id, "atmosphere", p=max(self.p0 + full * p["level"], lo), T=p["temperature"] or self.T0, blow=(slot, full, self.p0), **self.gas_state(p))
        self.where[p.id]["node"] = p.id

    def make_open_air(self, p):
        if p["pressure"] is not None or p["temperature"] is not None:
            self.net.node(p.id, "atmosphere", p=p["pressure"] or self.p0, T=p["temperature"] or self.T0)

    def make_cooler(self, p):
        T = self.temperature(self.group((p.id, "in")))
        for side in ("in", "out"):
            self.net.node(f"{p.id}.{side}", "volume", V=p["tanks"], T=T, hA=2.0, Tw=p["coolant"] or self.T0)
        q = self.net.pipe(f"{p.id}.core", End(f"{p.id}.in", loss=0.5), End(f"{p.id}.out", loss=0.5), length=p["core_length"], diameter=p["tube_diameter"], channels=p["tubes"],
                          wall_temperature=p["coolant"] or self.T0, heat=p["heat"], init={"T": T}, group="intake")
        self.where[p.id].update(node=f"{p.id}.out", pipes=[(q.id, "core")])

    def make_air_filter(self, p):
        half = 0.5 * p["volume"]
        for side in ("in", "out"):
            self.net.node(f"{p.id}.{side}", "volume", V=half, hA=2.0, Tw=self.T0)
        flow = 300.0 / 3600
        self.net.neck(f"{p.id}.element", f"{p.id}.in", f"{p.id}.out", 0.03, length=0.03, cd=1.0, resistance=p["drop"] / flow)
        self.where[p.id]["node"] = f"{p.id}.out"

    # --- chambers ---------------------------------------------------------------------------------------------------------------------------
    def combustion(self, p, cycle):
        """Settings shared by all chambers that burn something."""
        plugs = [a for a, b in self.mounts if b.id == p.id and self.m.parts[a.id].type.id == "spark_plug"]
        plugs = [self.m.parts[a.id] for a in plugs]
        kind = p.v.get("combustion", "wiebe")
        if kind in ("flame", "wiebe") and not plugs:
            if self.burns:
                self.m.warn("has no spark plug, so nothing burns in it; dock one on its head", p.id)
            kind = "none"
        fl = self.net.fluid
        hv = float(fl.components[2].h(300.0)) - 0.9 * (fl.reaction.h_vap if fl.reaction else 0.0)
        plug = plugs[0] if plugs else None
        auto = kind != "diesel" and (plug is None or plug["timing"] == "auto")
        ecu = next(iter(self.of("ecu")), None)
        knock = ecu["knock_step"] if ecu and ecu["knock_control"] else 0.0 if ecu else 2.0
        f = {"CF_SPARK": 20.0 if auto else plug["advance"] if plug else 0.0, "CF_CA50SET": p["ca50"] if auto else -1e3, "CF_DELAY": p.v.get("burn_delay", 12.0), "CF_DUR": p["burn_duration"],
             "CF_WM": p.v.get("burn_shape", 2.0), "CF_ETA": p["efficiency"], "CF_COV": p["variation"], "CF_TURB": p.v.get("turbulence", 1.0), "CF_TSHARE": p.v.get("tumble", 0.0),
             "CF_TRAVEL": 1.0 + min(q["position"] for q in plugs) if plugs else 1.0, "CF_HVAP": hv, "CF_KSTEP": knock if auto else 0.0,
             "CF_THEAD": p["head_temperature"], "CF_TPIST": p["piston_temperature"], "CF_TLINER": p["liner_temperature"], "CF_HMULT": p["heat_factor"], "CF_COVOL": 8.6e-4}
        if p["wall_model"] == "auto":  # thermal resistance from the surface to coolant or oil, m2K/W: 10 mm of aluminium and the film behind it
            extra = 6e-4 if p["coating"] == "ceramic" else 0.0
            f.update(CF_TCOOL=p["coolant"], CF_RHEAD=2.4e-4 + extra, CF_RPIST=4.0e-4 + extra, CF_RLIN=1.7e-4)
        i = {"CI_COMB": {"none": L.B_NONE, "wiebe": L.B_WIEBE, "flame": L.B_FLAME, "diesel": L.B_DIESEL}[kind], "CI_FUEL": L.F_PREMIXED, "CI_PLUGS": len(plugs)}
        if plug and kind != "diesel":
            if not auto:
                for q in plugs:
                    self.live[(q.id, "advance")] = ("array", [("cyl_f", len(self.net.cylinders), L.CF_SPARK, 1.0)])
        return f, i

    def make_cylinder(self, p):
        net, period = self.net, PERIOD[p["cycle"]]
        bore, stroke = p["bore"], p["stroke"]
        rod = p["rod"] or 1.7 * stroke
        if rod <= stroke / 2 + abs(p["pin_offset"]):
            self.m.error("the rod must be longer than half the stroke", p.id, "rod")
            rod = 1.7 * stroke
        ap = circle(bore)
        vd = ap * stroke
        vc = vd / (p["compression_ratio"] - 1)
        f, i = self.combustion(p, p["cycle"])
        r, x = self.row(p, "crank")
        if r < 0:
            self.m.warn("is not linked to a crankshaft, so its piston stands still", p.id, "crank")
        case = None
        if self.used((p.id, "under")):
            case = self.node((p.id, "under"))
            if case not in net.nodes or net.nodes[case]["kind"] != L.N_VOLUME or net.nodes[case].get("cyl") is not None:
                self.m.error("link a volume under the piston, not a pipe: it is the crankcase", p.id, "under")
                case = None
            else:
                net.nodes[case].update(crankcase=True, Tw=max(net.nodes[case]["Tw"], 350.0))
                if net.nodes[case]["V"] <= 1.05 * vd:
                    self.m.error(f"the crankcase under it must be larger than the {vd * 1e6:.0f} cc the piston sweeps", p.id, "under")
        crev = (p["crevice"] / vc if p["crevice"] else 0.01) - 0.01
        f.update(CF_VDISP=vd, CF_AP=ap, CF_R=stroke / 2, CF_L=rod, CF_OFF=p["pin_offset"], CF_VC=vc, CF_BORE=bore, CF_PERIOD=period, CF_AHEAD=1.25 * ap if period > 360 else 1.1 * ap,
                 CF_APIST=1.05 * ap, CF_RATIO=x, CF_PHASE=p["fires_at"], CF_ETA=f["CF_ETA"] * min(max(1 - 2.5 * crev, 0.5), 1.02), CF_MREC=p["piston_mass"] or 0.0)
        i.update(CI_KIND=L.C_PISTON, CI_ROT=r)
        k = len(net.cylinders)
        net.node(p.id, "volume", V=vd, cyl=k + 1)
        net.cylinders.append({"node": p.id, "case": case, "f": f, "i": i, "part": p.id})
        self.where[p.id].update(node=p.id, cyl=k, r=stroke / 2, l=rod, cr=p["compression_ratio"], period=period, phase=p["fires_at"])
        self.cell(p, "ca50", "cyl_f", k, L.CF_CA50SET)
        if p["blowby"] > 0:
            net.neck(f"{p.id}.rings", p.id, case or self.crankcase(), p["blowby"], length=0.01, cd=1.0)

    def crankcase(self):
        """Where blow-by goes: vented, so nothing builds up there."""
        if "crankcase" not in self.net.nodes:
            self.net.node("crankcase", "atmosphere", T=350.0)
        return "crankcase"

    def linked_shaft(self, p, port):
        return any((p.id, port) in (a.key, b.key) for a, b in self.m.links)

    def make_opposed_cylinder(self, p):
        net, period = self.net, PERIOD[p["cycle"]]
        rod = p["rod"] or 1.8 * max(p["stroke"], p["stroke_b"])
        ap = circle(p["bore"])
        vd = ap * (p["stroke"] + p["stroke_b"])
        f, i = self.combustion(p, p["cycle"])
        (ra, xa), (rb, xb) = self.row(p, "crank_a"), self.row(p, "crank_b")
        if rb < 0 or not self.linked_shaft(p, "crank_b"):
            rb, xb = ra, xa  # both pistons work on one crank through long rods
        elif ra < 0 or not self.linked_shaft(p, "crank_a"):
            ra, xa = rb, xb
        f.update(CF_VDISP=vd, CF_AP=ap, CF_AP2=ap, CF_R=p["stroke"] / 2, CF_R2=p["stroke_b"] / 2, CF_L=rod, CF_L2=rod, CF_VC=vd / (p["compression_ratio"] - 1), CF_BORE=p["bore"], CF_PERIOD=period,
                 CF_AHEAD=0.1 * ap, CF_APIST=2.1 * ap, CF_RATIO=xa, CF_RATIO2=xb, CF_PHASE=p["fires_at"], CF_TH2=(p["lead"] - p["fires_at"]) % period)
        i.update(CI_KIND=L.C_OPPOSED, CI_ROT=ra, CI_ROT2=rb)
        k = len(net.cylinders)
        net.node(p.id, "volume", V=vd, cyl=k + 1)
        net.cylinders.append({"node": p.id, "f": f, "i": i, "part": p.id})
        self.where[p.id].update(node=p.id, cyl=k, r=p["stroke"] / 2, r2=p["stroke_b"] / 2, l=rod, cr=p["compression_ratio"], period=period, phase=p["fires_at"], lead=p["lead"])
        self.cell(p, "ca50", "cyl_f", k, L.CF_CA50SET)
        if p["blowby"] > 0:
            net.neck(f"{p.id}.rings", p.id, self.crankcase(), p["blowby"], length=0.01, cd=1.0)

    def make_rotor(self, p):
        """Three chambers per rotor; each runs a full cycle in 1080 degrees of the shaft."""
        net = self.net
        ecc, R, b = p["eccentricity"], p["radius"], p["width"]
        vh = 3 * math.sqrt(3) * ecc * R * b
        th = np.linspace(0, 1080, NTAB)
        early, late = (32.0, 50.0) if p["intake_type"] == "side" else (80.0, 60.0)
        io, ic = 540 - (early if p["intake_opens"] is None else p["intake_opens"]), 810 + (late if p["intake_closes"] is None else p["intake_closes"])
        eo, ec = 270 - p["exhaust_opens"], 540 + p["exhaust_closes"]

        def ramped(o, c, ramp, area):
            u = np.clip((th - o) / ramp, 0, 1) * np.clip((c - th) / ramp, 0, 1)
            return area * np.sin(np.pi / 2 * u) ** 1.5

        tab_i = net.table(p["intake_cd"] * ramped(io, ic, p["intake_ramp"], p["intake_area"]))
        tab_e = net.table(p["exhaust_cd"] * ramped(eo, ec, p["exhaust_ramp"], p["exhaust_area"]))
        f, i = self.combustion(p, "rotary")
        if i["CI_COMB"] != L.B_NONE:
            i["CI_COMB"] = L.B_WIEBE
        r, x = self.row(p, "shaft")
        flank = math.sqrt(3) * R * b
        f.update(CF_VDISP=vh, CF_VC=vh / (p["compression_ratio"] - 1), CF_BORE=b, CF_R=ecc, CF_AP=math.pi * b * b / 2, CF_PERIOD=1080.0, CF_AHEAD=1.1 * flank, CF_APIST=flank,
                 CF_IVC=ic, CF_EVO=eo, CF_RATIO=x, CF_WM=2.0)
        i.update(CI_KIND=L.C_ROTARY, CI_ROT=r)
        first, inn, out = len(net.cylinders), [], []
        for k in range(3):
            nd = net.node(f"{p.id}.{'abc'[k]}", "volume", V=vh, cyl=first + k + 1)
            net.cylinders.append({"node": nd, "f": {**f, "CF_PHASE": (p["fires_at"] + 360.0 * k) % 1080.0}, "i": dict(i), "part": p.id})
            inn.append((nd, self.valve(p, "table", 1.0, table=tab_i, cyl=first + k)))
            out.append((nd, self.valve(p, "table", 1.0, table=tab_e, cyl=first + k)))
        for k in range(3):  # apex seals leak into the neighbour
            if p["seal_leak"] > 0:
                net.neck(f"{p.id}.seal{k + 1}", net.cylinders[first + k]["node"], net.cylinders[first + (k + 1) % 3]["node"], p["seal_leak"], length=0.01, cd=1.0)
        self.gates[(p.id, "intake")] = Gate(p, None, inn[0][1], tuple(inn), port=(0.0, math.sqrt(4 * p["intake_area"] / math.pi), None))
        self.gates[(p.id, "exhaust")] = Gate(p, None, out[0][1], tuple(out), port=(0.05, math.sqrt(4 * p["exhaust_area"] / math.pi), 480.0), hot=True)
        for j in range(3):
            self.cell(p, "ca50", "cyl_f", first + j, L.CF_CA50SET)
        self.where[p.id].update(node=inn[0][0], cyl=first, period=1080.0, phase=p["fires_at"], e=ecc, R=R, chambers=[n for n, _ in inn])

    # --- valves ----------------------------------------------------------------------------------------------------------------------------------
    def valve(self, p, kind="const", area=0.0, **kw):
        self.valve_part.append(p.id)
        return self.net.valve(kind, area, **kw)

    def chamber_of(self, key):
        """(cylinder index, its part) behind a terminal, or (-1, None)."""
        n = self.node(key)
        for k, c in enumerate(self.net.cylinders):
            if c["node"] == n:
                return k, self.m.parts[c["part"]]
        return -1, None

    def make_valve(self, p):
        net, seat = self.net, (p.id, "seat")
        k, cyl = self.chamber_of(seat)
        period = net.cylinders[k]["f"]["CF_PERIOD"] if k >= 0 else 720.0
        role, hot = p["role"], p["role"] == "exhaust"
        if p["lift_curve"]:
            q = np.array(p["lift_curve"])
            q = q[np.argsort(q[:, 0])]
            top, centre = float(q[:, 1].max()), float(q[q[:, 1].argmax(), 0])
            up = q[q[:, 1] > 0.002 * top]
            opens, closes = float(up[0, 0]), float(up[-1, 0])
            curve = lambda a: np.interp(a, q[:, 0], q[:, 1] / top, left=0.0, right=0.0)  # noqa: E731
        else:
            tdc, bdc = (360.0, 180.0) if period == 720 else (period / 2, 180.0)
            if role == "intake":
                opens, closes = tdc - p["opens"], tdc + 180 + p["closes"]
            elif role == "exhaust":
                opens, closes = bdc - p["opens"], tdc + p["closes"]
            else:
                opens, closes = p["opens"], p["closes"]
            if closes <= opens:
                self.m.error("closes before it opens; check the angles", p.id, "closes")
                closes = opens + 180
            top, centre = p["lift"], 0.5 * (opens + closes)
            curve = lambda a: cam_lift(a, opens, closes, p["profile"])  # noqa: E731
        if closes - opens > period:
            self.m.error(f"is open for {closes - opens:.0f}°, longer than a whole cycle", p.id, "closes")
        a = np.linspace(-0.5, 0.5, NTAB) * period
        tab = net.table(sum(curve(centre + a + s * period) for s in (-1, 0, 1)))
        reach = 1.6 * max(top, 1e-5)  # lift at the end of the area table (float and taller cams reach beyond the cam)
        x = np.linspace(0, reach, NTAB)
        cd = p["cd"] or (0.72 if hot else 0.75)
        if p["flow_cfm"]:  # 28 inches of water push 1 cfm through 4.38 mm2
            q = np.array(p["flow_cfm"])
            area = np.interp(x, np.concatenate([[0], q[:, 0]]), np.concatenate([[0], q[:, 1]])) * 4.71947e-4 / math.sqrt(2 * 6972.0 / 1.2)
        elif p["flow_curve"]:
            q = np.array(p["flow_curve"])
            area = np.interp(x, q[:, 0], q[:, 1]) * p["count"] * math.pi * p["diameter"] * np.minimum(x, q[-1, 0])
        else:
            area = poppet_area(x, p["diameter"], p["count"], cd)
        shift, tall, scale, extra = -1, -1, 1.0, 0.0
        cam = next((self.m.parts[a.id] for a, b in self.m.links if b.key == (p.id, "cam") and self.m.parts[a.id].type.id == "camshaft"), None)
        if cam:
            shift = self.input(cam, "shift")
            shift = self.control(cam, "shift", label=f"{cam.title}, shift") if shift < 0 else shift
            for d in net.controls.values():
                if d["slot"] == shift:
                    d["tau"] = max(cam["response"], 0.004)
            tall, scale, extra = self.input(cam, "switch"), cam["lift_scale"], cam["extra_duration"]
            if tall < 0:
                tall = net.control(f"{cam.id}.tall", float(cam["tall"]), 0, 1, f"{cam.title}: tall cam")
                self.live[(cam.id, "tall")] = ("control", f"{cam.id}.tall", 1.0)
        # valve train: mass by size, spring strong enough for 10 % above the red line
        cs = next(iter(self.of("crankshaft")), None)
        omega = (cs["redline"] if cs else 7000.0) * 1.1 * math.pi / 30
        mass = p["mass"] or 0.105 * (p["diameter"] / 0.033) ** 2.3
        th = np.radians(np.linspace(opens, closes, 721))
        y = top * np.interp(np.degrees(th), centre + a, net.tables[tab])
        acc = np.gradient(np.gradient(y, th), th)[40:-40]
        need = 1.1 * mass * max(-float(acc.min()), 0.0) * omega**2 * (max(scale, 1.0) if cam else 1.0)
        rate = p["spring_rate"] if p["spring_rate"] is not None else 0.62 * need / max(top, 1e-4)
        force = p["spring_seat"] if p["spring_seat"] is not None else max(need - rate * top, 0.3 * need, 60.0)
        kw = dict(table=tab, table2=net.table(area), cyl=k, control=shift, control2=tall, gain=1.0, phase=p["shift"], width=reach, xmax=closes - opens, VF_CAM=centre, VF_LMAX=top, VF_SCALE2=scale, VF_EXTRA=extra,
                  VF_MASS=mass, VF_KC=p["stiffness"], VF_KS=rate, VF_F0=force, VF_LASH=p["lash"], VF_HEAD=circle(p["diameter"]),
                  VI_DYN=1 if p["dynamics"] and p["drive"] == "cam" else 0)
        if k < 0:
            kw["VF_RATIO"] = 0.5  # driven by the crankshaft at half speed
        v = self.valve(p, "cam", self.spread(), **kw)
        self.cell(p, "shift", "valves_f", v, L.VF_PHASE)
        d = p["port_diameter"] or p["diameter"] * math.sqrt(p["count"]) * 0.92
        self.gates[(p.id, "port")] = Gate(p, seat, v, loss=0.0, port=(p["port_length"], d, p["port_wall"] or (480.0 if hot else 363.0)), hot=hot)
        self.where[p.id].update(valve=v, lift=float(top), area=float(area[int(NTAB / 1.6)]) if top else 0.0, opens=opens, closes=closes)
        if k < 0 and role != "free":
            self.m.info("is not docked on a cylinder; its cam follows the first crankshaft", p.id)

    def make_piston_port(self, p):
        net, side = self.net, (p.id, "cylinder")
        k, cyl = self.chamber_of(side)
        if k < 0 or cyl.type.id == "rotor":
            self.m.error("belongs on the wall of a cylinder", p.id, "cylinder")
            return
        c = net.cylinders[k]["f"]
        period = c["CF_PERIOD"]
        r, rod, lead = c["CF_R"], c["CF_L"], 0.0
        if cyl.type.id == "opposed_cylinder" and p["piston"] == "b":
            r, rod, lead = c["CF_R2"], c["CF_L2"], cyl["lead"]
        th = np.linspace(0, period, NTAB)
        x = piston_position(th + lead, r, rod)

        def window(drop):
            x0 = float(piston_position(p["opens"], r, rod)) + drop
            return p["cd"] * p["width"] * np.clip(x - x0, 0, max(2 * r - x0, 0))

        tab, low, slot = net.table(window(0.0)), -1, -1
        if p["valve_drop"] > 0:
            low, slot = net.table(window(p["valve_drop"])), self.control(p, "power_valve")
        v = self.valve(p, "table", 1.0, table=tab, table2=low, control2=slot, cyl=k)
        hot = p["role"] == "exhaust"
        top = float(window(0.0).max())
        self.gates[(p.id, "port")] = Gate(p, side, v, loss=0.0 if hot else 0.3, stratify=p["scavenging"] if hot else 0.0, port=(0.0, math.sqrt(4 * max(top, 1e-8) * 0.85 / p["cd"] / math.pi), 480.0 if hot else 370.0), hot=hot)
        self.where[p.id].update(valve=v, area=top)

    # --- fuel ---------------------------------------------------------------------------------------------------------------------------------------------
    def fuel(self):
        """Decide for every injector what it feeds: a cylinder, a valve's port, or a node."""
        net = self.net
        self.fuel_node: dict[tuple, int] = {}  # gas group -> injector
        self.fuel_port: dict[tuple, int] = {}  # terminal of a gate -> injector
        fed = set()
        for p in self.of("injector"):
            place = next((b for a, b in self.mounts if a.id == p.id), None)
            if place is None:
                self.m.warn("is not mounted anywhere", p.id, "tip")
                continue
            if not self.burns:
                self.m.info("there is no combustion in this model, so it stays shut", p.id)
                continue
            factor = p["lambda"] / self.lam
            target = self.m.parts.get(place.id) if place.kind == "port" else None
            if target is not None and target.type.id in ("cylinder", "opposed_cylinder", "rotor"):
                for j, c in enumerate(net.cylinders):
                    if c["part"] != target.id:
                        continue
                    diesel = c["i"]["CI_COMB"] == L.B_DIESEL
                    c["i"]["CI_FUEL"] = L.F_DIRECT
                    c["f"].update(CF_LAMBDA=factor, CF_DOI=p["duration"], CF_PILOT=p["pilot"], CF_PLEAD=p["pilot_lead"])
                    if diesel:
                        c["f"]["CF_SPARK"] = 8.0 if p["start"] is None else p["start"]
                        self.cell(p, "start", "cyl_f", j, L.CF_SPARK)
                    elif p["start"] is not None:
                        c["f"]["CF_SOI"] = p["start"] % c["f"]["CF_PERIOD"]
                    self.cell(p, "lambda", "cyl_f", j, L.CF_LAMBDA, 1.0 / self.lam)
                    fed.add(target.id)
                continue
            j = net.injector(factor, p["wall_film"], p["film_time"], self.input(p, "rich"))
            self.cell(p, "lambda", "inj_f", j, L.JF_LAMBDA, 1.0 / self.lam)
            self.where[p.id]["injector"] = j
            if place.kind == "pipe":
                d = self.m.pipes[place.id]
                near = d.b if place.x > 0.5 * self.length(d) else d.a
                gate = self.sole_gate(near) if near.kind == "port" else None
                if gate and not gate.hot:
                    self.fuel_port[near.key] = j
                else:  # somewhere along a pipe: it gets a node of its own there
                    self.fuel_node[self.group(self.gas.add(self.key(place)))] = j
            else:
                g = self.group(place.key)
                gate = self.gates.get(place.key)
                if gate and self.sole_gate(place):
                    self.fuel_port[place.key] = j
                else:
                    self.fuel_node[g] = j
        for p in self.of("carburettor"):
            if self.burns:
                j = net.injector(p["lambda"] / self.lam, 0.0, 0.25, -1, p["richening"], 0.35 * 1.2 * circle(p["venturi"]) * 60.0)
                self.cell(p, "lambda", "inj_f", j, L.JF_LAMBDA, 1.0 / self.lam)
                self.fuel_node[self.group((p.id, "out"))] = j
        if self.burns and not self.of("injector", "carburettor"):
            self.m.warn("Nothing brings fuel into this engine; add an injector or a carburettor")

    def trapped_angles(self):
        """When each chamber closes and when it opens again, whatever is mounted on it."""
        net = self.net
        for k, c in enumerate(net.cylinders):
            f = c["f"]
            if "CF_IVC" in f:
                continue
            period = f["CF_PERIOD"]
            th = np.linspace(0, period, NTAB)
            total = np.zeros(NTAB)
            for v in net.valves:
                if v.get("cyl", -1) != k:
                    continue
                if v["kind"] == L.V_CAM:
                    a = th - v["VF_CAM"] - v["phase"]
                    a -= period * np.floor(a / period + 0.5)
                    lift = v["VF_LMAX"] * np.interp(a / period + 0.5, np.linspace(0, 1, NTAB), net.tables[v["table"]])
                    total += np.interp(lift / v["width"], np.linspace(0, 1, NTAB), net.tables[v["table2"]])
                elif v["kind"] == L.V_TABLE:
                    total += net.tables[v["table"]]
            closed = total < 0.02 * max(total.max(), 1e-12)
            if closed.all() or closed.sum() < 40 or not closed[0]:
                if closed.all():
                    f["CF_EVO"], f["CF_IVC"] = 150.0, period - 150.0
                    self.m.info("has no valves or ports: it compresses and expands the same gas for ever", c["part"])
                else:
                    f["CF_EVO"], f["CF_IVC"] = 120.0, period - 120.0
                    if f["CF_VDISP"]:
                        self.m.warn("a valve or port is open around firing top dead centre, so it cannot build up pressure", c["part"])
                continue
            i = int(np.argmin(closed))  # first opening after top dead centre
            j = NTAB - 1 - int(np.argmin(closed[::-1]))  # last closing before the next one
            f["CF_EVO"], f["CF_IVC"] = float(th[i]), float(th[j])

    def sole_gate(self, place):
        """The gate at a pipe end if nothing else is attached there: then the valve sits right at the end of
        the pipe, which is more accurate than a little room between them."""
        g = self.group(self.key(place))
        members = [k for k in self.gas.up if k[0] in self.m.parts and self.group(k) == g]
        gates = [self.gates[k] for k in members if k in self.gates]
        if len(gates) == 1 and len(members) == 1 and len(self.ends.get(g, [])) == 1:
            return gates[0]
        return None

    # --- pipes -------------------------------------------------------------------------------------------------------------------------------------------------
    @staticmethod
    def length(p: PipeDef):
        return p["profile"][-1][0] if p["profile"] else p["length"]

    @staticmethod
    def shape(p: PipeDef):
        if p["profile"]:
            return [(float(x), float(d)) for x, d in p["profile"]]
        return [(0.0, p["diameter"]), (p["length"], p["diameter_end"] or p["diameter"])]

    def wall_settings(self, p, g, extra_hot=False):
        """Wall temperature, start values and colour group from the side of the engine the pipe is on."""
        side, hops = self.side.get(g, ("", 0))
        hot = side == "exhaust" and bool(self.burns)
        out = {"group": side}
        wall = p["wall"]
        if hot:
            T = max(1000.0 - 60.0 * hops, 550.0)
            out.update(design_temperature=1500.0 if hops == 0 else T * 1.25 + (200.0 if hops == 1 else 0.0), init={"T": 0.8 * T, "Y1": 1.0}, reactive=True)
            if wall == "auto":
                k = 1.0 - p["insulation"]
                out.update(wall_auto={"thickness": p["thickness"], "emissivity": 0.75 * k, "h_out": 25.0 * k}, wall_temperature=0.62 * T)
        elif wall == "auto":
            out["wall_temperature"] = self.T0 + (25.0 if side == "intake" and self.burns else 0.0)
        if wall == "ambient":
            out["wall_temperature"] = self.T0
        elif wall == "fixed":
            out["wall_temperature"] = p["wall_temperature"]
        elif wall == "none":
            out["wall_temperature"] = None
        return out

    def pipe(self, id, p: PipeDef):
        net, total, prof = self.net, self.length(p), self.shape(p)
        cuts = sorted({k[2] for k in self.gas.up if k[0] == "@" and k[1] == id and 1e-4 < k[2] < total - 1e-4})
        marks = [0.0, *cuts, total]
        bends = 0.3 * p["bends"] / 90.0
        common = dict(channels=p["channels"], roughness=p["roughness"], friction=p["friction"], heat=p["heat"], acoustic_loss=p["acoustic_loss"], resistivity=p["packing"], dx=p["cell"])
        self.segments[id] = []
        at_a, at_b = self.key(p.a, (id, "a")), self.key(p.b, (id, "b"))
        for n, (x0, x1) in enumerate(zip(marks, marks[1:])):
            ka = at_a if n == 0 else ("@", id, x0)
            kb = at_b if n == len(marks) - 2 else ("@", id, x1)
            xs = [x0, *[x for x, _ in prof if x0 < x < x1], x1]
            piece = [(x - x0, float(np.interp(x, *zip(*prof)))) for x in xs]
            length = x1 - x0
            a, pa = self.end(p, ka, p.a if n == 0 else Place("pipe", id, x=x0), "a", piece[0][1])
            b, pb = self.end(p, kb, p.b if n == len(marks) - 2 else Place("pipe", id, x=x1), "b", piece[-1][1])
            ga, gb = self.group(ka), self.group(kb)
            near = ga if self.side.get(ga, ("", 99))[1] <= self.side.get(gb, ("", 99))[1] else gb
            kw = self.wall_settings(p, near)
            offset = 0.0
            if pa:  # the channel in the head comes first
                offset = pa[0]
                piece = [(0.0, pa[1]), (offset, pa[1])] + [(offset + max(x, 1e-3), d) for x, d in piece]
                length += offset
            if pb:
                piece += [(length + min(1e-3, pb[0]), pb[1]), (length + pb[0], pb[1])]
                length += pb[0]
            cooled = pa or pb
            if cooled and "wall_auto" in kw and pa:
                kw["wall_auto"]["cooled"] = (pa[0], pa[2])
            name = id if len(marks) == 2 else f"{id}~{n + 1}"
            for q, x in ((p.a if n == 0 else None, 0.0), (p.b if n == len(marks) - 2 else None, length)):
                gate = self.sole_gate(q) if q is not None and q.kind == "port" else None
                if gate:
                    self.where[gate.part.id]["mouth"] = (name, x)
            if p["start"]:
                rows = np.array(p["start"])
                xs = np.unique(np.concatenate([[x0, x1], rows[:, 0][(rows[:, 0] > x0) & (rows[:, 0] < x1)]]))
                kw["init"] = {"p": [(x - x0 + offset, float(np.interp(x, rows[:, 0], rows[:, 1]))) for x in xs], "T": [(x - x0 + offset, float(np.interp(x, rows[:, 0], rows[:, 2]))) for x in xs]}
            if p["start_gas"]:
                try:
                    y1, y2 = mixture_state(net.fluid, p["start_gas"])
                    kw["init"] = {**kw.get("init", {}), "Y1": y1, "Y2": y2}
                except ValueError as e:
                    self.m.error(str(e), id, "start_gas")
            for q, first in ((p.a if n == 0 else None, True), (p.b if n == len(marks) - 2 else None, False)):
                gate = self.sole_gate(q) if q is not None and q.kind == "port" else None
                if gate and gate.part.type.id == "valve" and gate.part["role"] == "intake" and self.burns and p["wall"] == "auto":
                    # the last 80 mm are cast into the hot head, and the bent port exchanges about twice the heat of a pipe (Depcik & Assanis 2002)
                    hot = min(gate.part["port_length"] or 0.08, 0.6 * length)
                    kw["head"] = (0.0, hot, gate.port[2], 2.0) if first else (length - hot, length, gate.port[2], 2.0)
            if kw.get("group") == "exhaust" and len(prof) > 3 and self.of("piston_port"):
                kw["dx_max"] = total / 54  # the steep waves of an expansion chamber need at least this
            net.pipe(name, a, b, length=length, profile=piece, bend_loss=bends * (x1 - x0) / total, **common, **kw)
            self.segments[id].append(Segment(name, x0, x1, offset))

    def end(self, p, key, place, side, diameter):
        """How a pipe end attaches; second result: channel in the head that lengthens the pipe."""
        g = self.group(key)
        gate = self.sole_gate(place) if place.kind == "port" else None
        if gate:
            channel = gate.port if gate.port and gate.port[0] > 0.002 else None
            if gate.links:
                (node, v), rest = gate.links[0], tuple(gate.links[1:])
            else:
                node, v, rest = self.node(gate.chamber), gate.valve, ()
            return End(node, valve=v, loss=gate.loss, stratify=gate.stratify, links=rest, fuel=self.fuel_port.get(place.key, -1)), channel
        own = self.owners.get(g, [])
        window = next(((n, q) for n, q in own if q.type.id == "box_muffler"), None)
        if window and self.alone(g):
            return self.box_end(window[1], window[0].split("#")[1], diameter), None
        node = self.node(key)
        kind = self.net.nodes[node]["kind"]
        loss = EDGES[p["edges"]]
        rad = None
        if kind == L.N_ATMOSPHERE:
            air = next((q for _, q in own if q.type.id == "open_air"), None)
            rad = air["opening"] if air else "none" if node != AIR else "unflanged"
        d = self.direction(g, key, place, side) if kind == L.N_JUNCTION else None
        return End(node, loss=loss, radiation=rad, dir=d), None

    # --- directions at a junction ------------------------------------------------------------------------------------------------------------------------------------
    def direction(self, g, key, place, side):
        """Unit vector from a junction into the pipe: streams that point the same way help each other."""
        ends = self.ends.get(g, [])
        cut = [k for k in self.gas.up if k[0] == "@" and self.group(k) == g]
        sign = 1.0 if side == "a" else -1.0
        part = next((self.m.parts[k[0]] for k in self.gas.up if k[0] in self.m.parts and self.group(k) == g and self.m.parts[k[0]].type.id in ("junction", "collector", "x_pipe", "resonator", "quarter_wave")), None)
        if cut:  # branch along a pipe: the pipe runs straight through, everything else joins at the angle of the drawing
            if place.kind == "pipe" and key in cut and place.id == key[1] and not any(e[2] is place for e in ends):
                return (sign, 0.0, 0.0)
            return (0.0, 1.0, 0.0)
        if part is None or part.type.id in ("resonator", "quarter_wave"):
            if len(ends) == 2 and part is None:
                first = ends[0][2] is place
                return (1.0, 0.0, 0.0) if first else (-1.0, 0.0, 0.0)
            if part is not None and place.kind == "port":
                return (-1.0, 0.0, 0.0) if place.port == "in" else (1.0, 0.0, 0.0)
            return (sign, 0.0, 0.0)
        if part.type.id == "collector":
            if place.kind == "port" and place.port == "out":
                return (1.0, 0.0, 0.0)
            inn = [e for e in ends if e[2].kind == "port" and e[2].port == "in"]
            k = next((j for j, e in enumerate(inn) if e[2] is place), 0)
            ang, fan = math.radians(part["merge_angle"]), 2 * math.pi * k / max(len(inn), 1)
            if len(inn) == 1:
                ang = 0.0
            return (-math.cos(ang), math.sin(ang) * math.cos(fan), math.sin(ang) * math.sin(fan))
        if part.type.id == "junction" and part["angles"] == "none" and len(ends) > 2:
            return (1.0, 0.0, 0.0)  # all the same way: no stream meets another head on, nothing is recovered
        if len(ends) == 2:
            return (1.0, 0.0, 0.0) if ends[0][2] is place else (-1.0, 0.0, 0.0)
        me = next((e for e in ends if e[2] is place), None)
        if me is None:
            return (sign, 0.0, 0.0)
        here = part.point("port") if part.type.id == "junction" else part.at
        d = self.m.pipes[me[0]]
        via = d.via if side == "a" else d.via[::-1]
        other = d.b if side == "a" else d.a
        to = via[0] if via else self.position(other)
        v = (to[0] - here[0], to[1] - here[1])
        n = math.hypot(*v)
        return (v[0] / n, v[1] / n, 0.0) if n > 1e-6 else (sign, 0.0, 0.0)

    def position(self, place: Place):
        if place.kind == "port":
            return self.m.parts[place.id].point(place.port, place.s)
        if place.kind == "pipe":
            d = self.m.pipes[place.id]
            a, b = (self.position(q) if q.kind != "pipe" else (0.0, 0.0) for q in (d.a, d.b))
            f = place.x / max(self.length(d), 1e-9)
            return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
        return place.xy

    # --- gates that share their port with others, or open into a volume --------------------------------------------------------------------------------------------------
    def open_gates(self):
        for key, gate in self.gates.items():
            g = self.group(key)
            if any(self.sole_gate(e[2]) is gate for e in self.ends.get(g, []) if e[2].kind == "port"):
                continue
            node = self.node(key)
            for n, (chamber, v) in enumerate(gate.links or ((self.node(gate.chamber), gate.valve),)):
                area = max(circle(gate.port[1]) if gate.port else 1e-3, 1e-7)
                self.where[gate.part.id].setdefault("neck", len(self.net.necks))
                self.net.neck(f"{gate.part.id}{'' if n == 0 else n + 1}", node, chamber, area, length=0.02, cd=1.0, valve=v,
                              radiation="unflanged" if node == AIR else None)
                if self.net.valves[v]["kind"] == L.V_CAM:
                    self.net.valves[v]["gain"] = 1.0

    def neck_nodes(self, p):
        a, b = self.node((p.id, "in")), self.node((p.id, "out"))
        if a == b:
            if self.used((p.id, "in")) or self.used((p.id, "out")):
                self.m.error("both ends lead to the same place", p.id)
            else:
                self.m.info("is not connected yet", p.id)
        return a, b, "unflanged" if AIR in (a, b) else None

    def through(self, p, area, valve=-1, length=None, cd=0.85, kind="plain", id=None, **kw):
        a, b, rad = self.neck_nodes(p)
        k = len(self.net.necks)
        self.net.neck(id or p.id, a, b, area, length=length if length is not None else 0.5 * math.sqrt(4 * area / math.pi), cd=cd, valve=valve, radiation=rad, kind=kind, **kw)
        self.where[p.id].update(neck=k, **({"valve": valve} if valve >= 0 else {}))
        return k

    def duct_areas(self):
        """Area of the pipes on both sides of every neck: decides how much a jet spreads, and its noise."""
        at = {}
        for p in self.net.pipes:
            for e, x in ((p.a, 0.0), (p.b, p.length)):
                at[e.node] = max(at.get(e.node, 0.0), p.channels * circle(float(p.diameter(x))))
        for k in self.net.necks:
            k.setdefault("duct", max(at.get(k["a"], 0.0), at.get(k["b"], 0.0)))

    # --- throttles, flaps, restrictors ----------------------------------------------------------------------------------------------------------------------------------------------
    def make_throttle(self, p):
        full = circle(p["diameter"])
        slot = self.input(p, "position")
        tab = self.net.table(butterfly() if p["kind"] == "butterfly" else np.linspace(0, 1, 181))
        v = self.valve(p, "control", full, table=tab, control=L.U_THROTTLE if slot < 0 else slot, min=p["idle_opening"] * full)
        self.through(p, full, v, cd=p["cd"])

    def make_carburettor(self, p):
        full = min(circle(p["diameter"]), circle(p["venturi"]) * 1.15)
        slot = self.input(p, "position")
        v = self.valve(p, "control", full, table=self.net.table(np.linspace(0, 1, 181)), control=L.U_THROTTLE if slot < 0 else slot, min=p["idle_opening"] * full)
        self.through(p, full, v, cd=0.88)

    def make_flap(self, p):
        full, slot = circle(p["diameter"]), self.input(p, "position")
        slot = self.control(p, "open") if slot < 0 else slot
        v = self.valve(p, "control", full, table=self.net.table(butterfly()), control=slot, min=p["leak"] * full, VF_TAU=p["response"], VF_X=p["open"])
        self.through(p, full, v, cd=p["cd"])

    def make_orifice(self, p):
        self.through(p, circle(p["diameter"]), cd=p["cd"], length=0.3 * p["diameter"])

    def make_relief_valve(self, p):
        full = circle(p["diameter"])
        place = next((b for a, b in self.mounts if a.key == (p.id, "sense")), None)
        mode = {"sense": L.WATCH_SENSE, "inlet": L.WATCH_INLET, "drop": L.WATCH_DROP, "vacuum": L.WATCH_VACUUM}[p["watches"]]
        watch = AIR
        if mode in (L.WATCH_SENSE, L.WATCH_VACUUM):
            if place is None:
                self.m.warn("its control line is not connected; it now watches its own inlet", p.id, "sense")
                mode = L.WATCH_INLET
            elif place.kind == "pipe":
                s = self.segment(place.id, place.x)
                watch = (s.net, place.x - s.x0 + s.offset)
            else:
                watch = self.node(place.key)
        if p["full_at"] <= p["opens_at"]:
            self.m.error("must be fully open at a higher pressure than it starts to open", p.id, "full_at")
        v = self.valve(p, "relief", full, control=self.input(p, "duty"), watch=watch, VI_SIDE=mode, VF_P0=p["opens_at"], VF_P1=p["full_at"], VF_TAU=p["response"])
        self.cell(p, "opens_at", "valves_f", v, L.VF_P0)
        self.cell(p, "full_at", "valves_f", v, L.VF_P1)
        self.through(p, full, v, cd=p["cd"])

    def make_reed_valve(self, p):
        v = self.valve(p, "reed", 0.0, frequency=p["frequency"], damping=p["damping"], gain=p["lift"] / p["full_open_pressure"], rest=0.0, xmax=p["lift"], width=p["area"] / p["lift"])
        self.through(p, p["area"], v, cd=0.8, length=0.02)
        self.where[p.id]["lift"] = p["lift"]

    def make_rotary_valve(self, p):
        r, x = self.row(p, "shaft")
        if r < 0 or not self.linked_shaft(p, "shaft"):
            self.m.warn("no shaft drives it, so it stays where it is", p.id, "shaft")
        ratio = float(p["ratio"]) * abs(x)
        turn = 360.0 / float(p["ratio"])  # shaft degrees for one turn of the valve
        o, c = p["opens"], p["closes"]
        if not 0 < c - o < turn:
            self.m.error(f"must close after it opens, within one turn ({turn:.0f}°)", p.id, "closes")
            c = o + 0.5 * turn
        th = np.linspace(0, turn, NTAB)
        y = np.zeros(NTAB)
        for s in (-2, -1, 0, 1, 2):
            t = th + s * turn
            y = np.maximum(y, np.clip((t - o) / p["ramp"], 0, 1) * np.clip((c - t) / p["ramp"], 0, 1))
        v = self.valve(p, "table", p["area"], table=self.net.table(y), cyl=-1, shaft=max(r, 0), VF_RATIO=ratio)
        self.through(p, p["area"], v, cd=p["cd"], length=0.02)

    # --- charging ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    def make_compressor(self, p):
        try:
            if p["map"]:
                ratio, eta, choke, top = maps.measured_compressor(p["map"], p["wheel"])
            else:
                ratio, eta, choke, top = maps.compressor_map(p["wheel"], p["inducer"], p["efficiency"], p["backsweep"])
        except ConfigError as e:
            self.m.error(str(e), p.id, "map" if p["map"] else "inducer")
            return
        a, b, _ = self.neck_nodes(p)
        r, x = self.row(p)
        self.lonely(p, r)
        row = self.net.machine("compressor", a, b, 0.8 * circle(p["inducer"]), 4.0 * p["wheel"], shaft=r, ratio=x, map=self.net.map(ratio, eta, choke), id=p.id, TF_R=p["wheel"] / 2, TF_NMAX=top, TF_BLADES=float(p["blades"]), TF_MECH=0.97, TF_WHINE=5.0e-3 * p["whine"])
        self.radiate(a, b)
        self.where[p.id].update(neck=self.net.machines[row]["neck"], machine=row, ratio=x, rotor=r)

    def make_turbine(self, p):
        table, top = -1, 0.0
        if p["map"]:
            try:
                q, top = maps.measured_turbine(p["map"])
                self.net.maps.append(np.stack([q, q, q]))
                table = len(self.net.maps) - 1
            except ConfigError as e:
                self.m.error(str(e), p.id, "map")
        slot = -1
        if p["variable"]:
            slot = self.input(p, "vanes")
            slot = self.control(p, "vane_open") if slot < 0 else slot
        a, b, _ = self.neck_nodes(p)
        r, x = self.row(p)
        self.lonely(p, r)
        row = self.net.machine("turbine", a, b, p["throat"], 3.0 * p["wheel"], shaft=r, ratio=x, map=table, control=slot, id=p.id, TF_R=p["wheel"] / 2, TF_ETA=p["efficiency"], TF_AREA=p["throat"], TF_NMAX=max(top, 1e-3), TF_BLADES=float(p["blades"]), TF_MECH=0.97)
        self.radiate(a, b)
        self.where[p.id].update(neck=self.net.machines[row]["neck"], machine=row, ratio=x, rotor=r)

    def make_blower(self, p):
        a, b, _ = self.neck_nodes(p)
        r, x = self.row(p)
        self.lonely(p, r)
        leak = p["leakage"] * p["displacement"] * 10000 / 60 / math.sqrt(1e5) * math.sqrt(1.2)  # share of the flow at 10000 rpm and 1 bar
        area = 2.0 * (p["displacement"] / 4) ** (2 / 3)
        row = self.net.machine("blower", a, b, area, 0.1, shaft=r, ratio=x, id=p.id, TF_VD=p["displacement"], TF_LEAK=leak, TF_MECH=p["mechanical"], TF_LOBES=float(p["lobes"]), TF_PULS=p["pulsation"] * 0.35, TF_PINT=p["internal_ratio"] if p["kind"] == "screw" else 1.0)
        self.radiate(a, b)
        self.where[p.id].update(neck=self.net.machines[row]["neck"], machine=row, ratio=x, rotor=r)

    def lonely(self, p, r):
        if r < 0 or not self.linked_shaft(p, "shaft"):
            self.m.warn("its shaft is not linked to anything", p.id, "shaft")

    def radiate(self, a, b):
        if AIR in (a, b):
            self.net.necks[-1]["radiation"] = "unflanged"

    # --- silencers and chains of pipes ------------------------------------------------------------------------------------------------------------------------------------------------------------
    def inner(self, p, name, a, b, length, role, T=None, **kw):
        """A pipe inside a part."""
        g = self.group((p.id, "in"))
        side, hops = self.side.get(g, ("", 0))
        out = {"group": side or ("exhaust" if self.engine else "")}
        if side == "exhaust" and self.burns:
            T = (T or 1.0) * max(1000.0 - 60.0 * hops, 550.0)
            out.update(wall_auto={"thickness": p.v.get("thickness", 1.5e-3), "emissivity": 0.75, "h_out": 25.0}, wall_temperature=0.62 * T, design_temperature=1.25 * T, init={"T": 0.8 * T, "Y1": 1.0}, reactive=True)
        else:
            out["wall_temperature"] = self.T0
        q = self.net.pipe(f"{p.id}.{name}", a, b, length=length, **{**out, **kw})
        self.where[p.id].setdefault("pipes", []).append((q.id, role))
        return q

    def around(self, p, port):
        """Diameter of whatever pipe is attached to a port."""
        for id, side, place in self.ends.get(self.group((p.id, port)), []):
            prof = self.shape(self.m.pipes[id])
            return prof[0][1] if side == "a" else prof[-1][1]
        return None

    def j(self, p, name):
        T = self.temperature(self.group((p.id, "in")))
        return self.net.node(f"{p.id}.{name}", "junction", T=T, Y1=1.0 if T > 400 and self.burns else 0.0)

    def make_catalyst(self, p, extra=0.0):
        pitch = 0.0254 / math.sqrt(p["cpsi"])
        wall = p.v.get("wall", 3.0e-4)
        if wall >= pitch:
            self.m.error("the walls are thicker than the cells", p.id, "wall")
            wall = 0.2 * pitch
        n = max(int(circle(p["diameter"]) / pitch**2), 1)
        d = (pitch - wall) * 2 / math.sqrt(math.pi)  # circle of equal area
        a, b = self.node((p.id, "in")), self.node((p.id, "out"))
        din, dout = self.around(p, "in") or 0.6 * p["diameter"], self.around(p, "out") or 0.6 * p["diameter"]
        na, nb = self.j(p, "a"), self.j(p, "b")
        self.inner(p, "cone1", self.free(a), End(na), p["cone"], "in", diameter=[din, p["diameter"]])
        q = self.inner(p, "brick", End(na), End(nb), p["length"], "core", diameter=d, channels=n, resistivity=extra)
        q.outline = p["diameter"]
        q.catalytic = bool(p.v.get("active", False))
        self.inner(p, "cone2", End(nb), self.free(b), p["cone"], "out", diameter=[p["diameter"], dout])
        self.where[p.id]["node"] = na

    def free(self, node, d=None):
        """End at a node that may be the open air."""
        return End(node, radiation="unflanged" if node == AIR else None, dir=d)

    def make_filter_dpf(self, p):
        # distributed resistance that gives the stated loss at 300 kg/h of exhaust at 600 degC
        rho = self.p0 / (287.0 * 873.0)
        u = 300 / 3600 / (rho * circle(p["diameter"]) * 0.7)
        self.make_catalyst(p, extra=p["drop"] / (u * p["length"]))

    def make_absorber(self, p):
        if p["core"] >= p["shell"]:
            self.m.error("the core must be smaller than the shell", p.id, "core")
            return
        a, b = self.node((p.id, "in")), self.node((p.id, "out"))
        core = self.inner(p, "core", self.free(a), self.free(b), p["length"], "core", diameter=p["core"])
        w1, w2 = self.net.node(f"{p.id}.w1", "wall"), self.net.node(f"{p.id}.w2", "wall")
        shell = self.inner(p, "shell", End(w1), End(w2), p["length"], "shell", T=0.85, area=math.pi / 4 * (p["shell"] ** 2 - p["core"] ** 2), resistivity=p["packing"])
        shell.outline = p["shell"]
        self.net.perforation(core.id, shell.id, 0.0, 0.0, p["length"], p["porosity"], p["hole"])

    def make_chamber_muffler(self, p):
        """Expansion chambers in a row; tubes that reach inside leave ring-shaped pockets around them."""
        n, tl, D = p["chambers"], p["tube_length"], p["shell"]
        din, dout = self.around(p, "in") or 0.05, self.around(p, "out") or 0.05
        tube = p["tube"] or din
        Lc = (p["length"] - (n - 1) * tl) / n
        ei, eo = (v if v >= 0.02 else 0.0 for v in (p["extend_in"], p["extend_out"]))
        if Lc <= ei + eo + 0.02:
            self.m.error("the tubes inside do not fit into the chamber", p.id, "extend_in" if ei >= eo else "extend_out")
            return
        if max(din, dout, tube) >= D:
            self.m.error("the shell must be wider than the pipes", p.id, "shell")
            return
        node, end = self.node((p.id, "in")), self.node((p.id, "out"))
        for j in range(n):
            last = j == n - 1
            feed, into = (din if j == 0 else tube), ei + (tl if j else 0.0)
            a = node
            if into > 0:
                a = self.j(p, f"a{j + 1}")
                self.inner(p, f"in{j + 1}", self.free(node), End(a), into, f"tube{j + 1}", diameter=feed)
            b = end if last and eo == 0 else self.j(p, f"b{j + 1}")
            self.inner(p, f"chamber{j + 1}", self.free(a), self.free(b), Lc - ei - eo, f"chamber{j + 1}", T=0.9, diameter=D)
            for nm, nod, ln, inner, sgn in (("n", a, ei, feed, -1), ("x", b, eo, dout if last else tube, 1)):
                if ln > 0:
                    w = self.net.node(f"{p.id}.{nm}{j + 1}", "wall")
                    q = self.inner(p, f"pocket{j + 1}{nm}", End(nod, dir=(sgn, 0, 0)), End(w), ln, f"chamber{j + 1}", T=0.9, area=math.pi / 4 * (D**2 - inner**2))
                    q.outline = D
            node = b
        if eo > 0:
            self.inner(p, "exit", End(node), self.free(end), eo, "out", diameter=dout)

    def make_box_muffler(self, p):
        """A chamber whose sound field is resolved in three dimensions."""
        ends = {}
        for port, key, back in (("in", "in", False), ("in2", "in2", False), ("out", "out", True), ("out2", "out2", True)):
            if self.used((p.id, port)):
                d = self.around(p, port) or 0.05
                ends[port] = (p[f"{key}_y"], p[f"{key}_z"], p.v.get(f"{key}_depth", 0.0), d, back)
        cell = p["cell"] or min(0.03, 0.2 * min(p["width"], p["height"] if p["shape"] != "round" else p["width"]))
        try:
            box = Box(p["length"], p["width"], p["height"], p["shape"], cell, ends, p["baffles"], p["baffle_open"], p["packing"])
        except ConfigError as e:
            self.m.error(str(e), p.id)
            box = Box(p["length"], p["width"], p["height"], p["shape"], max(cell, 0.04))
        g = self.group((p.id, "in"))
        T = self.temperature(g)
        hot = self.is_hot(g) and self.burns
        surface = 2 * box.area + math.pi * math.sqrt(p["width"] * (p["height"] if p["shape"] != "round" else p["width"])) * p["length"]
        self.net.node(p.id, "volume", V=box.volume, T=T, Y1=1.0 if hot else 0.0, hA=30.0 * surface if hot else 5.0 * surface, Tw=0.75 * T if hot else self.T0)
        self.net.chambers.append({"node": p.id, "iv": box.iv, "faces": box.faces, "props": box.props})
        self.boxes = {**getattr(self, "boxes", {}), p.id: (len(self.net.chambers) - 1, box, ends)}
        self.where[p.id].update(node=p.id, lattice=len(self.net.chambers) - 1, dims=box.dims)
        for q, port, node in [t for t in self.stubs if t[0] is p]:
            self.box_stub(q, port, node)
        for port in ends:
            if not self.alone(self.group((p.id, port))):
                self.node((p.id, port))

    def box_end(self, p, port, diameter):
        k, box, ends = self.boxes[p.id]
        if port not in box.windows:
            return End(self.wall())
        depth = ends[port][2]
        w = End(p.id, loss=0.3, window=(k, tuple(box.windows[port])))
        if depth < 0.01:
            return w
        nd = self.net.node(f"{p.id}.{port}", "junction", T=self.temperature(self.group((p.id, port))))
        self.inner(p, f"tube_{port}", End(nd), w, depth, port, diameter=diameter)
        return End(nd, dir=(-1.0, 0.0, 0.0))

    def box_stub(self, p, port, node):
        """Several pipes or a part bolted to one opening of the box: they meet in front of it."""
        if p.id not in getattr(self, "boxes", {}):
            self.stubs.append((p, port, node))
            return
        k, box, ends = self.boxes[p.id]
        if port in box.windows:
            d = ends[port][3]
            self.inner(p, f"tube_{port}", End(node, dir=(1.0, 0.0, 0.0)), End(p.id, loss=0.3, window=(k, tuple(box.windows[port]))), max(ends[port][2], 0.03), port, diameter=d)

    def make_resonator(self, p):
        a = self.node((p.id, "in"))
        T = self.temperature(self.group((p.id, "in")))
        vol = self.net.node(f"{p.id}.volume", "volume", V=p["volume"], T=max(0.85 * T, self.T0), hA=2.0, Tw=max(0.6 * T, self.T0), Y1=1.0 if T > 400 and self.burns else 0.0)
        self.inner(p, "neck", End(a, dir=(0, 1, 0)), End(vol), p["neck_length"], "neck", diameter=p["neck_diameter"])
        self.where[p.id]["node"] = vol

    def make_quarter_wave(self, p):
        a = self.node((p.id, "in"))
        self.inner(p, "branch", End(a, dir=(0, 1, 0)), End(self.net.node(f"{p.id}.end", "wall")), p["length"], "branch", T=0.85, diameter=p["diameter"])

    def make_x_pipe(self, p):
        if not any(self.used((p.id, q)) for q in ("in1", "in2", "out1", "out2")):
            self.m.info("is not connected to anything", p.id)
            return
        centre = self.net.node(p.id, "junction", T=self.temperature(self.group((p.id, "in1"))))
        half = math.radians(p["angle"] / 2)
        for port, sx, sy in (("in1", -1, -1), ("in2", -1, 1), ("out1", 1, -1), ("out2", 1, 1)):
            if not self.used((p.id, port)):
                continue
            nd = self.node((p.id, port))
            leg = End(centre, dir=(sx * math.cos(half), sy * math.sin(half), 0.0))
            a, b = (self.free(nd), leg) if sx < 0 else (leg, self.free(nd))
            self.inner(p, port, a, b, p["length"], port, diameter=p["diameter"])
        self.where[p.id]["node"] = centre

    # --- instruments, sources ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    def make_mouth_hole(self, p):
        a = self.node((p.id, "bore"))
        if a == AIR:
            self.m.warn("is not on a pipe or volume", p.id, "bore")
            return
        blow = self.control(p, "blow", label="Blowing pressure", unit="Pa", scale=p["pressure"])
        self.control(p, "lip", label="Lips to edge", unit="mm", scale=p["window"] * 1e3)
        self.net.neck(p.id, a, AIR, p["area"], length=p["length"], cd=0.61, radiation="unflanged", kind="jet", control=blow, window=p["window"], channel=p["height"], offset=p["offset"], full_pressure=p["pressure"], turbulence=p["turbulence"],
                      end_correction=0.85 if self.net.nodes[a]["kind"] == L.N_VOLUME else 0.6)
        self.where[p.id]["neck"] = len(self.net.necks) - 1

    def mouth(self, p, unit="kPa"):
        slot = self.control(p, "blow", label="Blowing pressure", unit=unit, scale=p["pressure"] / 1e3)
        self.net.node(f"{p.id}.mouth", "atmosphere", p=self.p0 + p["blow"] * p["pressure"], blow=(slot, p["pressure"], self.p0))
        return f"{p.id}.mouth"

    def make_reed_mouth(self, p):
        v = self.valve(p, "reed", 0.0, frequency=p["frequency"], damping=p["damping"], gain=-p["rest"] / p["closing_pressure"], rest=p["rest"], xmax=1.6 * p["rest"], width=p["width"])
        self.net.neck(p.id, self.mouth(p), self.node((p.id, "bore")), p["area"], length=0.002, cd=0.9, valve=v)
        self.where[p.id].update(neck=len(self.net.necks) - 1, valve=v, lift=1.6 * p["rest"])

    def make_lips(self, p):
        tension = self.control(p, "tension", label="Lip tension")
        v = self.valve(p, "reed", 0.0, control=tension, frequency=p["frequency"], damping=p["damping"], gain=p["lift_per_pascal"], rest=p["rest"], xmax=p["max_lift"], width=p["width"])
        self.net.neck(p.id, self.mouth(p), self.node((p.id, "bore")), 16e-6, length=0.0015, cd=0.9, valve=v)
        self.where[p.id].update(neck=len(self.net.necks) - 1, valve=v, lift=p["max_lift"])

    def make_tone_hole(self, p):
        a = self.node((p.id, "bore"))
        if a == AIR:
            self.m.warn("is not on a pipe", p.id, "bore")
            return
        area = circle(p["diameter"])
        v = self.valve(p, "control", area, control=self.control(p, "open", label=p.title), min=0.0)
        self.net.neck(p.id, a, AIR, area, length=p["length"], cd=0.7, valve=v, radiation="flanged")
        self.where[p.id].update(neck=len(self.net.necks) - 1, valve=v)

    def make_speaker(self, p):
        b = self.node((p.id, "port"))
        kind = {"sweep": 0.0, "sine": 1.0, "noise": 2.0, "pulse": 3.0}[p["sound"]]
        k = len(self.net.necks)
        if b == AIR:
            self.m.warn("is not connected to anything", p.id, "port")
            return
        self.net.neck(p.id, AIR, b, 1e-3, length=0.01, kind="speaker", sound=kind, f0=p["frequency"], f1=p["frequency_end"], period=p["period"], level=p["level"])
        self.cell(p, "frequency", "necks_f", k, L.KF_P2)
        self.cell(p, "level", "necks_f", k, L.KF_P5)
        self.where[p.id]["neck"] = k

    # --- loads on shafts --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    def make_load(self, p):
        r, x = self.row(p)
        self.lonely(p, r)
        if r >= 0:
            k = self.net.load("power", r, x, LF_T=p["torque"], LF_REF=p["reference"] * math.pi / 30, LF_EXP=p["exponent"])
            self.cell(p, "torque", "loads_f", k, L.LF_T)
            self.where[p.id].update(load=k, rotor=r, ratio=x)

    def make_motor(self, p):
        r, x = self.row(p)
        self.lonely(p, r)
        if r >= 0:
            slot = self.input(p, "demand")
            slot = self.control(p, "demand", lo=-1.0, hi=1.0) if slot < 0 else slot
            k = self.net.load("motor", r, x, control=slot, LF_T=p["torque"], LF_P=p["power"])
            self.where[p.id].update(load=k, rotor=r, ratio=x)

    def make_clutch(self, p):
        (a, xa), (b, xb) = self.row(p, "a"), self.row(p, "b")
        if a < 0 or b < 0 or a == b:
            self.m.warn("needs a different shaft on each side", p.id)
            return
        slot = self.input(p, "engage")
        slot = self.control(p, "engaged") if slot < 0 else slot
        # the clutch compares xa * wa with xb * wb; torque and ratio are written for shaft a
        k = self.net.clutch(a, b, p["torque"] * abs(xa), xb / xa, control=slot)
        self.where[p.id].update(clutch=k, rotor=a, rotor2=b, ratio=xa)

    def make_vehicle(self, p):
        r, x = self.row(p)
        self.lonely(p, r)
        if r < 0:
            return
        try:
            gears = [float(g) for g in str(p["gears"]).replace(";", ",").split(",") if g.strip()]
            assert gears and min(gears) > 0
        except (ValueError, AssertionError):
            self.m.error("write the ratios separated by commas, for example 3.6, 2.1, 1.4", p.id, "gears")
            gears = [3.6, 2.1, 1.45, 1.1, 0.9, 0.75]
        rw, m = p["wheel_radius"], p["mass"]
        wheel = max([*self.rows.values(), 0]) + 1
        self.rows[("wheel", p.id)] = wheel
        self.vehicle_rows = {**getattr(self, "vehicle_rows", {}), wheel: m * rw * rw * 1.04}
        engage = self.net.control(f"{p.id}.clutch", 0.0, 0, 1, f"{p.title}: clutch")
        ratio = self.net.control(f"{p.id}.ratio", gears[0] * p["final_drive"], 0, 100, f"{p.title}: overall ratio")
        brake, slope = self.control(p, "brake"), self.control(p, "slope")
        self.net.control(f"{p.id}.gear", float(p["gear"]), 0, len(gears), f"{p.title}: gear")
        self.live[(p.id, "gear")] = ("control", f"{p.id}.gear", 1.0)
        p.ratio, p.row, p.wheel = x, r, wheel
        cap = 2.5 * self.net_torque_guess() + 60.0
        c = self.net.clutch(r, wheel, cap * abs(x), 1.0, control=engage, ratio_control=ratio, efficiency=p["driveline"])
        k = self.net.load("road", wheel, 1.0, control=brake, control2=slope, LF_DRAG=p["drag_area"], LF_ROLL=p["rolling"] * m * 9.81, LF_BRAKE=m * 9.81, LF_WHEEL=rw)
        self.where[p.id].update(load=k, rotor=r, ratio=x, wheel=wheel, clutch=c, gears=gears, final=p["final_drive"], radius=rw)

    def net_torque_guess(self):
        return 1.2e5 * sum(c["f"]["CF_VDISP"] for c in self.net.cylinders) * 10 / (4 * math.pi)

    def make_knob(self, p):
        if p["hi"] == p["lo"]:
            self.m.error("needs a range: smallest and largest are equal", p.id, "hi")
        self.control(p, "value", lo=min(p["lo"], p["hi"]), hi=max(p["lo"], p["hi"]), label=p["name"] or p.title, unit=p["unit"] or "")

    # --- where to look ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
    def segment(self, pipe, x) -> Segment:
        seg = self.segments[pipe]
        return next((s for s in seg if x <= s.x1 + 1e-9), seg[-1])

    def sensing(self):
        for g, j in self.fuel_node.items():
            node = self.node(g)
            if self.net.nodes[node]["kind"] in (L.N_JUNCTION, L.N_VOLUME):
                self.net.nodes[node]["fuel"] = j
            else:
                self.m.warn("fuel can only be added to a pipe, a junction or a volume")
