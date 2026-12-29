"""Set up and run a 2D gas field: geometry, gas, sources, probes, and the choice of processor."""
from __future__ import annotations

import math

import numpy as np

from ..units import ConfigError, Spec, parse
from .gases import SU1, FieldGas
from .geometry import Walls, line_distance, polygon_distance

BROKEN = "The 2D solution broke down. Try smaller cells or a gentler source."
CUT_CFL = 0.7  # walls that cut cells ring at the grid scale above about 0.75
AXIS_NAMES = {"wall": 0, "open": 1, "axis": 2}


class Shape:
    """A region described in metres; later shapes overwrite earlier ones."""

    def __init__(self, s: Spec):
        self.kind = s.choice("shape", ("rect", "circle", "ring", "polygon", "line", "outside"), "rect")
        ln = lambda k, d=None: s.get(k, "length", d)  # noqa: E731
        if self.kind == "rect":
            if s.has("x"):  # x: [from, to], y: [from, to]
                (self.x0, self.x1), (self.y0, self.y1) = s.list("x", "length", 2), s.list("y", "length", 2)
            else:
                cx, cy = s.list("center", "length", 2)
                w, h = ln("width"), ln("height")
                self.x0, self.x1, self.y0, self.y1 = cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2
        elif self.kind in ("circle", "ring"):
            self.cx, self.cy = s.list("center", "length", 2)
            self.r = s.length("radius")
            self.ri = ln("inner_radius", 0.0) if self.kind == "ring" else 0.0
        elif self.kind in ("polygon", "outside"):
            pts = s.raw("points")
            if not isinstance(pts, list) or len(pts) < 3:
                raise ConfigError(f"{s.where}.points needs at least three [x, y] points")
            self.pts = np.array([[parse(x, "length", s._at("points")), parse(y, "length", s._at("points"))] for x, y in pts])
        else:
            pts = s.raw("points")
            self.pts = np.array([[parse(x, "length", s._at("points")), parse(y, "length", s._at("points"))] for x, y in pts])
            self.t = s.length("thickness", 1e-3)

    def distance(self, X, Y):
        """How far a point is from the region, in metres; negative inside."""
        if self.kind == "rect":
            dx, dy = np.maximum(self.x0 - X, X - self.x1), np.maximum(self.y0 - Y, Y - self.y1)
            return np.where((dx > 0) & (dy > 0), np.hypot(dx, dy), np.maximum(dx, dy))
        if self.kind in ("circle", "ring"):
            d = np.hypot(X - self.cx, Y - self.cy)
            return np.maximum(d - self.r, self.ri - d) if self.ri > 0 else d - self.r
        if self.kind in ("polygon", "outside"):
            d = polygon_distance(X, Y, self.pts)
            return -d if self.kind == "outside" else d
        return line_distance(X, Y, self.pts) - self.t / 2

    def inside(self, X, Y):
        return self.distance(X, Y) <= 1e-12


class Signal:
    """Time history of a source, 0..1 (or -1..1), with a strength and pitch that may change on the way."""

    def __init__(self, s: Spec):
        self.kind = s.choice("signal", ("steady", "sine", "pulse", "train", "noise"), "steady")
        self.f = s.get("frequency", "frequency", 1000.0)
        self.width = s.get("duration", "time", 2e-4)
        self.ramp = s.get("ramp", "time", 1e-3 if self.kind == "steady" else 0.0)
        self.gain = 1.0
        self.rng = np.random.default_rng(3)
        self.reset()

    def reset(self):
        self.state = (0.0, 0.0, self.gain)  # phase in periods, filtered noise, smoothed gain

    def __call__(self, t, dt):
        ph, lp, g = self.state
        if self.kind == "steady":
            v = 1.0
        elif self.kind == "sine":
            v = math.sin(2 * math.pi * (ph + 0.5 * self.f * dt))
        elif self.kind == "pulse":
            v = 0.5 * (1 - math.cos(2 * math.pi * t / self.width)) if t < self.width else 0.0
        elif self.kind == "train":  # exhaust-like: a steep puff every period
            u = (ph + 0.5 * self.f * dt) % 1.0
            v = math.exp(-u * 9.0) * min(u * 40.0, 1.0)
        else:
            lp += min(1.0, dt * 2 * math.pi * self.f) * (self.rng.standard_normal() * 3 - lp)
            v = lp
        if self.ramp > 0 and t < self.ramp:
            v *= 0.5 * (1 - math.cos(math.pi * t / self.ramp))
        g += min(1.0, dt / 1e-4) * (self.gain - g)  # a slider must not launch a shock of its own
        self.state = ((ph + self.f * dt) % 1.0, lp, g)
        return v * g


