"""One running experiment: simulation, controls that move over time, microphones and probes."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .audio.mic import Listener
from .config import Project
from .net import layout as L

UNITS = {"pressure": "Pa", "sound": "Pa", "temperature": "K", "density": "kg/m³", "velocity": "m/s", "mach": "",
         "mass_flow": "kg/s", "total_pressure": "Pa", "sound_speed": "m/s", "gas1": "", "gas2": "",
         "dynamic_pressure": "Pa", "reynolds": "", "turbulence": "m/s"}
# quantities of parts (valve lift, shaft speed...) come with their own dimension; these are its SI units
SI = {"length": "m", "area": "m²", "volume": "m³", "pressure": "Pa", "temperature": "K", "speed": "m/s", "angle": "deg", "rpm": "rpm", "torque": "Nm", "power": "W",
      "flow": "kg/s", "force": "N", "number": "", "time": "s"}


def unit_of(probe):
    return SI.get(probe["dim"], "") if probe.get("tap") else UNITS[probe["kind"]]


@dataclass
class Block:
    """Everything one call to Session.run() produced."""

    rate: float
    t: np.ndarray
    mics: np.ndarray  # [n_mics, n] pressure in Pa
    probes: dict  # id -> raw channels [n, 6]
    sources: np.ndarray
    crank: np.ndarray
    snaps: tuple | None = None
    mech: np.ndarray | None = None

    @staticmethod
    def join(blocks):
        a = blocks[0]
        return Block(a.rate, np.concatenate([b.t for b in blocks]), np.concatenate([b.mics for b in blocks], 1),
                     {k: np.concatenate([b.probes[k] for b in blocks]) for k in a.probes},
                     np.concatenate([b.sources for b in blocks], 1), np.concatenate([b.crank for b in blocks]), None, np.concatenate([b.mech for b in blocks], 1))


def quantity(kind, ch, fluid, area=0.0, diameter=0.0):
    """Turn raw probe channels (p, T, rho, u, Y1, Y2) into any supported quantity."""
    p, T, rho, u, y1, y2 = (ch[:, i] for i in range(6))
    if kind == "pressure":
        return p
    if kind == "sound":
        return p - p.mean()
    if kind == "temperature":
        return T
    if kind == "density":
        return rho
    if kind == "velocity":
        return u
    if kind == "mass_flow":
        return rho * u * area
    if kind == "gas1":
        return y1
    if kind == "gas2":
        return y2
    if kind == "dynamic_pressure":
        return 0.5 * rho * u * np.abs(u)
    if kind == "turbulence":
        return np.sqrt(np.maximum(ch[:, 6], 0.0) * (2 / 3))
    if kind == "reynolds":
        return rho * np.abs(u) * diameter / fluid.viscosity(T, y1, y2)
    g = fluid.gamma(T, y1, y2)
    c = np.sqrt(g * fluid.R(y1, y2) * T)
    if kind == "sound_speed":
        return c
    if kind == "mach":
        return u / c
    if kind == "total_pressure":
        return p * (1 + 0.5 * (g - 1) * (u / c) ** 2) ** (g / (g - 1))
    raise ValueError(f"unknown quantity '{kind}'")


class Session:
    def __init__(self, project: Project, sim_rate=None, live=False):
        if project.net is None:
            raise ValueError("this project is a 2D field; open it with FieldSession")
        self.project, self.net = project, project.net
        self.rate = float(sim_rate or project.settings["sim_rate"])
        if live and project.kind == "engine":  # one step per sample even at full load; instruments keep their exact lengths
            self.net.live, self.net.margin = True, 1.7
        self.sim = project.net.build(self.rate, project.settings["cfl"], project.settings["seed"])
        self.mics = project.microphones(self.sim.sources)
        opt = project.settings
        body, shells = None, {}
        if project.built:
            from .audio.body import Body, Shell

            body = Body(self.rate, opt["engine_noise"]) if project.kind == "engine" and opt["engine_noise"] > 0 else None
            shells = {q["id"]: Shell(q["id"], *q["shell"], self.rate, opt["shell_noise"] * q["amount"]) for q in self.net.hidden if opt["shell_noise"] > 0}
        self.listener = Listener(self.sim.sources, self.mics, self.rate, opt["flow_noise"], opt["seed"], body, shells)
        self.auto = [[t, c, v, over, None] for t, c, v, over in project.automation]
        self.program = project.built.program if project.built else None
        self.next_program = 0.0

    # --- controls that move by themselves ----------------------------------------------------------
    def _automate(self):
        t = self.sim.time
        for a in self.auto:
            t0, c, v, over, start = a
            if t + 1e-12 < t0 or start == "done":
                continue
            if start is None:
                a[4] = start = self.sim.get(c)
            f = 1.0 if over <= 0 else min((t - t0) / over, 1.0)
            self.sim.set(c, start + (v - start) * f)
            if f >= 1.0:
                a[4] = "done"

    def _block(self, r):
        return Block(self.rate, r.t, self.listener.process(r.sources, r.mech, r.probes), r.probes, r.sources, r.crank, r.snaps, r.mech)

    def _control(self):
        """Run the control blocks when they are due."""
        from .parts.signals import STEP

        t = self.sim.time
        if self.program and t >= self.next_program - 1e-9:
            self.program.step(self.sim, STEP if self.next_program == 0 else max(t - self.next_program + STEP, STEP))
            self.next_program = t + STEP

    def advance(self, frames, every=0):
        """Advance by a fixed number of samples; `listen` turns the result into sound, also in another thread."""
        self._automate()
        self._control()
        return self.sim.run(frames=frames, snap_every=every)

    def listen(self, record) -> Block:
        return self._block(record)

    def capture(self, frames, every) -> Block:
        """Advance by a fixed number of samples while storing the complete state every few samples."""
        return self.listen(self.advance(frames, every))

    def run(self, seconds) -> Block:
        """Advance; controls are updated every few milliseconds."""
        n = max(int(round(seconds * self.rate)), 1)
        step = max(int(0.0025 * self.rate), 1) if self.program else max(int(0.004 * self.rate), 1) if self.auto else n
        out = []
        while n > 0:
            self._automate()
            self._control()
            k = min(step, n)
            out.append(self._block(self.sim.run(frames=k)))
            n -= k
        return Block.join(out) if len(out) > 1 else out[0]

    def warm_up(self):
        """Run until the start-up transient has died away. Returns the simulated time spent."""
        w = self.project.settings["warmup"]
        if w < 0:
            if self.project.kind != "engine":
                return 0.0
            m = self.net.meta
            w = max(0.35, 12 * 60 * m["nrev"] / max(self.sim.rpm, 300.0))
        if w > 0:
            keep, self.auto = self.auto, []
            film = self.sim.model.inj_f
            tau = film[:, L.JF_TAU].copy()
            fast = np.where(film[:, L.JF_FILM] > 0, np.minimum(tau, 0.02), tau)  # fuel on the intake walls would need seconds to settle
            film[:, L.JF_TAU] = fast
            self.run(w)
            film[:, L.JF_MASS] *= tau / np.maximum(fast, 1e-9)
            film[:, L.JF_TAU] = tau
            self.auto = keep
            t = self.sim.time
            for a in self.auto:
                a[0] += t
        return w

    # --- probes --------------------------------------------------------------------------------------
    def probe_info(self, id):
        p = next(q for q in self.net.probes if q["id"] == id)
        if p["pipe"] is None or p.get("tap"):
            return p, 0.0, 0.0
        pipe = self.net.get_pipe(p["pipe"])
        d = float(pipe.diameter(p["x"]))
        return p, pipe.channels * math.pi / 4 * d * d, d

    def probe_signal(self, block: Block, id, kind=None):
        p, area, d = self.probe_info(id)
        k = kind or p["kind"]
        if p.get("tap"):
            return block.probes[id][:, 0] * p["scale"] + p["offset"], unit_of(p)
        return quantity(k, block.probes[id], self.net.fluid, area, d), UNITS[k]

    # --- engine figures ------------------------------------------------------------------------------
    def engine(self):
        """Performance figures of the last complete cycle, averaged over the cylinders."""
        m = self.sim.model
        if self.project.kind != "engine":
            return None
        cf, x = m.cyl_f, m.crank[0]

        def avg(k):
            return float(cf[:, k].mean())

        rot = m.cyl_i[:, L.CI_ROT]
        on = rot == 0  # cylinders on the main shaft; further crankshafts work for themselves
        turns = cf[on, L.CF_PERIOD] / 360.0  # turns per cycle
        per_turn = cf[on, L.CF_VDISP] * np.abs(cf[on, L.CF_RATIO]) / turns
        rpm = self.sim.rpm
        indicated = float((cf[on, L.CF_IMEP] * per_turn).sum()) / (2 * math.pi)
        torque = indicated - x[L.X_TFRIC] + x[L.X_TEXTAVG]  # what blowers, pumps and the like take is included
        power = torque * rpm * math.pi / 30
        swept = float(per_turn.sum())  # m3 per turn
        fuel = float((cf[on, L.CF_FUELCYC] * np.abs(cf[on, L.CF_RATIO]) / turns).sum()) * rpm / 60  # kg/s
        ca = cf[:, L.CF_CA50OUT]
        fired = ca < 900
        burns = m.cyl_i[:, L.CI_COMB] != L.B_NONE
        afr = float(m.amb[4])
        spark = float(m.ctrl[L.U_SPARK] + avg(L.CF_SPARK))
        return {
            "rpm": rpm, "torque": torque, "power": power, "imep": avg(L.CF_IMEP),
            "bmep": torque * 2 * math.pi / max(swept, 1e-12), "fmep": x[L.X_TFRIC] * 2 * math.pi / max(swept, 1e-12),
            "ve": avg(L.CF_VE), "pmax": avg(L.CF_PMAX), "tmax": avg(L.CF_TMAX), "residual": avg(L.CF_RES),
            "ca50": float(ca[fired].mean()) if fired.any() else float("nan"), "spark": spark,
            "misfires": int((~fired & burns).sum()), "knock": float(cf[:, L.CF_KNOCKOUT].max()), "t_exhaust": avg(L.CF_TEXH),
            "fuel_kg_h": fuel * 3600, "bsfc": fuel * 3.6e9 / power if power > 100 else float("nan"),
            "lambda": float(m.ctrl[L.U_LAMBDA]), "afr": afr * float(m.ctrl[L.U_LAMBDA]),
        }
