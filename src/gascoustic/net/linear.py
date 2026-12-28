"""Instant small-signal response of a network in the frequency domain.

Every pipe becomes a two-port with exact Zwikker-Kosten wall losses, every node an equation for its
pressure. Perforated walls are cut into short pieces with a small opening between the pipes at every
cut. The result is what the time-domain solver tends to for quiet sound, but computed in milliseconds:
handy for tuning resonances, checking mufflers and placing tone holes. A mean flow can be given; it
adds the resistance that flow past a perforated wall causes, but not the (smaller) convection effects.
"""
from __future__ import annotations

import math

import numpy as np

from . import layout as L
from .network import RADIATION


def _bessel_ratio(z):
    """2 J1(z) / (z J0(z)) for complex z on the ray used by wall losses (z^2 = -j s)."""
    z = np.asarray(z, complex)
    out = np.empty_like(z)
    small = np.abs(z) < 25
    if small.any():
        x = z[small] ** 2 / 4
        t0 = np.ones_like(x)
        t1 = np.ones_like(x)
        j0, j1 = t0.copy(), t1.copy()
        for k in range(1, 90):
            t0 = -t0 * x / (k * k)
            t1 = -t1 * x / (k * (k + 1))
            j0, j1 = j0 + t0, j1 + t1
        out[small] = j1 / j0
    if (~small).any():  # asymptotic series of J1/J0 far off the real axis
        w = z[~small]
        s = np.where(w.imag < 0, -1j, 1j)  # tan -> +-j
        out[~small] = 2 / w * (s + 1 / (2 * w) + s * -1 / (8 * w * w))
    return out