class FieldSim:
    """Compressible gas on a uniform grid with rigid walls of any shape.

    The state U holds deviations from the surroundings: density, momentum in x and y, pressure, and the
    density of the gas that came out of the sources ("dye", or a second real gas).
    """

    MAX_CELLS = 4_000_000

    def __init__(self, data: dict, backend="auto"):
        s = Spec(data.get("field"), "field")
        amb = Spec(data.get("ambient"), "ambient")
        self.p0 = amb.positive("pressure", "pressure", 101325.0)
        self.T0 = amb.positive("temperature", "temperature", 293.15)
        amb.done()
        visc = s.get("viscosity", "number", 1.0, 0)  # factor on the real value
        self.gas = FieldGas(data.get("gas", "air"), s.raw("source_gas", None), self.p0, self.T0, visc)
        self.gamma, self.R, self.rho0, self.c0 = self.gas.gamma0, self.gas.Ra, self.gas.rho0, self.gas.c0
        (self.x0, self.x1), (self.y0, self.y1) = s.list("x", "length", 2), s.list("y", "length", 2)
        self.dx = s.length("cell")
        self.nx, self.ny = max(8, round((self.x1 - self.x0) / self.dx)), max(8, round((self.y1 - self.y0) / self.dx))
        if self.nx * self.ny > self.MAX_CELLS:
            raise ConfigError(f"field: {self.nx} x {self.ny} cells is too many; use a coarser cell or a smaller area")
        self.axisymmetric = s.flag("axisymmetric", False)
        if self.axisymmetric and self.y0 < 0:
            raise ConfigError("field.y must start at 0 (the axis) when axisymmetric is true")
        b = s.sub("borders")
        order = ("left", "right", "bottom", "top")
        dflt = {"bottom": "axis" if self.axisymmetric and self.y0 == 0 else "open"}
        self.bc = [AXIS_NAMES[b.choice(k, tuple(AXIS_NAMES), dflt.get(k, "open"))] for k in order]
        b.done()
        self.mu = self.gas.mu0
        self.slip = not s.flag("no_slip", True)
        self.les = 0.0  # strength of the turbulence model
        if s.choice("turbulence", ("none", "les"), "none") == "les":
            self.les = s.get("turbulence_constant", "number", 0.07, 0, 0.5)
            if visc == 0:
                raise ConfigError("field.turbulence needs a viscosity; remove 'viscosity: 0'")
        elif s.has("turbulence_constant"):
            raise ConfigError("field.turbulence_constant only means something together with 'turbulence: les'")
        self.cfl = s.get("cfl", "number", 0.8, 0.05, 0.95)
        self.margin = int(s.get("sponge", "number", 24, 0))
        self.x = self.x0 + (np.arange(self.nx) + 0.5) * self.dx
        self.y = self.y0 + (np.arange(self.ny) + 0.5) * self.dx  # y points up; row 0 is the bottom
        self.rf = self.y0 + np.arange(self.ny + 1) * self.dx
        X, Y = np.meshgrid(self.x, self.y)
        self.smooth = s.flag("smooth_walls", True)
        self.wind = s.list("wind", "speed", 2, [0.0, 0.0])  # steady flow of the surroundings
        self._walls = Walls(self.x0, self.y0, self.dx, self.nx, self.ny)
        for i, body in enumerate(s.raw("walls", []) or []):
            w = Spec(body, f"field.walls[{i}]")
            gasy = w.flag("gas", False)  # carve an opening instead of adding a wall
            (self._walls.carve if gasy else self._walls.add)(Shape(w).distance)
            w.done()
        self.strokes = []  # walls drawn or erased by hand: (points, width, solid)
        for i, body in enumerate(data.get("strokes") or []):
            w = Spec(body, f"strokes[{i}]")
            pts = [[parse(c, "length", w._at("points")) for c in p] for p in w.raw("points", [])]
            if not pts:
                raise ConfigError(f"strokes[{i}] has no points")
            self.strokes.append((pts, w.length("width", self.dx), not w.flag("gas", False)))
            w.done()
        self.probes = []
        specs = [Spec(body, f"probes[{i}]") for i, body in enumerate(data.get("probes") or [])]
        spots = [w.list("at", "length", 2) for w in specs]
        self.cells = self._drawn([self.cell_of(*p) for p in spots])
        self.mask = self.cells.solid.astype(np.int32)  # 0 gas, 1 wall, 2.. cells of a source
        self.sources = []
        for i, body in enumerate(s.raw("sources", []) or []):
            w = Spec(body, f"field.sources[{i}]")
            shape, sig = Shape(w), Signal(w)
            vel = w.list("velocity", "speed", 2, [0.0, 0.0])
            dp, T = w.get("overpressure", "pressure", 0.0), w.get("temperature", "temperature", self.T0)
            dye = w.get("dye", "number", 1.0, 0, 1)
            cells = shape.inside(X, Y) & (self.mask != 1)
            if not cells.any():
                raise ConfigError(f"field.sources[{i}] covers no gas cell; it must be at least one cell ({self.dx * 1e3:g} mm) wide")
            self.mask[cells] = len(self.sources) + 2
            rho = self.p0 / (self.gas.R(dye) * T)
            self.sources.append({"signal": sig, "vel": vel, "dp": dp, "T": T, "dye": dye, "cells": cells, "c": float(self.gas.sound_speed(rho, self.p0, dye)),
                                 "rho_c": rho * float(self.gas.sound_speed(rho, self.p0, dye)),
                                 "acoustic": w.flag("plane_wave", False), "label": str(w.raw("label", f"Source {i + 1}" if i else "Source"))})
            w.done()
        for i, (w, (x, y)) in enumerate(zip(specs, spots)):
            id = str(w.raw("id", f"probe{i + 1}"))
            self.add_probe(x, y, id, str(w.raw("label", id)), w.raw("quantity", "sound"))
            w.done()
        self.damping_rate = self._sponge()
        U = np.zeros((5, self.ny, self.nx))
        U[1], U[2] = (self.rho0 * w * (self.mask != 1) for w in self.wind)
        for i, body in enumerate(s.raw("initial", []) or []):
            w = Spec(body, f"field.initial[{i}]")
            if w.has("pulse"):
                g = w.sub("pulse")
                cx, cy = g.list("center", "length", 2)
                a, sg = g.get("overpressure", "pressure", 1000.0), g.length("width")
                g.done()
                self._add_pulse(U, X, Y, cx, cy, a, sg)
            else:
                m = Shape(w).inside(X, Y) & (self.mask != 1)
                p, T = w.positive("pressure", "pressure", self.p0), w.positive("temperature", "temperature", self.T0)
                vx, vy = w.list("velocity", "speed", 2, [0.0, 0.0])
                y = w.get("dye", "number", 0.0, 0, 1)
                rho = p / (self.gas.R(y) * T)
                U[0][m], U[1][m], U[2][m], U[3][m], U[4][m] = rho - self.rho0, rho * vx, rho * vy, p - self.p0, rho * y
            w.done()
        self.view = s.choice("show", tuple(VIEWS), "pressure")
        self.duration = s.get("duration", "time", 0.0)
        self.force_box = None  # write the force on the walls in this box to forces.csv
        if s.has("force"):
            w = s.sub("force")
            self.force_box = w.list("x", "length", 2), w.list("y", "length", 2)
            w.done()
            if self.axisymmetric:
                raise ConfigError("field.force only works without 'axisymmetric: true'")
        s.done()
        self.t, self.steps = 0.0, 0
        self._U0 = U
        self.backend = self._make_backend(backend)
        self.backend.upload(U)
        self.speed0 = max(self._max_speed(U), self.c0)
        self.backend.speed = self.speed0

    def _make_backend(self, which):
        self.backend_note = ""
        if which in ("auto", "gpu"):
            try:
                from .gpu import GpuBackend

                return GpuBackend(self, allow_software=which == "gpu")
            except Exception as e:
                why = "the package wgpu is not installed (pip install wgpu)" if isinstance(e, ImportError) else e
                self.backend_note = f"GPU not used: {why}"
                if which == "gpu":
                    raise ConfigError(self.backend_note) from None
        from .cpu import CpuBackend

        return CpuBackend(self)

    # --- helpers ---------------------------------------------------------------------------------
    def _sponge(self):
        """Damping rate (1/s) near open borders; None if there are none."""
        n = self.margin
        if n == 0 or 1 not in self.bc:
            return None
        r = np.zeros((self.ny, self.nx))
        ramp = ((np.arange(n)[::-1] + 1) / n) ** 2 * 1.2 * self.c0 / (n * self.dx) * 3
        for side, bc in enumerate(self.bc):
            if bc != 1:
                continue
            for q in range(min(n, (self.nx if side < 2 else self.ny) // 3)):
                sl = [(slice(None), q), (slice(None), -1 - q), (q, slice(None)), (-1 - q, slice(None))][side]
                r[sl] = np.maximum(r[sl], ramp[q])
        r[self.mask >= 2] = 0.0
        return r

    def _add_pulse(self, U, X, Y, cx, cy, a, sg):
        g = a * np.exp(-((X - cx) ** 2 + (Y - cy) ** 2) / sg**2) * (self.mask != 1)
        rho, p = self.rho0 + U[0], self.p0 + U[3]
        U[0] += rho * (np.maximum(1 + g / p, 0.05) ** (1 / self.gamma) - 1)
        U[3] += np.maximum(g, -0.95 * p)

    def _max_speed(self, U):
        rho = self.rho0 + U[0]
        p = np.maximum(self.p0 + U[3], 1.0)
        hi = p.copy()  # pressure jumps between neighbours launch shocks faster than sound
        for ax in (0, 1):
            for k in (1, -1):
                hi = np.maximum(hi, np.roll(p, k, ax))
        c = self.gas.sound_speed(rho, p, np.clip(U[4] / rho, 0, 1))
        return float((c * np.sqrt(1 + 0.86 * (hi / p - 1)) + np.hypot(U[1], U[2]) / rho).max())

    def cell_of(self, x, y):
        return (min(max(int((x - self.x0) / self.dx), 0), self.nx - 1), min(max(int((y - self.y0) / self.dx), 0), self.ny - 1))

    def add_probe(self, x, y, id=None, label=None, quantity="sound"):
        if quantity not in PROBE_QUANTITIES:
            raise ConfigError(f"probe quantity '{quantity}' is not available in a 2D field (use {', '.join(PROBE_QUANTITIES)})")
        i, j = self.cell_of(x, y)
        if self.mask[j, i] == 1:
            raise ConfigError(f"the probe at ({x * 1e3:.1f}, {y * 1e3:.1f}) mm is inside a wall")
        k = 1
        while id is None or any(p["id"] == id for p in self.probes):
            id, k = f"probe{k}", k + 1
        self.probes.append({"id": id, "x": x, "y": y, "cell": (i, j), "label": label or f"{x * 1e3:.0f}, {y * 1e3:.0f} mm", "quantity": quantity})
        return id

    def _drawn(self, probe_cells):
        """The described walls plus everything drawn by hand; a probe never ends up inside a wall."""
        w = self._walls.copy()
        before = w.phi.copy()
        for pts, width, solid in self.strokes:
            w.stroke(pts, max(width, 1.5 * self.dx), solid)
        for i, j in probe_cells:
            c = np.s_[max(j - 1, 0):j + 3, max(i - 1, 0):i + 3]
            if before[c].max() > 0:  # it was in the gas before anything was drawn
                w.phi[c] = np.maximum(w.phi[c], np.minimum(before[c], 0.75 - np.hypot(w.X[c] - self.x[i], w.Y[c] - self.y[j]) / self.dx))
        if not self.smooth:  # stair steps: every cell is all gas or all wall
            f = w.phi
            full = 0.25 * (f[:-1, :-1] + f[1:, :-1] + f[:-1, 1:] + f[1:, 1:]) <= 0
            e = np.pad(full, 1, mode="edge")
            w.mid = np.where(full, -0.5, 0.5)
            w.phi = np.where(e[:-1, :-1] | e[1:, :-1] | e[:-1, 1:] | e[1:, 1:], 0.0, 1.0)
            w.phi[(e[:-1, :-1] & e[1:, :-1] & e[:-1, 1:] & e[1:, 1:])] = -1.0
        return w.cells(self.y0, self.axisymmetric)

    def edit_walls(self, points, width, solid):
        """Draw or erase walls along a line while the simulation runs. Sources stay; probes stay in gas."""
        self._live = [*getattr(self, "_live", []), (points, width, solid)]
        keep, self.strokes = self.strokes, [*self.strokes, *self._live]
        try:
            self._change_walls(self._drawn([p["cell"] for p in self.probes]))
        finally:
            self.strokes = keep

    def set_strokes(self, strokes):
        """Start again from the walls of the description and redraw a list of strokes."""
        self.strokes, self._live = list(strokes), []
        self._change_walls(self._drawn([p["cell"] for p in self.probes]))

    def _change_walls(self, cells):
        m = np.where(self.mask >= 2, self.mask, cells.solid.astype(np.int32))
        opened = (self.mask == 1) & (m == 0)
        self.cells, self.mask = cells, m
        U = np.array(self.backend.download(), float)
        U[:, opened | (m == 1)] = 0.0
        if self.backend.name == "GPU" and len(cells.table):  # slanted walls need the processor
            from .cpu import CpuBackend

            speed, self.backend_note = self.backend.speed, "On the processor since a slanted wall was drawn"
            self.backend = CpuBackend(self)
            self.backend.speed = speed
        else:
            self.backend.set_mask()
        self.backend.upload(U)
        self.backend.speed = max(self.backend.speed, self._max_speed(U))

    def add_pulse(self, x, y, overpressure, width):
        X, Y = np.meshgrid(self.x, self.y)
        U = np.array(self.backend.download(), float)
        self._add_pulse(U, X, Y, x, y, overpressure, width)
        self.backend.upload(U)
        self.backend.speed = max(self.backend.speed, self._max_speed(U))

    def reset(self):
        self.t, self.steps = 0.0, 0
        for s in self.sources:
            s["signal"].reset()
        self.backend.upload(self._U0 * (self.mask != 1))
        self.backend.speed = self.speed0

    def _source_states(self, t, dt):
        out = np.zeros((len(self.sources), 5))
        for k, s in enumerate(self.sources):
            a = s["signal"](t, dt)
            dp, vx, vy = a * s["dp"], a * s["vel"][0], a * s["vel"][1]
            if s["acoustic"]:  # a wave travelling along `velocity`: pressure follows rho c v
                dp += s["rho_c"] * math.copysign(math.hypot(vx, vy), a)
            p = self.p0 + dp
            y = s["dye"] if self.gas.two else s["dye"] * (1.0 if s["signal"].kind == "steady" else min(abs(a), 1.0))
            rho = self.rho0 * (p / self.p0) ** (1 / self.gamma) if s["T"] == self.T0 and not self.gas.two else p / (self.gas.R(y) * s["T"])
            out[k] = rho - self.rho0, vx, vy, dp, y
        return out

    # --- time marching -----------------------------------------------------------------------------
    def dt_limit(self):
        s = self.backend.speed
        for q in self.sources:  # sources may be faster than anything in the field yet
            c = q["c"] * math.sqrt(1 + abs(q["dp"]) * q["signal"].gain / self.p0)
            s = max(s, c + math.hypot(*q["vel"]) * max(q["signal"].gain, 1.0))
        dt = (min(self.cfl, CUT_CFL) if len(self.cells.table) else self.cfl) * self.dx / s
        nu = self.mu / self.rho0
        return min(dt, 0.2 * self.dx**2 / max(nu * 2, 1e-30))

    def advance(self, seconds=None, steps=None, batch=32):
        """March on by a time span or a number of steps.

        Returns (times, probe samples [steps, probes, 5]). The step size adapts between batches; a
        batch in which waves turned out too fast for its step is undone and repeated.
        """
        end = None if seconds is None else self.t + seconds
        T, S, left = [], [], steps
        D = None
        last = None
        while (left is None or left > 0) and (end is None or self.t < end - 1e-12):
            dt = self.dt_limit()
            n = batch if left is None else min(batch, left)
            if end is not None:
                n = min(n, max(1, math.ceil((end - self.t) / dt - 1e-9)))
                dt = min(dt, (end - self.t) / n) if (end - self.t) / dt <= n + 1e-9 else dt
            self.backend.save()
            old, was = self.backend.speed, [q["signal"].state for q in self.sources]
            for _ in range(12):
                src = [self._source_states(self.t + (k + 0.5) * dt, dt) for k in range(n)]
                if self.damping_rate is not None and dt != last:
                    D, last = np.exp(-self.damping_rate * dt), dt
                out = self.backend.advance(dt, src, [p["cell"] for p in self.probes], D)
                v = self.backend.speed
                if math.isfinite(v) and v * dt / self.dx <= (0.9 if len(self.cells.table) else 1.0):
                    break
                self.backend.restore()  # too fast for this step size: repeat with a smaller one
                dt = min(0.5 * dt, 0.7 * self.dx / v if math.isfinite(v) and v < 1e6 else dt)
                self.backend.speed = old
                for q, st in zip(self.sources, was):
                    q["signal"].state = st
            else:
                raise RuntimeError(BROKEN)
            T.append(self.t + dt * np.arange(1, n + 1))
            S.append(out)
            self.t += n * dt
            self.steps += n
            if left is not None:
                left -= n
        return np.concatenate(T), np.concatenate(S)

    # --- results --------------------------------------------------------------------------------------
    def primitives(self, U=None):
        """Density, velocity in x and y, pressure against ambient, share of the source gas."""
        U = np.asarray(self.backend.download() if U is None else U, float)
        rho = self.rho0 + U[0]
        if not (np.isfinite(U[3]).all() and np.isfinite(rho).all()):
            raise RuntimeError(BROKEN)
        return rho, U[1] / rho, U[2] / rho, U[3], U[4] / rho

    def probe_series(self, samples, probe_index, quantity):
        U = samples[:, probe_index]
        rho = self.rho0 + U[:, 0]
        u, v, dp = U[:, 1] / rho, U[:, 2] / rho, U[:, 3]
        if quantity == "temperature":
            return self.gas.temperature(rho, self.p0 + dp, U[:, 4] / rho)
        return {"sound": dp, "pressure": self.p0 + dp, "density": rho, "velocity": np.hypot(u, v), "velocity_x": u, "velocity_y": v}[quantity]

    def force(self, x=(-math.inf, math.inf), y=(-math.inf, math.inf)):
        """Force of the gas on all walls inside a box, in newtons per metre of depth: (pressure x, pressure y,
        friction x, friction y). Not meaningful for rings around an axis."""
        c, (rho, u, v, dp, share) = self.cells, self.primitives()
        inside = (self.mask != 1) & ((self.x >= x[0]) & (self.x <= x[1])) & ((self.y >= y[0]) & (self.y <= y[1]))[:, None]
        nx, ny = c.ax[:, 1:] - c.ax[:, :-1], c.ay[1:] - c.ay[:-1]  # wall area seen by each cell, towards the gas
        T = self.gas.temperature(rho, self.p0 + dp, share)
        t = T / self.T0
        mu = self.mu * t**1.5 * (1 + self.gas.table[SU1]) / (t + self.gas.table[SU1])
        px, py = -(dp * nx * inside).sum() * self.dx, -(dp * ny * inside).sum() * self.dx
        if self.slip:
            return px, py, 0.0, 0.0
        return px, py, (mu * u * c.wu * c.vol * inside).sum(), (mu * v * c.wv * c.vol * inside).sum()

    def image(self, view=None):
        """2D array to display, with walls as NaN, and whether zero is the natural centre."""
        view = view or self.view
        rho, u, v, dp, y = self.primitives()
        if view == "pressure":
            a = dp
        elif view == "velocity":
            a = np.hypot(u, v)
        elif view == "mach":
            a = np.hypot(u, v) / self.gas.sound_speed(rho, self.p0 + dp, y)
        elif view == "vorticity":
            a = np.gradient(v, self.dx, axis=1) - np.gradient(u, self.dx, axis=0)
        elif view == "schlieren":
            a = np.hypot(np.gradient(rho, self.dx, axis=1), np.gradient(rho, self.dx, axis=0))
        elif view == "temperature":
            a = self.gas.temperature(rho, self.p0 + dp, y)
        else:
            a = y
        a = np.array(a)
        a[self.mask == 1] = np.nan
        return a, VIEWS[view]


# view name -> (diverging?, unit, title)
VIEWS = {"pressure": (True, "Pa", "Pressure against ambient"), "velocity": (False, "m/s", "Speed of the gas"), "mach": (False, "", "Mach number"),
         "vorticity": (True, "1/s", "Rotation (vorticity)"), "schlieren": (False, "kg/m⁴", "Density gradient (schlieren)"),
         "temperature": (False, "K", "Temperature"), "dye": (False, "", "Gas from the source")}
PROBE_QUANTITIES = ("sound", "pressure", "velocity", "temperature", "density", "velocity_x", "velocity_y")
