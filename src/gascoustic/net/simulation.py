"""Run a compiled network and collect probe and sound-source signals."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import layout as L
from .kernel import run as _run
from .kernel import seed_random


@dataclass
class Record:
    """Signals from one call to run(); every array has one row per output sample."""

    rate: float
    t0: float
    probes: dict  # id -> array [n, 7]: p, T, rho, u, Y1, Y2, turbulence energy
    sources: np.ndarray  # [n_sources, n, 4]: volume flow out, exit velocity, density, temperature
    crank: np.ndarray  # [n, 3]: angle deg, rpm, gas torque of the main shaft
    snaps: tuple | None = None  # (cells [k, 5, cell], nodes [k, 4, node], valves [k, valve], shafts [k, shaft])
    mech: np.ndarray | None = None  # [5, n]: forces that shake the structure (gas, knock, valves, slap) and tones

    @property
    def n(self):
        return self.sources.shape[1] if self.sources.size else len(self.crank)

    @property
    def t(self):
        return self.t0 + np.arange(1, len(self.crank) + 1) / self.rate

    def p(self, probe):
        return self.probes[probe][:, 0]


class SimulationError(RuntimeError):
    pass


class Simulation:
    def __init__(self, network, sim_rate=48000.0, cfl=0.92, seed=1):
        self.net = network
        self.rate, self.cfl = sim_rate, cfl
        self.model, self.sources, self.port_index = network.compile(sim_rate, cfl)
        self.node_names = list(network.nodes)
        self.controls = {k: d["slot"] for k, d in network.controls.items()}
        if network.cylinders:
            for name in L.ENGINE_CONTROLS:
                self.controls.setdefault(name, getattr(L, "U_" + name.upper()))
        self.built = {"ctrl": self.model.ctrl.copy(), "mode": float(self.model.crank[0, L.X_MODE])}  # as described, before anybody moved a slider
        self._walls = [p for p in network.pipes if p.wall_auto is not None]
        self._wall_state = {p.id: None for p in self._walls}
        self._blown = [(i, *d["blow"]) for i, d in enumerate(network.nodes.values()) if d.get("blow")]
        self._mixture = [i for i, d in enumerate(network.nodes.values()) if d.get("mixture")]
        self.total_steps = 0
        self._wall_due = 0.0
        comps = network.fluid.components  # gases that are identical to the first need no transport
        self.scalars = 2 if comps[2] != comps[0] else 1 if comps[1] != comps[0] else 0
        seed_random(seed)
        self.set_probes()

    # --- probes ----------------------------------------------------------------------------------
    def set_probes(self):
        """(Re)place the probes listed in the network; can be called between runs."""
        probes = [*self.net.probes, *self.net.hidden]
        rows = [self.net.locate(p) for p in probes]
        self.probe_ids = [p["id"] for p in probes]
        pi = np.array([a for a, _ in rows], np.int64).reshape(-1, 4)
        pf = np.array([[w] for _, w in rows], float).reshape(-1, 1)
        self.model = self.model._replace(probes_i=pi, probes_f=pf)

    # --- controls --------------------------------------------------------------------------------
    def set(self, name, value, now=False):
        """Change a live control (rpm, throttle, a tone hole...)."""
        if name not in self.controls:
            raise ValueError(f"unknown control '{name}'. Controls: {', '.join(sorted(self.controls))}")
        k = self.controls[name]
        self.model.ctrl[k] = value
        if now:
            self.model.ctrl_f[k] = value

    def get(self, name):
        return float(self.model.ctrl[self.controls[name]])

    @property
    def time(self):
        return float(self.model.diag[L.D_TIME])

    @property
    def rpm(self):
        return float(self.model.crank[0, L.X_OMEGA] * 30 / np.pi)

    # --- time marching ---------------------------------------------------------------------------
    def run(self, seconds=None, frames=None, snap_every=0) -> Record:
        """Advance the simulation. snap_every > 0 also stores the whole state every so many samples."""
        n = max(int(round(seconds * self.rate)) if frames is None else int(frames), 1)
        t0 = self.time
        block = 48 if self._blown else 960  # keep reservoirs and wall temperatures up to date
        if snap_every:
            block = max(block // snap_every, 1) * snap_every
        m, parts = self.model, []
        for a in range(0, n, block):
            b = min(a + block, n)
            for i, slot, full, p_rest in self._blown:
                nf = self.model.nodes_f
                nf[i, L.NF_P] = p_rest + max(self.model.ctrl_f[slot], 0.0) * full
            for i in self._mixture:  # carburetted intake: the drawn-in air carries fuel vapour
                m = self.model
                on = m.ctrl[L.U_FUEL] > 0.5
                m.nodes_f[i, L.NF_Y2] = 1.0 / (1.0 + m.amb[4] * max(m.ctrl[L.U_LAMBDA], 0.3)) if on else 0.0
                m.nodes_f[i, L.NF_R] = self.net.fluid.R(0.0, m.nodes_f[i, L.NF_Y2])
            # every block gets arrays of its own: a view into larger ones would be a new type for Numba,
            # and it would compile the whole solver a second time
            q, ns = b - a, (b - a + snap_every - 1) // snap_every if snap_every else 0
            out = (np.zeros((len(self.probe_ids), q, L.PROBE_CH)), np.zeros((len(self.sources), q, L.SRC_CH)), np.zeros((q, 3)), np.zeros((L.NM, q)))
            snaps = (np.zeros((ns, 5, m.S.shape[1]), np.float32), np.zeros((ns, 4, m.nodes_f.shape[0]), np.float32),
                     np.zeros((ns, m.valves_f.shape[0]), np.float32), np.zeros((ns, m.crank.shape[0]), np.float32))
            parts.append(out + snaps)
            k = _run(m, q, 1.0 / self.rate, self.cfl, self.net.mixing and self.scalars > 0, self.scalars, self.net.turbulence, *out, snap_every, *snaps)
            if k < 0:
                raise SimulationError(self._diagnose())
            self.total_steps += k
            self._wall_due += (b - a) / self.rate
            if self._walls and self._wall_due >= 0.0199:  # metal is slow: no need to look every millisecond
                self._update_walls(self._wall_due)
                self._wall_due = 0.0
        if len(parts) == 1:
            joined = parts[0]
        else:
            joined = [np.concatenate(x, axis) for x, axis in zip(zip(*parts), (1, 1, 0, 1, 0, 0, 0, 0))]
        return Record(self.rate, t0, dict(zip(self.probe_ids, joined[0])), joined[1], joined[2], tuple(joined[4:]) if snap_every else None, joined[3])

    def _diagnose(self):
        S = self.model.S
        for p in self.net.pipes:
            if not np.isfinite(S[:, p.start:p.start + p.n]).all():
                return (f"the solution broke down in pipe '{p.id}' at t = {self.time:.4f} s. "
                        "Check its dimensions and the conditions applied to it.")
        for i, n in enumerate(self.node_names):
            if not np.isfinite(self.model.nodes_f[i]).all():
                return f"the solution broke down in node '{n}' at t = {self.time:.4f} s."
        return "the solution broke down"

    def _update_walls(self, dt):
        """Pipe walls heat up until convection from the gas balances losses to the surroundings.
        Heating is accelerated (default x60) so that metal reaches its running temperature quickly."""
        S, G = self.model.S, self.model.G
        for p in self._walls:
            sl = slice(p.start, p.start + p.n)
            o = p.wall_auto
            hin = G[L.G_HC, sl] * G[L.G_DH, sl] / 4  # W/m2K on the inside
            T = S[L.TEM, sl]
            st = self._wall_state[p.id]
            if st is None:
                st = self._wall_state[p.id] = [hin.copy(), hin * T]
            f = min(dt / 0.15, 1.0)
            st[0] += f * (hin - st[0])
            st[1] += f * (hin * T - st[1])
            Tw = G[L.G_TW, sl]
            keep = 0
            if "cooled" in o:  # the first stretch sits in the water-cooled cylinder head
                keep = int(np.count_nonzero((np.arange(p.n) + 0.5) * p.h < o["cooled"][0]))
                Tw[:keep] = o["cooled"][1]
            Ta = self.net.T
            hrad = o.get("emissivity", 0.7) * 5.67e-8 * (Tw**2 + Ta**2) * (Tw + Ta)
            hout = (o.get("h_out", 25.0) + hrad) * (1 + 2 * o.get("thickness", 1.5e-3) / G[L.G_DH, sl])
            heat_cap = 7800 * 500 * o.get("thickness", 1.5e-3)
            speed = o.get("speedup", 60.0)
            k = dt * speed / heat_cap
            new = (Tw + k * (st[1] + hout * Ta)) / (1 + k * (st[0] + hout))
            G[L.G_TW, sl][keep:] = new[keep:]

    # --- inspection ------------------------------------------------------------------------------
    def pipe_state(self, id):
        """Profiles along a pipe right now."""
        p = self.net.get_pipe(id)
        S = self.model.S[:, p.start:p.start + p.n]
        rho = S[L.RHO]
        u, y1, y2, T = S[L.MOM] / rho, S[L.SP1] / rho, S[L.SP2] / rho, S[L.TEM]
        f = self.net.fluid
        return {"x": p.h * (np.arange(p.n) + 0.5), "rho": rho.copy(), "u": u, "T": T.copy(),
                "p": rho * f.R(y1, y2) * T, "Y1": y1, "Y2": y2}

    def node_state(self, id):
        r = self.model.nodes_f[self.node_names.index(id)]
        return {"p": r[L.NF_P], "T": r[L.NF_T], "V": r[L.NF_V], "m": r[L.NF_M], "Y1": r[L.NF_Y1], "Y2": r[L.NF_Y2]}

    def totals(self):
        """Mass and total energy inside all pipes and finite volumes (for conservation checks)."""
        G, S, nf = self.model.G, self.model.S, self.model.nodes_f
        live = G[L.G_IV] > 0
        vol = 1 / G[L.G_IV][live]
        kinds = self.model.nodes_i[:, L.NI_KIND]
        fin = (kinds == L.N_VOLUME) | (kinds == L.N_JUNCTION)
        return (float((S[L.RHO][live] * vol).sum() + nf[fin, L.NF_M].sum()),
                float((S[L.ENE][live] * vol).sum() + nf[fin, L.NF_E].sum()))