class LinearResponse:
    """Frequency response of a Network around its initial (or a given) temperature field."""

    def __init__(self, net, temperatures=None, openings=None, velocities=None):
        self.net, self.fluid = net, net.fluid
        self.T = temperatures or {}
        self.open = openings or {}  # valve index -> area override
        self.u = velocities or {}  # pipe id -> mean flow velocity, m/s

    def _gas(self, T, y1=0.0, y2=0.0, p=101325.0):
        f = self.fluid
        g, R = float(f.gamma(T, y1, y2)), float(f.R(y1, y2))
        rho, c = p / (R * T), math.sqrt(g * R * T)
        mu = float(f.viscosity(T, y1, y2))
        return rho, c, g, mu / rho, float(f.raw[0, L_PR])

    def pipe_gas(self, p):
        """Mean state of the gas in a pipe: density, speed of sound, gamma, kinematic viscosity, Prandtl number."""
        T0 = self.T.get(p.id, p.init.get("T", self.net.T))
        T0 = float(np.mean([v for _, v in T0])) if isinstance(T0, (list, tuple)) else float(T0)

        def num(k):
            v = p.init.get(k, 0.0)
            return float(np.mean([q for _, q in v])) if isinstance(v, (list, tuple)) else float(v)

        return self._gas(T0, num("Y1"), num("Y2"), self.net.p)

    def _pipe(self, p, w, slices=24, a=0.0, b=None):
        """ABCD matrix from place a to place b (default: the whole pipe) for all angular frequencies w."""
        conical = max(d for _, d in p.profile) - min(d for _, d in p.profile) > 1e-9
        x0, length = a, (p.length if b is None else b) - a
        n = max(slices, len(p.profile) * 8) if conical else 1
        if b is not None and conical:
            n = max(int(n * length / p.length), 2)
        h = length / n
        rho, c, g, nu, pr = self.pipe_gas(p)
        A, B, C, D = (np.ones_like(w, complex), np.zeros_like(w, complex), np.zeros_like(w, complex), np.ones_like(w, complex))
        for i in range(n):
            d = float(p.diameter(x0 + (i + 0.5) * h))
            a, S = d / 2, p.channels * math.pi / 4 * d * d
            Fv = _bessel_ratio(a * np.sqrt(-1j * w / nu)) if p.acoustic_loss else 0.0
            heat = p.wall_temperature is not None or p.wall_auto is not None
            Ft = _bessel_ratio(a * np.sqrt(-1j * w * pr / nu)) if p.acoustic_loss and heat else 0.0
            res = p.resistivity / rho
            z = 1j * w * rho / S * (1 / (1 - Fv) + res / (1j * w))
            y = 1j * w * S / (rho * c * c) * (1 + (g - 1) * Ft)
            G, Zc = np.sqrt(z * y), np.sqrt(z / y)
            ch, sh = np.cosh(G * h), np.sinh(G * h)
            a2, b2, c2, d2 = ch, Zc * sh, sh / Zc, ch
            A, B, C, D = A * a2 + B * c2, A * b2 + B * d2, C * a2 + D * c2, C * b2 + D * d2
        return A, B, C, D

    def _perforated(self, w, first):
        """(cuts per pipe: [(place, unknown)], openings between them, number of unknowns)."""
        cuts, holes = {}, []
        for d in self.net.perforations:
            pa, pb = self.net.get_pipe(d["a"]), self.net.get_pipe(d["b"])
            (ra, ca, *_), (rb, cb, *_) = self.pipe_gas(pa), self.pipe_gas(pb)
            n = int(min(max(math.ceil(d["length"] * 14 * float(np.max(w)) / (2 * math.pi * min(ca, cb))), 8), 160))  # 14 pieces per wavelength
            seg = d["length"] / n
            e = 0.85 * d["d"] * max(1 - 1.47 * math.sqrt(d["porosity"]) + 0.47 * d["porosity"] ** 1.5, 0.05)
            rho = 0.5 * (ra + rb)
            res = d["res"] + d["graze"] * rho * (abs(self.u.get(pa.id, 0.0)) + abs(self.u.get(pb.id, 0.0)))
            for j in range(n):
                s = (j + 0.5) * seg
                cuts.setdefault(pa.id, []).append((d["start_a"] + s, first))
                cuts.setdefault(pb.id, []).append((d["start_b"] + s, first + 1))
                area = math.pi * float(pa.diameter(d["start_a"] + s)) * seg * d["porosity"]
                holes.append((first, first + 1, (1j * w * rho * (d["t"] + e) + res) / area))
                first += 2
        return cuts, holes, first

    def _rad(self, area, kind, w, node):
        nd = self.net.nodes[node]
        rho, c, *_ = self._gas(nd["T"], nd["Y1"], nd["Y2"], nd["p"])
        n1, d1, d2 = RADIATION[kind]
        s = 1j * w * math.sqrt(area / math.pi) / c
        return rho * c / area * ((d1 - n1) * s + d2 * s * s) / (2 + (d1 + n1) * s + d2 * s * s)

    def _area(self, valve, full):
        if valve < 0:
            return full
        if valve in self.open:
            return min(self.open[valve], full)
        v = self.net.valves[valve]
        if v["kind"] == L.V_CONST:
            return min(v["area"], full)
        if v["kind"] == L.V_CONTROL:
            for d in self.net.controls.values():
                if d["slot"] == v.get("control"):
                    return min(v.get("min", 0.0) + v["area"] * d["value"], full)
        return full

    def solve(self, f, flow_at=None, pressure_in=None):
        """Response to a unit volume flow injected at a node, or a unit pressure source in a neck.

        Returns {"p": {node: complex}, "u": {source label: complex outflow}}.
        """
        net = self.net
        w = 2 * math.pi * np.asarray(f, float)
        n0 = [n for n, d in net.nodes.items() if d["kind"] != L.N_ATMOSPHERE]
        idx = {n: i for i, n in enumerate(n0)}
        extra = len(n0)
        ends = []
        for p in net.pipes:
            row = []
            for e, x in ((p.a, 0.0), (p.b, p.length)):
                kind = net.nodes[e.node]["kind"]
                area = p.channels * math.pi / 4 * float(p.diameter(x)) ** 2
                if kind == L.N_ATMOSPHERE or (e.valve >= 0 and self._area(e.valve, area) < 1e-3 * area):
                    row.append((extra, area, e))
                    extra += 1
                elif kind == L.N_WALL:
                    row.append((extra, area, None))  # shared "wall" nodes are separate ends
                    extra += 1
                else:
                    row.append((idx[e.node], area, None))
            ends.append(row)
        cuts, holes, extra = self._perforated(w, extra)
        Y = np.zeros((len(w), extra, extra), complex)
        rhs = np.zeros((len(w), extra), complex)
        out = {}
        for p, (ea, eb) in zip(net.pipes, ends):
            stops, memory = [(0.0, ea[0]), *sorted(cuts.get(p.id, [])), (p.length, eb[0])], {}
            for (xa, i), (xb, j) in zip(stops[:-1], stops[1:]):
                key = round(xb - xa, 9) if len(p.profile) == 2 and p.profile[0][1] == p.profile[1][1] else (xa, xb)
                if key not in memory:
                    memory[key] = self._pipe(p, w, a=xa, b=xb) if len(stops) > 2 else self._pipe(p, w)
                A, B, C, D = memory[key]
                Y[:, i, i] += D / B
                Y[:, i, j] -= 1 / B
                Y[:, j, i] -= 1 / B
                Y[:, j, j] += A / B
            for k, area, e in (ea, eb):
                if e is not None and net.nodes[e.node]["kind"] == L.N_ATMOSPHERE and e.valve < 0:
                    Zr = self._rad(area, e.radiation or "unflanged", w, e.node)
                    Y[:, k, k] += 1 / Zr
                    out[p.id] = (k, Zr)
        for n, i in idx.items():
            d = net.nodes[n]
            if d["kind"] in (L.N_VOLUME, L.N_JUNCTION) and d["V"] > 0:
                rho, c, *_ = self._gas(d["T"], d["Y1"], d["Y2"], d["p"])
                Y[:, i, i] += 1j * w * d["V"] / (rho * c * c)
        for i, j, Z in holes:
            Y[:, i, i] += 1 / Z
            Y[:, j, j] += 1 / Z
            Y[:, i, j] -= 1 / Z
            Y[:, j, i] -= 1 / Z
        necks = {}
        for k in net.necks:
            area = self._area(k["valve"], k["area"])
            if area < 1e-9:
                continue
            nd = net.nodes[k["a"]]
            rho, *_ = self._gas(nd["T"], nd["Y1"], nd["Y2"], nd["p"])
            r = math.sqrt(k["area"] / math.pi)
            Z = 1j * w * rho * (k["length"] + k.get("end_correction", 0.6) * r) / area + k.get("resistance", 0.0) * rho
            if k["radiation"]:
                Z = Z + self._rad(k["area"], k["radiation"], w, k["b"])
            src = 1.0 if pressure_in == k["id"] else 0.0
            ia = idx.get(k["a"])
            ib = idx.get(k["b"])
            for i, s in ((ia, -1.0), (ib, 1.0)):
                if i is not None:
                    Y[:, i, i] += 1 / Z
                    rhs[:, i] += s * src / Z
            if ia is not None and ib is not None:
                Y[:, ia, ib] -= 1 / Z
                Y[:, ib, ia] -= 1 / Z
            necks[k["id"]] = (ia, ib, Z, src)
        if flow_at is not None:
            if flow_at in idx:
                rhs[:, idx[flow_at]] += 1.0
            else:
                pid, side = flow_at.rsplit(".", 1)
                q = [p.id for p in net.pipes].index(pid)
                rhs[:, ends[q][0 if side == "a" else 1][0]] += 1.0
        dead = np.abs(Y[0].diagonal()) == 0
        for i in np.where(dead)[0]:
            Y[:, i, i] = 1.0
        x = np.linalg.solve(Y, rhs[..., None])[..., 0]
        res = {"p": {n: x[:, i] for n, i in idx.items()}, "u": {}, "ends": {}}
        for (p, (ea, eb)) in zip(net.pipes, ends):
            res["ends"][p.id] = (x[:, ea[0]], x[:, eb[0]])
        for id, (k, Zr) in out.items():
            res["u"][id] = x[:, k] / Zr
        for id, (ia, ib, Z, src) in necks.items():
            pa = x[:, ia] if ia is not None else 0.0
            pb = x[:, ib] if ib is not None else 0.0
            res["u"][id] = (pa - pb + src) / Z
        return res

    def transmission_loss(self, f, inlet, outlet):
        """How much of the sound power entering at the end of pipe `inlet` does not arrive at the start of
        pipe `outlet`, in dB, with echo-free pipes on both sides. Independent of source and tailpipe."""
        f = np.asarray(f, float)
        if self.net.perforations and len(f) > 48:  # low frequencies need far fewer pieces of the perforated wall
            o = np.argsort(f)
            out = np.empty(len(f))
            for part in np.array_split(o, math.ceil(len(f) / 48)):
                out[part] = self.transmission_loss(f[part], inlet, outlet)
            return out
        w = 2 * math.pi * f
        a, b = self.net.get_pipe(inlet), self.net.get_pipe(outlet)
        inner = {n for n, d in self.net.nodes.items() if d["kind"] not in (L.N_ATMOSPHERE, L.N_WALL)}
        state = []
        for at, e in ((f"{a.id}.a", a.a), (f"{b.id}.b", b.b)):  # two different sound fields determine the four-pole between
            r = self.solve(f, flow_at=e.node if e.node in inner and e.valve < 0 else at)
            (p1a, p1), (p2, p2b) = r["ends"][a.id], r["ends"][b.id]
            A, B, *_ = self._pipe(a, w)
            U1 = (p1a - A * p1) / B  # flow leaving pipe a at its end
            _, Bb, _, Db = self._pipe(b, w)
            state.append((p1, U1, p2, (Db * p2 - p2b) / Bb))  # flow entering pipe b at its start
        (p, U, q, V), (p_, U_, q_, V_) = state
        det = q * V_ - q_ * V
        m11, m12 = (p * V_ - p_ * V) / det, (p_ * q - p * q_) / det
        m21, m22 = (U * V_ - U_ * V) / det, (U_ * q - U * q_) / det
        z = []
        for pipe, x in ((a, a.length), (b, 0.0)):
            rho, c, *_ = self.pipe_gas(pipe)
            z.append(rho * c / (pipe.channels * math.pi / 4 * float(pipe.diameter(x)) ** 2))
        forward = 0.5 * (m11 + m12 / z[1] + z[0] * (m21 + m22 / z[1]))
        return 10 * np.log10(np.abs(forward) ** 2 * z[1] / z[0])

    def impedance(self, f, at):
        """Input impedance p/U at a node or pipe end ("pipe.a" / "pipe.b")."""
        r = self.solve(f, flow_at=at)
        if at in r["p"]:
            return r["p"][at]
        pid, side = at.rsplit(".", 1)
        return r["ends"][pid][0 if side == "a" else 1]


L_PR = 15  # column of the Prandtl number in WorkingFluid.raw


def peaks(f, y):
    """Local maxima of |y| with parabolic refinement: [(frequency, height), ...]."""
    m = np.log(np.maximum(np.abs(y), 1e-300))
    i = np.where((m[1:-1] > m[:-2]) & (m[1:-1] >= m[2:]))[0] + 1
    d = 0.5 * (m[i - 1] - m[i + 1]) / (m[i - 1] - 2 * m[i] + m[i + 1])
    return list(zip(f[i] + d * (f[1] - f[0]), np.exp(m[i])))
