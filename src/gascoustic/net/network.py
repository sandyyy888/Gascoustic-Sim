"""Describe a network of pipes and nodes, then compile it into arrays for the kernels.

    net = Network()
    net.pipe("tube", "wall", "ambient", length=0.5, diameter=0.02)
    net.probe("end", pipe="tube", x=0.01)
    sim = net.build(sim_rate=48000)
    out = sim.run(0.1)

Units are SI throughout. Pipe ends attach to nodes; nodes are walls, atmospheres, volumes or
junctions. Everything an engine needs (cylinders, valves, turbo parts) is built from these.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..gas.thermo import DissociationTable, Mixture, WorkingFluid
from . import layout as L

# relaxation modes for the acoustic boundary layer, fitted to the exact Zwikker-Kosten / Zielke
# kernel over nearly six decades of (frequency x radius^2 / viscosity). See docs/VALIDATION.md.
LOSS_MODES = {
    0: np.zeros((2, 0)),
    4: np.array([[7.082048e01, 1.351558e03, 2.469283e04, 5.448022e05],
                 [15.549168, 67.873762, 288.904884, 1878.576432]]),
    6: np.array([[3.670310e01, 2.727707e02, 1.989060e03, 1.435913e04, 1.043316e05, 1.184566e06],
                 [7.455637, 20.82666, 56.158769, 150.600907, 413.491277, 2652.851397]]),
    8: np.array([[2.917958e01, 1.307017e02, 5.757874e02, 2.528738e03, 1.106835e04, 4.849079e04,
                  2.222331e05, 1.997390e06],
                 [5.123644, 10.628128, 22.56494, 47.270262, 98.808508, 207.875517, 483.033431,
                  3429.128666]]),
}
# Silva et al. (2009): n1, d1, d2 of the radiation impedance of a pipe end
RADIATION = {"unflanged": (0.167, 1.393, 0.457), "flanged": (0.182, 1.825, 0.649)}
NTAB = 1441


@dataclass
class End:
    """How a pipe end attaches to a node."""

    node: str
    valve: int = -1
    loss: float = 0.5  # entry loss coefficient for flow from a volume into the pipe
    dir: tuple | None = None  # unit vector from the node into the pipe (junction momentum)
    fuel: int = -1  # injector that feeds the gas entering the node here
    window: tuple | None = None  # (chamber, cells) this end looks into, for chambers resolved in 3D
    radiation: str | None = None
    stratify: float = 0.0  # two-stroke scavenging: 0 perfect mixing, 1 perfect displacement
    links: tuple = ()  # further (node, valve) pairs facing the same pipe end (rotary ports)


@dataclass
class Pipe:
    id: str
    a: End
    b: End
    length: float
    profile: list  # [(x, diameter), ...]
    channels: int = 1
    roughness: float = 4.5e-5
    wall_temperature: float | None = None  # None: adiabatic
    wall_auto: dict | None = None
    heat: float = 1.0
    friction: float = 1.0
    bend_loss: float = 0.0
    resistivity: float = 0.0  # packing flow resistivity, Pa s/m2
    acoustic_loss: float = 1.0
    design_temperature: float | None = None
    dx: float | None = None
    head: tuple | None = None  # (x0, x1, wall temperature, heat factor): the stretch inside the cylinder head
    dx_max: float | None = None  # never coarser than this, whatever the sample rate
    init: dict = field(default_factory=dict)
    reactive: bool = False  # leftover fuel may burn in it if it is hot enough
    catalytic: bool = False
    path: list | None = None  # polyline for the schematic
    outline: float | None = None  # drawn diameter, if different from the flow diameter
    group: str = ""
    # filled by build()
    start: int = 0
    n: int = 0
    h: float = 0.0

    def diameter(self, x):
        xs, ds = zip(*self.profile)
        return np.interp(x, xs, ds)


class Network:
    def __init__(self, fluid: WorkingFluid | None = None, p=101325.0, T=293.15, loss_modes=4, mixing=True):
        self.fluid = fluid or WorkingFluid(["air"])
        self.p, self.T = float(p), float(T)
        self.loss_modes, self.mixing = loss_modes, mixing
        self.live = False  # speed before detail: pipes shorter than a cell are treated as one cell long
        self.margin = 1.45  # cells are this much longer than sound travels in one sample: room for the speed of the gas
        self.nodes: dict[str, dict] = {}
        self.pipes: list[Pipe] = []
        self.valves: list[dict] = []
        self.necks: list[dict] = []
        self.tables: list[np.ndarray] = []
        self.cylinders: list[dict] = []
        self.perforations: list[dict] = []
        self.probes: list[dict] = []
        self.hidden: list[dict] = []  # measuring points of the program itself, for example inside mufflers
        self.controls: dict[str, dict] = {}
        self.crank: dict | None = None  # settings of the main shaft (X_... columns) and of live inputs (U_...)
        self.shafts: list[dict] = []  # further shafts, X_... columns
        self.machines: list[dict] = []  # turbines, compressors, blowers
        self.maps: list[np.ndarray] = []
        self.loads: list[dict] = []
        self.clutches: list[dict] = []
        self.injectors: list[dict] = []
        self.chambers: list[dict] = []  # volumes whose sound field is resolved in 3D
        self.octane = 95.0
        self.flow_noise = 0.0  # scale of turbulence noise at valves and in pipes (1 = physical estimate)
        self.pipe_noise = None  # the same for the turbulence inside the pipes alone; None: as flow_noise
        self.turbulence = True  # carry turbulence energy along the pipes
        self.notes: list[str] = []
        self.meta: dict[str, Any] = {}
        self.node("ambient", "atmosphere")

    # --- description ----------------------------------------------------------------------------
    def node(self, id, kind, **kw):
        kinds = {"wall": L.N_WALL, "volume": L.N_VOLUME, "junction": L.N_JUNCTION, "atmosphere": L.N_ATMOSPHERE}
        if kind not in kinds:
            raise ValueError(f"node '{id}': unknown kind '{kind}' (use {', '.join(kinds)})")
        if id in self.nodes:
            raise ValueError(f"node '{id}' is defined twice")
        self.nodes[id] = {"kind": kinds[kind], "p": self.p, "T": self.T, "Y1": 0.0, "Y2": 0.0,
                          "V": 0.0, "hA": 0.0, "Tw": self.T, "pos": None, **kw}
        return id

    def table(self, values):
        """Register a lookup table over [0, 1]."""
        v = np.asarray(values, float)
        x = np.linspace(0, 1, len(v))
        self.tables.append(np.interp(np.linspace(0, 1, NTAB), x, v))
        return len(self.tables) - 1

    def control(self, name, value=0.0, lo=0.0, hi=1.0, label=None, unit="", scale=1.0):
        """A live input that valves, holes and jets can follow; returns its slot.

        `scale` and `unit` say what a value of 1 means to the user (for example 500 Pa).
        """
        if name not in self.controls:
            slot = L.U_USER + len(self.controls)
            if slot >= L.NU:
                raise ValueError(f"too many live controls (at most {L.NU - L.U_USER})")
            nice = re.sub(r"(?<=[a-z])(?=\d)", " ", name.replace("_", " "))
            self.controls[name] = {"slot": slot, "value": value, "lo": lo, "hi": hi,
                                   "label": label or nice[:1].upper() + nice[1:], "unit": unit, "scale": scale}
        return self.controls[name]["slot"]

    def valve(self, kind="const", area=0.0, **kw):
        """An opening that changes. Further settings go by name, or by column (VI_..., VF_...)."""
        kinds = {"const": L.V_CONST, "table": L.V_TABLE, "control": L.V_CONTROL, "reed": L.V_REED, "cam": L.V_CAM, "relief": L.V_RELIEF}
        self.valves.append({"kind": kinds[kind], "area": area, **kw})
        return len(self.valves) - 1

    # --- rotation, machines, fuel -----------------------------------------------------------------
    def shaft(self, **columns):
        """A further shaft (besides the main one, row 0). Returns its row."""
        self.shafts.append(columns)
        return len(self.shafts)

    def machine(self, kind, a, b, area, length, shaft=-1, ratio=1.0, map=-1, control=-1, id=None, **columns):
        """Compressor, turbine or blower between nodes a and b, on a shaft. Returns its row."""
        row = len(self.machines)
        self.machines.append({"kind": kind, "neck": len(self.necks), "shaft": shaft, "map": map, "control": control,
                              "f": {"TF_RATIO": ratio, "TF_MECH": 1.0, "TF_TREF": 298.15, "TF_PREF": 1.0e5, "TF_PINT": 1.0, **columns}})
        self.neck(id or f"machine{row}", a, b, area, length=length, cd=0.9, kind=kind, machine=row, end_correction=0.0)
        return row

    def map(self, ratio, eta, choke):
        """Register a compressor map: tables over speed (rows) and flow, choking flow of each speed line."""
        m = np.zeros((3, L.MAP_NS, L.MAP_NM))
        m[0], m[1], m[2] = ratio, eta, np.asarray(choke, float)[:, None]
        self.maps.append(m)
        return len(self.maps) - 1

    def load(self, kind, shaft, ratio=1.0, control=-1, control2=-1, **columns):
        kinds = {"power": L.L_POWER, "motor": L.L_MOTOR, "road": L.L_ROAD}
        self.loads.append({"i": (kinds[kind], shaft, control, control2), "f": {"LF_RATIO": ratio, "LF_REF": 1.0, "LF_WHEEL": 1.0, **columns}})
        return len(self.loads) - 1

    def clutch(self, a, b, torque, ratio=1.0, control=-1, ratio_control=-1, efficiency=1.0):
        self.clutches.append({"i": (a, b, control, ratio_control), "f": (torque, ratio, 0.0, 0.0, efficiency)})
        return len(self.clutches) - 1

    def injector(self, lam=1.0, film=0.0, tau=0.25, control=-1, rich=0.0, flow_ref=0.0):
        """Meters fuel to the air passing an End(fuel=...) or a node(fuel=...). lam: factor on the live control."""
        fl = self.fluid
        hv = float(fl.components[2].h(300.0)) - 0.5 * (fl.reaction.h_vap if fl.reaction else 0.0)
        self.injectors.append({"i": (control,), "f": (lam, film, tau, 0.0, rich, hv, flow_ref, 0.0)})
        return len(self.injectors) - 1

    def pipe(self, id, a, b, length, diameter=None, profile=None, area=None, **kw):
        if any(p.id == id for p in self.pipes):
            raise ValueError(f"pipe '{id}' is defined twice")
        if length <= 0:
            raise ValueError(f"pipe '{id}': length must be positive")
        if area is not None:
            diameter = math.sqrt(4 * area / math.pi)
        if profile is None:
            if diameter is None:
                raise ValueError(f"pipe '{id}' needs a diameter or a profile")
            d = list(diameter) if isinstance(diameter, (list, tuple)) else [diameter]
            d = d * 2 if len(d) == 1 else d
            profile = [(length * i / (len(d) - 1), float(v)) for i, v in enumerate(d)]
        profile = sorted((float(x), float(d)) for x, d in profile)
        if min(d for _, d in profile) <= 0:
            raise ValueError(f"pipe '{id}': diameters must be positive")
        ends = []
        for e, s in ((a, 1.0), (b, -1.0)):
            e = End(e) if isinstance(e, str) else (End(**e) if isinstance(e, dict) else e)
            if e.valve >= 0 and self.nodes.get(e.node, {}).get("kind") == L.N_JUNCTION:
                raise ValueError(f"pipe '{id}': a valve cannot sit on junction '{e.node}'; use a volume")
            if e.node == "wall" and "wall" not in self.nodes:
                self.node("wall", "wall")
            if e.dir is None:
                e.dir = (s, 0.0, 0.0)
            n = math.sqrt(sum(v * v for v in e.dir))
            e.dir = tuple(v / n for v in e.dir)
            ends.append(e)
        p = Pipe(id, ends[0], ends[1], float(length), profile, **kw)
        self.pipes.append(p)
        return p

    def neck(self, id, a, b, area, length=0.0, cd=0.7, valve=-1, radiation=None, kind="plain", **kw):
        """Lumped short passage (orifice, tone hole, leak, air jet) between two nodes."""
        for n in (a, b):
            if n == "wall":
                raise ValueError(f"neck '{id}' cannot end at a wall")
        self.necks.append({"id": id, "a": a, "b": b, "area": area, "length": length, "cd": cd,
                           "valve": valve, "radiation": radiation, "kind": kind, **kw})

    def perforation(self, a, b, start_a, start_b, length, porosity, hole_diameter, thickness=1.5e-3,
                    cd=0.8, resistance=0.0, grazing=0.3):
        """Couple pipes a and b through a perforated wall over a common length."""
        self.perforations.append(dict(a=a, b=b, start_a=start_a, start_b=start_b, length=length,
                                      porosity=porosity, d=hole_diameter, t=thickness, cd=cd,
                                      res=resistance, graze=grazing))

    def probe(self, id, pipe=None, x=0.0, node=None, kind="pressure", label=None, **kw):
        """A signal to record: a place on a pipe, a node, or tap=(array, row, column) for anything else."""
        if any(p["id"] == id for p in self.probes):
            raise ValueError(f"probe '{id}' is defined twice")
        self.probes.append({"id": id, "pipe": pipe, "x": float(x), "node": node, "kind": kind,
                            "label": label or id, **kw})

    def get_pipe(self, id) -> Pipe:
        for p in self.pipes:
            if p.id == id:
                return p
        raise ValueError(f"no pipe named '{id}'. Pipes: {', '.join(p.id for p in self.pipes)}")

    # --- compilation ----------------------------------------------------------------------------
    def build(self, sim_rate=48000.0, cfl=0.92, seed=1):
        from .simulation import Simulation

        return Simulation(self, float(sim_rate), cfl, seed)

    def locate(self, probe):
        """(type, index, array, column) and interpolation weight of a probe."""
        if probe.get("tap") is not None:
            array, row, col = probe["tap"]
            return (L.P_TAP, row, array, col), 0.0
        if probe["node"] is not None:
            names = list(self.nodes)
            if probe["node"] not in names:
                raise ValueError(f"probe '{probe['id']}': no node named '{probe['node']}'")
            return (L.P_NODE, names.index(probe["node"]), 0, 0), 0.0
        p = self.get_pipe(probe["pipe"])
        x = min(max(probe["x"], 0.0), p.length)
        s = x / p.h - 0.5
        i = min(max(int(math.floor(s)), 0), max(p.n - 2, 0))
        w = min(max(s - i, 0.0), 1.0) if p.n > 1 else 0.0
        return (L.P_PIPE, p.start + i, 0, 0), w

    def compile(self, sim_rate, cfl):
        fluid = self.fluid
        names = list(self.nodes)
        idx = {n: i for i, n in enumerate(names)}
        for p in self.pipes:
            for e in (p.a, p.b):
                for n in (e.node, *(n for n, _ in e.links)):
                    if n not in idx:
                        raise ValueError(f"pipe '{p.id}' connects to unknown node '{n}'")
        for k in self.necks:
            for n in (k["a"], k["b"]):
                if n not in idx:
                    raise ValueError(f"neck '{k['id']}' connects to unknown node '{n}'")

        # 1. grid: cells as large as the time step allows, so every pipe runs near CFL 1
        def peak(p, key, default):  # initial values may be given as profiles [(x, value), ...]
            v = p.init.get(key, default)
            return max(q for _, q in v) if isinstance(v, (list, tuple)) else float(v)

        def cells(p):
            T = p.design_temperature or peak(p, "T", self.T)
            c = float(fluid.sound_speed(T, peak(p, "Y1", 0.0), peak(p, "Y2", 0.0)))
            want = p.dx or min(self.margin * c / (sim_rate * cfl), p.dx_max or 1e9)
            p.n = max(1, int(p.length / want + 1e-9))
            if p.n == 1 and p.length < want:
                self.notes.append(f"pipe '{p.id}' ({p.length * 1e3:.0f} mm) is shorter than one cell "
                                  f"({want * 1e3:.0f} mm); it will slow the simulation down")
            p.h = p.length / p.n
            if self.live and p.n == 1:  # one short pipe would halve the speed of the whole machine
                p.h = max(p.h, 0.8 * want)

        for p in self.pipes:
            cells(p)
        # volumes too small for explicit coupling become (implicit) junctions
        face = {n: 0.0 for n in names}
        for p in self.pipes:
            for e, x in ((p.a, 0.0), (p.b, p.length)):
                face[e.node] += p.channels * math.pi / 4 * float(p.diameter(x)) ** 2 * p.h
        for n, d in self.nodes.items():
            if d["kind"] == L.N_VOLUME and d.get("cyl") is None and d["V"] < 1.5 * face[n]:
                if any(e.node == n and e.valve >= 0 for p in self.pipes for e in (p.a, p.b)):
                    self.notes.append(f"volume '{n}' was enlarged from {d['V'] * 1e6:.0f} to {1.5e6 * face[n]:.0f} cc "
                                      "to match the grid; use a finer grid for its true size")
                    d["V"] = 1.5 * face[n]
                else:
                    d["kind"] = L.N_JUNCTION
                    self.notes.append(f"volume '{n}' is so small that it is treated as a junction")

        # 2. cell arrays
        N = sum(p.n + 2 * L.NG for p in self.pipes) + 1
        N = max(N, 2 * L.NG + 2)
        S, W, G = np.zeros((L.NS, N)), np.zeros((L.NW, N)), np.zeros((L.NGEO, N))
        pipe_i = np.zeros((len(self.pipes), 2), np.int64)
        react = []
        pos = 0
        G[L.G_IDX], G[L.G_DH], G[L.G_RGH], G[L.G_SHAPE], G[L.G_KD] = 1.0, 0.05, 1e-3, 1.0, 47.0

        def fill(sl, p, T, u, Y1, Y2):
            R, e = fluid.R(Y1, Y2), fluid.e(T, Y1, Y2)
            rho = p / (R * T)
            S[L.RHO, sl], S[L.MOM, sl] = rho, rho * u
            S[L.ENE, sl] = rho * (e + 0.5 * u * u)
            S[L.SP1, sl], S[L.SP2, sl], S[L.TEM, sl] = rho * Y1, rho * Y2, T
            S[L.TKE, sl] = rho * 1e-3

        fill(slice(0, N), self.p, self.T, 0.0, 0.0, 0.0)
        for k, p in enumerate(self.pipes):
            p.start = pos + L.NG
            sl = slice(p.start, p.start + p.n)
            pipe_i[k] = p.start, p.start + p.n
            pos += p.n + 2 * L.NG
            xf = p.h * np.arange(p.n + 1)
            xc = 0.5 * (xf[1:] + xf[:-1])
            q = p.channels * math.pi / 4
            sub = np.linspace(0, 1, 9)
            # exact-ish cell volumes, so cones keep their true volume
            vol = np.array([np.trapezoid(q * p.diameter(a + sub * p.h) ** 2, a + sub * p.h) for a in xf[:-1]])
            af = q * p.diameter(xf) ** 2
            g = slice(p.start - L.NG, p.start + p.n + L.NG)
            G[L.G_IDX, g] = 1.0 / p.h
            G[L.G_AF, p.start:p.start + p.n + 1] = af
            G[L.G_IV, sl] = 1.0 / vol
            G[L.G_DA, sl] = np.diff(af) / vol
            am = vol / p.h
            G[L.G_DL, sl] = np.diff(af) / p.h / am
            G[L.G_DH, sl] = np.sqrt(am / q)
            G[L.G_RGH, sl] = p.roughness / G[L.G_DH, sl]
            G[L.G_KB, sl] = p.bend_loss / p.length
            G[L.G_FM, sl] = p.friction
            G[L.G_RES, sl] = p.resistivity
            G[L.G_AC, sl] = p.acoustic_loss
            i0 = {"p": self.p, "T": self.T, "u": 0.0, "Y1": 0.0, "Y2": 0.0, **p.init}
            vals = {kk: np.interp(xc, *zip(*v)) if isinstance(v, (list, tuple)) else np.full(p.n, float(v))
                    for kk, v in i0.items()}
            fill(sl, vals["p"], vals["T"], vals["u"], vals["Y1"], vals["Y2"])
            adiabatic = p.wall_temperature is None and p.wall_auto is None
            G[L.G_HM, sl] = 0.0 if adiabatic else p.heat
            G[L.G_TW, sl] = p.wall_temperature if p.wall_temperature is not None else vals["T"]
            if p.head and not adiabatic:
                x0, x1, Tw, factor = p.head
                share = np.clip((np.minimum(xc + p.h / 2, x1) - np.maximum(xc - p.h / 2, x0)) / p.h, 0.0, 1.0)
                G[L.G_TW, sl] += share * (Tw - G[L.G_TW, sl])
                G[L.G_HM, sl] *= 1.0 + share * (factor - 1.0)
            if adiabatic:
                G[L.G_KR, sl] = 0.0
            for a, b in ((p.start - L.NG, p.start), (p.start + p.n, p.start + p.n + L.NG)):
                src = p.start if b == p.start else p.start + p.n - 1
                S[:, a:b] = S[:, [src]]
            if p.catalytic:
                react.extend(-1 - q for q in range(p.start, p.start + p.n))
            elif p.reactive:
                react.extend(range(p.start, p.start + p.n))

        # 3. nodes, ports, radiation loads
        ports: list[tuple] = []
        groups = 0
        for k, p in enumerate(self.pipes):
            for e, cell, face_, sgn, x in ((p.a, p.start, p.start, 1, 0.0), (p.b, p.start + p.n - 1, p.start + p.n, -1, p.length)):
                g = -1
                if e.links:
                    g, groups = groups, groups + 1
                ports.append((p, e, cell, face_, sgn, k, x, e.node, e.valve, g))
                for node, valve in e.links:
                    ports.append((p, e, cell, face_, sgn, k, x, node, valve, g))
        ports.sort(key=lambda t: idx[t[7]])
        rad, sources = [], []

        def radiation(kind, area, node, label):
            if kind not in RADIATION:
                raise ValueError(f"unknown radiation type '{kind}' (use {', '.join(RADIATION)} or none)")
            nd = self.nodes[node]
            c0 = float(fluid.sound_speed(nd["T"], nd["Y1"], nd["Y2"]))
            r0 = nd["p"] / (float(fluid.R(nd["Y1"], nd["Y2"])) * nd["T"])
            row = np.zeros(L.NRAD)
            row[[L.R_N1, L.R_D1, L.R_D2]] = RADIATION[kind]
            row[L.R_TAU], row[L.R_Z] = math.sqrt(area / math.pi) / c0, r0 * c0 / area
            rad.append(row)
            sources.append({"label": label, "area": area, "rho": r0, "c": c0, "node": node, "kind": kind})
            return len(rad) - 1, len(sources) - 1

        # chambers resolved in 3D: cells and faces one after the other, and the windows pipes look through
        lat_i, lat_f, lat_c, cham_i, cham_f, lat_first = [], [], [], [], [], []
        win_i, win_f, win_l = [], [], []
        for h in self.chambers:
            c0, f0 = len(lat_c), len(lat_i)
            lat_first.append(c0)
            lat_c += [(0.0, iv, 0.0, 0.0) for iv in h["iv"]]
            lat_i += [(c0 + a, c0 + b) for a, b in h["faces"]]
            lat_f += [(al, 0.0, res, kq) for al, res, kq in h["props"]]
            total = np.zeros(len(h["iv"]))
            for (a, b), (al, _, _) in zip(h["faces"], h["props"]):
                total[a] += al
                total[b] += al
            cham_i.append((idx[h["node"]], c0, len(lat_c), f0, len(lat_i)))
            cham_f.append(math.sqrt(0.5 * float(np.max(total * np.asarray(h["iv"])))))
        pi_, pf = np.zeros((len(ports), L.NPI), np.int64), np.zeros((len(ports), L.NPF))
        port_index = {}
        for j, (p, e, cell, fc, sgn, k, x, node, valve, g) in enumerate(ports):
            area = p.channels * math.pi / 4 * float(p.diameter(x)) ** 2
            G[L.G_AF, fc] = area  # face area exactly at the physical end
            nd = self.nodes[node]
            q = s = -1
            if nd["kind"] == L.N_ATMOSPHERE and (e.radiation or "unflanged") != "none":
                q, s = radiation(e.radiation or "unflanged", area, node, p.id)
            window = -1
            if e.window is not None:
                h, covered = e.window
                window = len(win_i)
                first = lat_first[h]
                win_i.append((idx[node], len(win_l), len(covered)))
                win_f.append((0.0, 0.0, 1.0 / sum(1.0 / self.chambers[h]["iv"][q_] for q_ in covered), 0.0))
                win_l.extend(first + q_ for q_ in covered)
            pi_[j] = cell, fc, sgn, idx[node], valve, q, s, k, g, e.fuel, window
            pf[j, L.PF_SHARE] = 1.0
            pf[j, L.PF_A], pf[j, L.PF_KIN], pf[j, L.PF_STRAT], pf[j, L.PF_BEND] = area, e.loss, e.stratify, p.bend_loss
            pf[j, L.PF_NX:L.PF_NZ + 1] = e.dir
            port_index.setdefault((p.id, "a" if sgn > 0 else "b"), j)

        ni, nf = np.zeros((len(names), L.NNI), np.int64), np.zeros((len(names), L.NNF))
        for i, n in enumerate(names):
            d = self.nodes[n]
            mine = [j for j in range(len(ports)) if pi_[j, L.PI_NODE] == i]
            ni[i, L.NI_KIND], ni[i, L.NI_CYL], ni[i, L.NI_FUEL] = d["kind"], -1, d.get("fuel", -1)
            ni[i, L.NI_P0], ni[i, L.NI_NP] = (mine[0] if mine else 0), len(mine)
            V = d["V"]
            if d["kind"] == L.N_JUNCTION:
                if not mine and not V > 0:
                    raise ValueError(f"junction '{n}' has no pipes")
                # contents are stored explicitly, so a given volume must hold at least one step's flow
                V = max(V, 0.5 * sum(pf[j, L.PF_A] / G[L.G_IDX, pi_[j, L.PI_CELL]] for j in mine)) if V > 0 else 0.0
            elif d["kind"] in (L.N_WALL, L.N_ATMOSPHERE):
                V = 1.0
            elif V <= 0:
                raise ValueError(f"volume '{n}' needs a positive volume")
            R, cp = float(fluid.R(d["Y1"], d["Y2"])), float(fluid.cp(d["T"], d["Y1"], d["Y2"]))
            m = d["p"] * V / (R * d["T"])
            nf[i, L.NF_M], nf[i, L.NF_E] = m, m * float(fluid.e(d["T"], d["Y1"], d["Y2"]))
            nf[i, L.NF_M1], nf[i, L.NF_M2], nf[i, L.NF_V] = m * d["Y1"], m * d["Y2"], V
            nf[i, L.NF_T], nf[i, L.NF_P], nf[i, L.NF_PBAR] = d["T"], d["p"], d["p"]
            nf[i, L.NF_Y1], nf[i, L.NF_Y2], nf[i, L.NF_R], nf[i, L.NF_CP] = d["Y1"], d["Y2"], R, cp
            nf[i, L.NF_HA], nf[i, L.NF_TW] = d["hA"], d["Tw"]

        # 4. valves, tables, necks
        vi, vf = np.zeros((len(self.valves), L.NVI), np.int64), np.zeros((len(self.valves), L.NVF))
        linear = None
        for k, v in enumerate(self.valves):
            tab = v.get("table", -1)
            if v["kind"] == L.V_CONTROL and tab < 0:
                linear = self.table([0, 1]) if linear is None else linear
                tab = linear
            vi[k, [L.VI_KIND, L.VI_CYL, L.VI_TAB, L.VI_CTRL]] = v["kind"], v.get("cyl", -1), tab, v.get("control", -1)
            vi[k, [L.VI_ROT, L.VI_TAB2, L.VI_CTRL2, L.VI_REF]] = v.get("shaft", 0), v.get("table2", -1), v.get("control2", -1), -1
            vf[k, L.VF_AREA], vf[k, L.VF_PHASE], vf[k, L.VF_MIN] = v["area"], v.get("phase", 0.0), v.get("min", 0.0)
            vf[k, L.VF_OMEGA] = 2 * math.pi * v.get("frequency", 1.0)
            vf[k, L.VF_DAMP], vf[k, L.VF_GAIN] = v.get("damping", 0.1), v.get("gain", 0.0)
            vf[k, L.VF_XMAX], vf[k, L.VF_WIDTH] = v.get("xmax", 1.0), v.get("width", 0.0)
            vf[k, L.VF_REST] = vf[k, L.VF_X] = v.get("rest", 0.0)
            vf[k, L.VF_NOW] = v["area"] if v["kind"] in (L.V_CONST, L.V_TABLE) else 0.0
            vf[k, [L.VF_RATIO, L.VF_LMAX, L.VF_SCALE2, L.VF_P1, L.VF_CD2]] = 1.0, 1.0, 1.0, 1.0, 1.0
            for key, val in v.items():
                if key.startswith("VI_"):
                    vi[k, getattr(L, key)] = val
                elif key.startswith("VF_"):
                    vf[k, getattr(L, key)] = val
            if "watch" in v:  # relief valve: the node or pipe cell whose pressure it feels
                w = v["watch"]
                if isinstance(w, str):
                    vi[k, L.VI_REF] = idx[w]
                else:
                    q_ = self.get_pipe(w[0])
                    vi[k, L.VI_REF] = -2 - (q_.start + min(max(int(w[1] / q_.h), 0), q_.n - 1))
        tabs = np.array(self.tables) if self.tables else np.zeros((1, NTAB))

        ki, kf = np.zeros((len(self.necks), L.NKI), np.int64), np.zeros((len(self.necks), L.NKF))
        kinds = {"plain": L.NK_PLAIN, "jet": L.NK_JET, "compressor": L.NK_COMPRESSOR, "turbine": L.NK_TURBINE, "blower": L.NK_BLOWER, "speaker": L.NK_SPEAKER}
        for k, d in enumerate(self.necks):
            q = s = -1
            if d["radiation"]:
                out = d["a"] if self.nodes[d["a"]]["kind"] == L.N_ATMOSPHERE and self.nodes[d["b"]]["kind"] != L.N_ATMOSPHERE else d["b"]
                q, s = radiation(d["radiation"], d["area"], out, d["id"])
                ki[k, L.K_OPEN] = 1 if out == d["b"] else -1
            ki[k, :L.K_OPEN] = idx[d["a"]], idx[d["b"]], d["valve"], q, s, kinds[d["kind"]], d.get("control", -1), d.get("machine", -1)
            r = math.sqrt(d["area"] / math.pi)
            kf[k, L.KF_AREA] = d["area"]
            kf[k, L.KF_LEN] = max(d["length"] + d.get("end_correction", 0.6) * r, 1e-4)
            cd = d["cd"]
            kf[k, L.KF_CDF], kf[k, L.KF_CDR] = cd if isinstance(cd, (list, tuple)) else (cd, cd)
            kf[k, L.KF_RV], kf[k, L.KF_DUCT] = d.get("resistance", 0.0), d.get("duct", 0.0)
            if d["kind"] == "jet":
                kf[k, L.KF_P1:L.KF_P6 + 1] = (d["window"], d["channel"], d.get("offset", 0.0),
                                              d.get("convection", 0.4), d.get("full_pressure", 1.0),
                                              d.get("turbulence", 0.02))
            elif d["kind"] == "speaker":
                kf[k, L.KF_P1:L.KF_P5 + 1] = d["sound"], d["f0"], d["f1"], d["period"], d["level"]
            for col, side in ((L.KF_INA, "a"), (L.KF_INB, "b")):
                j = idx[d[side]]
                if ni[j, L.NI_KIND] == L.N_JUNCTION and ni[j, L.NI_NP] == 1 and nf[j, L.NF_V] == 0 and d["kind"] in ("plain", "turbine", "compressor"):
                    kf[k, col] = 1.0 / pf[ni[j, L.NI_P0], L.PF_A]
        lists = [[k for k in range(len(self.necks)) if i in (ki[k, L.K_A], ki[k, L.K_B])] for i in range(len(names))]
        flat = []
        for i, lst in enumerate(lists):
            ni[i, L.NI_K0], ni[i, L.NI_NK] = len(flat), len(lst)
            flat.extend(lst)

        # 5. perforated couplings: one short neck per overlapping cell pair
        hi, hf = [], []
        for d in self.perforations:
            pa, pb = self.get_pipe(d["a"]), self.get_pipe(d["b"])
            ntot = max(int(round(d["length"] / min(pa.h, pb.h))), 1)
            seg = d["length"] / ntot
            for j in range(ntot):
                s = (j + 0.5) * seg
                ia = min(max(int((d["start_a"] + s) / pa.h), 0), pa.n - 1)
                ib = min(max(int((d["start_b"] + s) / pb.h), 0), pb.n - 1)
                area = math.pi * float(pa.diameter(d["start_a"] + s)) * seg * d["porosity"]
                # hole mass length: wall thickness + end corrections with hole interaction (Fok)
                e = 0.85 * d["d"] * max(1 - 1.47 * math.sqrt(d["porosity"]) + 0.47 * d["porosity"] ** 1.5, 0.05)
                hi.append((pa.start + ia, pb.start + ib))
                hf.append((area, d["t"] + e, 0.0, d["cd"], d["res"], d["graze"]))

        # 6. cylinders and crank
        ci, cf = np.zeros((len(self.cylinders), L.NCI), np.int64), np.zeros((len(self.cylinders), L.NCF))
        crank = np.zeros((1 + len(self.shafts), L.NX))
        crank[:, L.X_INERTIA], crank[:, L.X_NREV], crank[:, L.X_STROKE], crank[1:, L.X_MODE] = 1.0, 2.0, 0.1, L.MODE_FREE
        for r, d in enumerate(self.shafts, 1):
            for key, val in d.items():
                crank[r, getattr(L, key)] = val
        ctrl = np.zeros(L.NU)
        ctrl[L.U_LAMBDA], ctrl[L.U_IGN], ctrl[L.U_FUEL] = 1.0, 1.0, 1.0
        for c, d in enumerate(self.cylinders):
            i = idx[d["node"]]
            ni[i, L.NI_CYL] = c
            ci[c, [L.CI_ROT, L.CI_ROT2, L.CI_PLUGS]] = 0, -1, 1
            cf[c, [L.CF_RATIO, L.CF_RATIO2, L.CF_OCT, L.CF_SOI, L.CF_DOI, L.CF_TSHARE, L.CF_CA50SET, L.CF_KT, L.CF_LAMBDA]] = 1.0, 1.0, self.octane, 420.0, 40.0, 0.35, -1e3, 1.0, 1.0
            for key, val in d["i"].items():
                ci[c, getattr(L, key)] = val
            for key, val in d["f"].items():
                cf[c, getattr(L, key)] = val
            ci[c, L.CI_NODE] = i
            ci[c, L.CI_CASE] = idx[d["case"]] if d.get("case") else -1
            bore = cf[c, L.CF_BORE]
            if bore > 0:  # first cross mode of the bore rings when it knocks; reciprocating mass by size
                cf[c, L.CF_KNOCKC] = cf[c, L.CF_KNOCKC] or 1.84 * 950.0 / (math.pi * bore)
                cf[c, L.CF_MREC] = cf[c, L.CF_MREC] or 0.55 * (bore / 0.086) ** 2.7
                for k, area in ((L.CF_RHEAD, cf[c, L.CF_AHEAD]), (L.CF_RPIST, cf[c, L.CF_APIST]), (L.CF_RLIN, math.pi * bore * cf[c, L.CF_VDISP] / max(cf[c, L.CF_AP], 1e-9))):
                    cf[c, k] /= max(area, 1e-9)  # given per area, used per wall
            a = (-cf[c, L.CF_PHASE]) % cf[c, L.CF_PERIOD]
            cf[c, L.CF_THPREV] = cf[c, L.CF_ANG] = a
        if self.crank:
            crank[0, L.X_ENGINE] = float(len(self.cylinders) > 0)
            for key, val in self.crank.items():
                if key.startswith("X_"):
                    crank[0, getattr(L, key)] = val
                elif key.startswith("U_"):
                    ctrl[getattr(L, key)] = val
            ctrl[L.U_SPARE] = 0.03 if ctrl[L.U_IDLE] > 0 else 0.0  # where the idle controller begins
        tau = np.full(L.NU, 0.004)  # controls glide to a new value, most of them within a few milliseconds
        for d in self.controls.values():
            ctrl[d["slot"]] = d["value"]
            tau[d["slot"]] = max(d.get("tau", 0.004), 0.001)
        if len(ci):
            from .cylinder import chamber_volume

            for c in range(len(ci)):
                i = ci[c, L.CI_NODE]
                V = chamber_volume(cf, c, ci[c, L.CI_KIND], cf[c, L.CF_THPREV])
                nf[i, [L.NF_M, L.NF_E, L.NF_M1, L.NF_M2]] *= V / nf[i, L.NF_V]
                nf[i, L.NF_V] = V
                if ci[c, L.CI_CASE] >= 0:  # crankcase volume is given at TDC
                    k = ci[c, L.CI_CASE]
                    Vk = nf[k, L.NF_V] - (V - cf[c, L.CF_VC])
                    nf[k, [L.NF_M, L.NF_E, L.NF_M1, L.NF_M2]] *= Vk / nf[k, L.NF_V]
                    nf[k, L.NF_V] = Vk

        r = fluid.reaction
        amb = np.zeros(11)
        amb[10] = self.flow_noise if self.pipe_noise is None else self.pipe_noise
        amb[9] = r.lhv if r else 0.0
        amb[8] = float(groups)
        amb[0], amb[1] = self.p, self.T
        amb[2] = self.p / (float(fluid.R()) * self.T)
        amb[3] = self.flow_noise
        amb[4] = r.afr if r else 14.6
        amb[5] = self.octane
        ox = fluid.components[0]
        amb[6] = dict(ox.X).get("O2", 0.0) * 0.0319988 / ox.M
        amb[7] = fluid.components[2].M
        dis = DissociationTable(r.products).table if (r and len(ci)) else np.zeros((2, 2, 2))

        modes = LOSS_MODES[self.loss_modes]
        heat_gain = modes[1].copy()
        if len(heat_gain):  # steady heat transfer uses Nu = 3.66; sound sees the limit 8 instead
            heat_gain[0] += 8.0 - 3.66
        modes = np.vstack([modes, heat_gain[None]])
        Z = np.zeros((max(2 * modes.shape[1], 1), N))
        for j in range(modes.shape[1]):
            Z[j] = S[L.MOM] / S[L.RHO]
            Z[modes.shape[1] + j] = S[L.TEM]

        def arr(x, w, dt):
            return np.array(x, dt).reshape(-1, w)

        ti, tf = np.zeros((len(self.machines), L.NTI), np.int64), np.zeros((len(self.machines), L.NTF))
        for t, d in enumerate(self.machines):
            ti[t] = kinds[d["kind"]], d["neck"], d["shaft"], d["control"], d["map"]
            for key, val in d["f"].items():
                tf[t, getattr(L, key)] = val
        li, lf = np.zeros((len(self.loads), L.NLI), np.int64), np.zeros((len(self.loads), L.NLF))
        for k, d in enumerate(self.loads):
            li[k] = d["i"]
            for key, val in d["f"].items():
                lf[k, getattr(L, key)] = val

        model = L.Model(
            S=S, Z=Z, W=W, G=G, TH=fluid.table.copy(), DIS=dis, modes=modes.copy(), pipe_i=pipe_i,
            ports_i=pi_, ports_f=pf, nodes_i=ni, nodes_f=nf, nk_list=np.array(flat, np.int64),
            valves_i=vi, valves_f=vf, tabs=tabs, rad=arr(rad, L.NRAD, float), necks_i=ki, necks_f=kf,
            cyl_i=ci, cyl_f=cf, crank=crank, ctrl=ctrl, ctrl_f=ctrl.copy(), ctrl_tau=tau, perf_i=arr(hi, 2, np.int64),
            perf_f=arr(hf, L.NHF, float), probes_i=np.zeros((0, 4), np.int64), probes_f=np.zeros((0, 1)),
            react=np.array(react, np.int64), diag=np.zeros(L.ND), amb=amb,
            hist=np.zeros((max(len(self.necks), 1), 4096)), turbo_i=ti, turbo_f=tf,
            maps=np.array(self.maps) if self.maps else np.zeros((1, 3, L.MAP_NS, L.MAP_NM)), loads_i=li, loads_f=lf,
            links_i=arr([d["i"] for d in self.clutches], L.NQI, np.int64), links_f=arr([d["f"] for d in self.clutches], L.NQF, float),
            inj_i=arr([d["i"] for d in self.injectors], L.NJI, np.int64), inj_f=arr([d["f"] for d in self.injectors], L.NJF, float),
            lat_i=arr(lat_i, 2, np.int64), lat_f=arr(lat_f, L.NAF, float), lat_c=arr(lat_c, L.NCL, float), win_i=arr(win_i, 3, np.int64),
            win_f=arr(win_f, 4, float), win_l=np.array(win_l, np.int64), cham_i=arr(cham_i, 5, np.int64), cham_f=np.array(cham_f, float),
            rnd=np.random.default_rng(1).integers(0, 2**32, N, np.int64))
        return model, sources, port_index


def mixture_state(fluid: WorkingFluid, gas: Mixture | str | None):
    """Mass fractions (Y1, Y2) that represent one of the fluid's own components."""
    if gas is None:
        return 0.0, 0.0
    name = gas if isinstance(gas, str) else gas.name
    if name not in fluid.names:
        raise ValueError(f"'{name}' is not part of this simulation's gas ({', '.join(fluid.names)})")
    i = fluid.names.index(name)
    return (1.0 if i == 1 else 0.0), (1.0 if i == 2 else 0.0)
