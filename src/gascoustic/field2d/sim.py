"""Set up and run a 2D gas field: geometry, gas, sources, probes, and the choice of processor."""
from __future__ import annotations

import math

import numpy as np

from ..gas.thermo import make_mixture
from ..units import ConfigError, Spec, parse

BROKEN = "The 2D solution broke down. Try smaller cells or a gentler source."
AXIS_NAMES = {"wall": 0, "open": 1, "axis": 2}


def near_line(X, Y, pts, width):
    """Which points lie within half a width of a line through `pts`?"""
    m = np.zeros(X.shape, bool)
    for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]) if len(pts) > 1 else [(pts[0], pts[0])]:
        L2 = max((x1 - x0) ** 2 + (y1 - y0) ** 2, 1e-30)
        f = np.clip(((X - x0) * (x1 - x0) + (Y - y0) * (y1 - y0)) / L2, 0, 1)
        m |= np.hypot(X - x0 - f * (x1 - x0), Y - y0 - f * (y1 - y0)) <= width / 2
    return m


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

    def inside(self, X, Y):
        if self.kind == "rect":
            return (X >= self.x0) & (X <= self.x1) & (Y >= self.y0) & (Y <= self.y1)
        if self.kind in ("circle", "ring"):
            d = np.hypot(X - self.cx, Y - self.cy)
            return (d <= self.r) & (d >= self.ri)
        if self.kind in ("polygon", "outside"):
            P, m = self.pts, np.zeros(X.shape, bool)
            for (x0, y0), (x1, y1) in zip(P, np.roll(P, -1, 0)):
                c = (y0 > Y) != (y1 > Y)
                with np.errstate(divide="ignore", invalid="ignore"):
                    m ^= c & (X < (x1 - x0) * (Y - y0) / (y1 - y0) + x0)
            return ~m if self.kind == "outside" else m
        return near_line(X, Y, self.pts, self.t)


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
    """Compressible gas on a uniform grid with rigid walls of any shape."""

    MAX_CELLS = 4_000_000

    def __init__(self, data: dict, backend="auto"):
        s = Spec(data.get("field"), "field")
        amb = Spec(data.get("ambient"), "ambient")
        self.p0 = amb.positive("pressure", "pressure", 101325.0)
        self.T0 = amb.positive("temperature", "temperature", 293.15)
        amb.done()
        gas = make_mixture(data.get("gas", "air"))
        self.gamma, self.R = float(gas.gamma(self.T0)), gas.R
        self.rho0 = self.p0 / (self.R * self.T0)
        self.c0 = math.sqrt(self.gamma * self.R * self.T0)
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
        visc = s.get("viscosity", "number", 1.0, 0)  # factor on the real value
        self.mu = visc * float(gas.viscosity(self.T0))
        self.kappa = self.mu * self.gamma / (self.gamma - 1) / float(gas.prandtl(self.T0))  # times d(p/rho)
        self.slip = not s.flag("no_slip", True)
        self.cfl = s.get("cfl", "number", 0.8, 0.05, 0.95)
        self.margin = int(s.get("sponge", "number", 24, 0))
        self.x = self.x0 + (np.arange(self.nx) + 0.5) * self.dx
        self.y = self.y0 + (np.arange(self.ny) + 0.5) * self.dx  # y points up; row 0 is the bottom
        self.rf = self.y0 + np.arange(self.ny + 1) * self.dx
        X, Y = np.meshgrid(self.x, self.y)
        self.mask = np.zeros((self.ny, self.nx), np.int32)
        for i, body in enumerate(s.raw("walls", []) or []):
            w = Spec(body, f"field.walls[{i}]")
            gasy = w.flag("gas", False)  # carve an opening instead of adding a wall
            self.mask[Shape(w).inside(X, Y)] = 0 if gasy else 1
            w.done()
        self._walls = self.mask.copy()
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
        self.mask[:] = self._drawn(X, Y, [self.cell_of(*p) for p in spots])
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
            self.sources.append({"signal": sig, "vel": vel, "dp": dp, "T": T, "dye": dye, "cells": cells,
                                 "acoustic": w.flag("plane_wave", False), "label": str(w.raw("label", f"Source {i + 1}" if i else "Source"))})
            w.done()
        for i, (w, (x, y)) in enumerate(zip(specs, spots)):
            id = str(w.raw("id", f"probe{i + 1}"))
            self.add_probe(x, y, id, str(w.raw("label", id)), w.raw("quantity", "sound"))
            w.done()
        self.damping_rate = self._sponge()
        U = np.zeros((5, self.ny, self.nx))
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
                rho = p / (self.R * T)
                U[0][m], U[1][m], U[2][m] = rho - self.rho0, rho * vx, rho * vy
                U[3][m], U[4][m] = (p - self.p0) / (self.gamma - 1) + 0.5 * rho * (vx**2 + vy**2), rho * w.get("dye", "number", 0.0, 0, 1)
            w.done()
        self.view = s.choice("show", tuple(VIEWS), "pressure")
        self.duration = s.get("duration", "time", 0.0)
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
        U[3] += g / (self.gamma - 1)
        U[0] += self.rho0 * ((1 + g / self.p0) ** (1 / self.gamma) - 1)

    def _max_speed(self, U):
        rho = self.rho0 + U[0]
        ke = 0.5 * (U[1] ** 2 + U[2] ** 2) / rho
        p = np.maximum(self.p0 + (self.gamma - 1) * (U[3] - ke), 1.0)
        hi = p.copy()  # pressure jumps between neighbours launch shocks faster than sound
        for ax in (0, 1):
            for k in (1, -1):
                hi = np.maximum(hi, np.roll(p, k, ax))
        return float((np.sqrt(self.gamma * p / rho * (1 + 0.86 * (hi / p - 1))) + np.sqrt(2 * ke / rho)).max())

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

    def _drawn(self, X, Y, probe_cells):
        """The described walls plus everything drawn by hand; a probe never ends up inside a wall."""
        m = self._walls.copy()
        for pts, width, solid in self.strokes:
            free = [(j, i) for i, j in probe_cells if m[j, i] == 0]
            m[near_line(X, Y, pts, max(width, 1.5 * self.dx))] = int(solid)
            for c in free:
                m[c] = 0
        return m

    def edit_walls(self, points, width, solid):
        """Draw or erase walls along a line while the simulation runs. Sources stay; probes stay in gas."""
        X, Y = np.meshgrid(self.x, self.y)
        self._change_mask(np.where(near_line(X, Y, points, max(width, 1.5 * self.dx)), int(solid), self.mask))

    def set_strokes(self, strokes):
        """Start again from the walls of the description and redraw a list of strokes."""
        X, Y = np.meshgrid(self.x, self.y)
        self.strokes = list(strokes)
        self._change_mask(self._drawn(X, Y, [p["cell"] for p in self.probes]))

    def _change_mask(self, m):
        m = np.where(self.mask >= 2, self.mask, np.minimum(m, 1))
        for p in self.probes:
            m[p["cell"][1], p["cell"][0]] = 0
        changed = m != self.mask
        if not changed.any():
            return
        U = np.array(self.backend.download(), float)
        U[:, changed] = 0.0
        self.mask[:] = m
        self.backend.set_mask(self.mask)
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
                dp += self.rho0 * self.c0 * math.copysign(math.hypot(vx, vy), a)
            p = self.p0 + dp
            rho = p / (self.R * s["T"]) if s["T"] != self.T0 else self.rho0 * (p / self.p0) ** (1 / self.gamma)
            out[k] = rho - self.rho0, vx, vy, dp, s["dye"] * (1.0 if s["signal"].kind == "steady" else min(abs(a), 1.0))
        return out

    # --- time marching -----------------------------------------------------------------------------
    def dt_limit(self):
        s = self.backend.speed
        for q in self.sources:  # sources may be faster than anything in the field yet
            c = math.sqrt(self.gamma * self.R * q["T"] * max(1.0, 1 + abs(q["dp"]) * q["signal"].gain / self.p0))
            s = max(s, c + math.hypot(*q["vel"]) * max(q["signal"].gain, 1.0))
        dt = self.cfl * self.dx / s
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
                if math.isfinite(v) and v * dt / self.dx <= 1.0:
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
        U = np.asarray(self.backend.download() if U is None else U, float)
        rho = self.rho0 + U[0]
        u, v = U[1] / rho, U[2] / rho
        dp = (self.gamma - 1) * (U[3] - 0.5 * rho * (u * u + v * v))
        if not np.isfinite(dp).all():
            raise RuntimeError(BROKEN)
        return rho, u, v, dp, U[4] / rho

    def probe_series(self, samples, probe_index, quantity):
        U = samples[:, probe_index]
        rho = self.rho0 + U[:, 0]
        u, v = U[:, 1] / rho, U[:, 2] / rho
        dp = (self.gamma - 1) * (U[:, 3] - 0.5 * rho * (u * u + v * v))
        return {"sound": dp, "pressure": self.p0 + dp, "density": rho, "velocity": np.hypot(u, v),
                "temperature": (self.p0 + dp) / (rho * self.R), "velocity_x": u, "velocity_y": v}[quantity]

    def image(self, view=None):
        """2D array to display, with walls as NaN, and whether zero is the natural centre."""
        view = view or self.view
        rho, u, v, dp, y = self.primitives()
        if view == "pressure":
            a = dp
        elif view == "velocity":
            a = np.hypot(u, v)
        elif view == "vorticity":
            a = np.gradient(v, self.dx, axis=1) - np.gradient(u, self.dx, axis=0)
        elif view == "schlieren":
            a = np.hypot(np.gradient(rho, self.dx, axis=1), np.gradient(rho, self.dx, axis=0))
        elif view == "temperature":
            a = (self.p0 + dp) / (rho * self.R)
        else:
            a = y
        a = np.array(a)
        a[self.mask == 1] = np.nan
        return a, VIEWS[view]


# view name -> (diverging?, unit, title)
VIEWS = {"pressure": (True, "Pa", "Pressure against ambient"), "velocity": (False, "m/s", "Speed of the gas"),
         "vorticity": (True, "1/s", "Rotation (vorticity)"), "schlieren": (False, "kg/m⁴", "Density gradient (schlieren)"),
         "temperature": (False, "K", "Temperature"), "dye": (False, "", "Gas from the source")}
PROBE_QUANTITIES = ("sound", "pressure", "velocity", "temperature", "density", "velocity_x", "velocity_y")
