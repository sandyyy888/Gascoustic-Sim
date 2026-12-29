"""Checks of the solvers against exact solutions, theory and published measurements.

`gascoustic validate` runs them all in about a minute; the test suite runs the same checks.
"""
from __future__ import annotations

import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from .gas.thermo import FUELS, WorkingFluid, complete_combustion, equilibrium_properties, make_mixture
from .net.linear import LinearResponse, _bessel_ratio, peaks
from .net.network import Network


@dataclass
class Row:
    """One comparison. The tolerance is relative unless `span` gives the scale of the error."""

    what: str
    got: float
    want: float
    tol: float
    unit: str = ""
    span: float | None = None

    @property
    def error(self):
        return (self.got - self.want) / (abs(self.want) if self.span is None else self.span)

    @property
    def ok(self):
        return math.isfinite(self.got) and abs(self.error) <= self.tol


CHECKS = {}


def check(name, title, source, own_thread=True):
    def add(fn):
        CHECKS[name] = (title, source, fn, own_thread)
        return fn

    return add


# --- gases and combustion ---------------------------------------------------------------------------
@check("air", "Properties of air", "speed of sound: Cramer 1993; viscosity and conductivity: CRC Handbook")
def _air():
    a = make_mixture("air")
    rows = [Row("speed of sound at 20 °C", float(a.sound_speed(293.15)), 343.2, 1e-3, "m/s")]
    for T, mu, k in ((300, 18.6, 26.2), (600, 30.8, 45.7)):
        m = float(a.viscosity(T))
        rows += [Row(f"viscosity at {T} K", m * 1e6, mu, 0.02, "µPa s"),
                 Row(f"heat conductivity at {T} K", m * float(a.cp(T)) / float(a.prandtl(T)) * 1e3, k, 0.10, "mW/m K")]
    return rows


@check("combustion", "Heating value and flame temperature", "standard enthalpies of formation; Turns, An Introduction to Combustion, app. B")
def _combustion():
    air, rows = make_mixture("air"), []
    for fuel, lhv, afr, flame in (("methane", 50.0, 17.2, 2226), ("propane", 46.35, 15.6, 2267), ("hydrogen", 120.0, 34.3, None)):
        fm = make_mixture(FUELS[fuel][0])
        r = complete_combustion(fm, air)
        rows += [Row(f"{fuel}: lower heating value", r.lhv / 1e6, lhv, 5e-3, "MJ/kg"), Row(f"{fuel}: air for complete burning", r.afr, afr, 0.01, "kg/kg")]
        if flame:
            h0 = (float(fm.h(298.15)) + r.afr * float(air.h(298.15))) / (1 + r.afr)
            lo, hi = 1500.0, 3000.0
            while hi - lo > 0.01:
                T = 0.5 * (lo + hi)
                R, e = equilibrium_properties(r.products.atoms(), T, 101325.0)
                lo, hi = (T, hi) if float(e + R * T) < h0 else (lo, T)
            rows.append(Row(f"{fuel}: flame temperature with dissociation", T, flame, 5e-3, "K"))
    return rows


# --- shocks and conservation -------------------------------------------------------------------------
def riemann(rl, pl, rr, pr, g):
    """Exact pressure and velocity between the waves of a shock tube at rest."""
    cl, cr = math.sqrt(g * pl / rl), math.sqrt(g * pr / rr)

    def f(p, r, pk, c):
        return (p - pk) * math.sqrt(2 / ((g + 1) * r) / (p + (g - 1) / (g + 1) * pk)) if p > pk else 2 * c / (g - 1) * ((p / pk) ** ((g - 1) / 2 / g) - 1)

    lo, hi = min(pl, pr), max(pl, pr)
    for _ in range(200):
        p = 0.5 * (lo + hi)
        lo, hi = (lo, p) if f(p, rl, pl, cl) + f(p, rr, pr, cr) > 0 else (p, hi)
    return p, f(p, rr, pr, cr)


def _tube(pl, Tl, pr, Tr, t):
    net = Network(fluid=WorkingFluid(["argon"]))  # a noble gas keeps gamma = 5/3 at any temperature
    net.mixing = False
    net.pipe("t", "wall", "wall", length=1.0, diameter=0.05, dx=0.0025, acoustic_loss=0.0, friction=0.0,
             init={"p": [(0, pl), (0.49999, pl), (0.50001, pr), (1, pr)], "T": [(0, Tl), (0.49999, Tl), (0.50001, Tr), (1, Tr)]})
    sim = net.build(200000)
    a = sim.totals()
    sim.run(t)
    b = sim.totals()
    R, g = net.fluid.components[0].R, 5 / 3
    ps, us = riemann(pl / R / Tl, pl, pr / R / Tr, pr, g)
    s, xc = sim.pipe_state("t"), 0.5 + us * t
    xs = 0.5 + math.sqrt(g * R * Tr) * math.sqrt((g + 1) / 2 / g * ps / pr + (g - 1) / 2 / g) * t
    m = (s["x"] > xc + 0.15 * (xs - xc)) & (s["x"] < xs - 0.15 * (xs - xc))
    front = s["x"][np.where(s["p"] > 0.5 * (ps + pr))[0].max()]
    return s, m, ps, us, front, xs, max(abs(b[0] / a[0] - 1), abs(b[1] / a[1] - 1))


@check("shock", "Shock tube, 1D solver", "exact solution of the Riemann problem (argon)")
def _shock():
    rows = []
    for name, *case in (("10:1", 1e5, 300, 1e4, 300, 8e-4), ("1000:1 at 3000 K", 1e7, 3000, 1e4, 300, 2e-4)):
        s, m, ps, us, x, xs, drift = _tube(*case)
        rows += [Row(f"{name}: pressure behind the shock", s["p"][m].mean() / 1e3, ps / 1e3, 2e-3, "kPa"),
                 Row(f"{name}: speed behind the shock", s["u"][m].mean(), us, 2e-3, "m/s"),
                 Row(f"{name}: position of the shock", x, xs, 5e-3, "m"),
                 Row(f"{name}: mass and energy lost", drift, 0.0, 1e-12, "", 1.0)]
    return rows


@check("extreme", "Extreme states stay physical", "conservation laws; exact Riemann solution")
def _extreme():
    s, m, ps, us, x, xs, drift = _tube(1e8, 5000, 1e3, 300, 1.2e-4)
    rows = [Row("1000 bar, 5000 K against 0.01 bar: shock position", x, xs, 0.05, "m"),
            Row("the same: mass and energy lost", drift, 0.0, 1e-12, "", 1.0)]
    net = Network(fluid=WorkingFluid(["argon"]))  # gas torn apart at Mach 3 leaves a near vacuum
    net.mixing = False
    net.pipe("t", "wall", "wall", length=1.0, diameter=0.05, dx=0.0025, acoustic_loss=0.0, friction=0.0,
             init={"p": 1e5, "T": 300, "u": [(0, 0), (0.1, -950), (0.4999, -950), (0.5001, 950), (0.9, 950), (1, 0)]})
    sim = net.build(200000)
    a = sim.totals()
    sim.run(3e-4)
    b, s = sim.totals(), sim.pipe_state("t")
    rows += [Row("tearing gas apart at Mach 3: lowest pressure is positive", float(s["p"].min() > 0 and s["T"].min() > 0), 1.0, 0.0),
             Row("the same: mass lost", abs(b[0] / a[0] - 1), 0.0, 1e-9, "", 1.0)]
    return rows


@check("blowdown", "Emptying a vessel through a choked hole", "isentropic blowdown with constant discharge coefficient")
def _blowdown():
    g, V, A, cd, p0, T0 = 5 / 3, 2e-3, 5e-5, 0.8, 2e6, 300.0
    net = Network(fluid=WorkingFluid(["argon"]))
    net.node("v", "volume", V=V, p=p0, T=T0)
    net.neck("hole", "v", "ambient", A, cd=cd, end_correction=0.0)
    sim, t = net.build(48000), 0.08
    sim.run(t)
    c0 = math.sqrt(g * net.fluid.components[0].R * T0)
    k = 1 + (g - 1) / 2 * (2 / (g + 1)) ** ((g + 1) / 2 / (g - 1)) * cd * A * c0 * t / V
    s = sim.node_state("v")
    return [Row("pressure left after 80 ms", s["p"] / 1e5, p0 * k ** (-2 * g / (g - 1)) / 1e5, 5e-3, "bar"),
            Row("temperature left after 80 ms", s["T"], T0 * k**-2, 5e-3, "K")]


# --- sound in pipes -----------------------------------------------------------------------------------
def _pulse(L, x0, w, A=20.0):
    x = np.linspace(0, L, 1601)
    a = make_mixture("air")
    T, p = 293.15, 101325.0
    c, g = float(a.sound_speed(T)), float(a.gamma(T))
    d = A * np.exp(-(((x - x0) / w) ** 2))
    return {"p": list(zip(x, p + d)), "u": list(zip(x, d * c / (g * p))), "T": list(zip(x, T * (1 + d / p * (g - 1) / g)))}


@check("reflection", "Reflection at walls, open ends, steps and junctions", "linear acoustics")
def _reflection():
    rows = []
    kw = dict(acoustic_loss=0.0, friction=0.0, dx=0.01)
    for name, d1, d2, n2 in (("rigid wall", 0.04, 0, 0), ("same pipe on both sides", 0.04, 0.04, 1), ("step to 4 times the area", 0.04, 0.08, 1),
                             ("step to a quarter of the area", 0.08, 0.04, 1), ("one pipe into two", 0.04, 0.04, 2)):
        net = Network()
        net.mixing = False
        net.node("j", "junction" if n2 else "wall")
        net.pipe("a", "wall", "j", length=2.0, diameter=d1, init=_pulse(2, 0.7, 0.09), **kw)
        for i in range(n2):
            net.pipe(f"b{i}", "j", "ambient", length=2.0, diameter=d2, **kw)
        sim = net.build(48000)
        sim.run(0.0062)
        r = sim.pipe_state("a")["p"] - 101325
        A1, A2 = d1**2, n2 * d2**2
        rows.append(Row(f"{name}: reflected wave", r[np.argmax(np.abs(r))] / 20, (A1 - A2) / (A1 + A2), 5e-3, "", 1.0))
        if n2:
            q = sim.pipe_state("b0")["p"] - 101325
            rows.append(Row(f"{name}: transmitted wave", q.max() / 20, 2 * A1 / (A1 + A2), 5e-3))
    return rows


@check("losses", "Friction and heat conduction at pipe walls", "Zwikker and Kosten, exact solution for a round pipe")
def _losses():
    D, X, T = 0.012, 2.0, 293.15
    net = Network(T=T, loss_modes=8)
    net.mixing = False
    net.pipe("a", "wall", "wall", length=6.2, diameter=D, wall_temperature=T, dx=0.004, init=_pulse(6.2, 0.6, 0.02))
    net.probe("p1", pipe="a", x=1.2)
    net.probe("p2", pipe="a", x=1.2 + X)
    sim = net.build(96000)
    r = sim.run(0.0145)
    a, b = r.p("p1") - 101325, r.p("p2") - 101325
    n = 1 << 16
    f = np.fft.rfftfreq(n, 1 / sim.rate)
    H = np.abs(np.fft.rfft(b, n) / np.fft.rfft(a, n))
    air, fl = net.fluid.components[0], net.fluid.raw[0]
    nu = fl[13] * (T / 300) ** fl[14] * air.R * T / 101325
    rows = []
    for F in (500, 1500, 4000):
        w = 2 * math.pi * F
        Fv, Ft = (_bessel_ratio(np.array([D / 2 * np.sqrt(-1j * w * q / nu)]))[0] for q in (1.0, fl[15]))
        k = w / float(air.sound_speed(T)) * np.sqrt((1 + (float(air.gamma(T)) - 1) * Ft) / (1 - Fv))
        rows.append(Row(f"loss at {F} Hz over 2 m of 12 mm pipe", -20 * math.log10(np.interp(F, f, H)), 8.6859 * abs(k.imag) * X, 0.06, "dB"))
    return rows


@check("resonance", "Pitch and decay of a pipe, closed at one end", "exact complex eigenfrequency with wall losses and radiation (Silva 2009)")
def _resonance():
    L, a, T = 0.6, 0.0095, 293.15
    net = Network(T=T, loss_modes=8)
    net.mixing = False
    x = np.linspace(0, L, 400)
    g = 10 * np.cos(0.5 * math.pi * x / (L + 0.6 * a))
    net.pipe("a", "wall", "ambient", length=L, diameter=2 * a, wall_temperature=T,
             init={"p": list(zip(x, 101325 + g)), "T": list(zip(x, T * (1 + g / 101325 * 0.286)))})
    net.probe("m", pipe="a", x=0.0)
    sim = net.build(64000)
    r = sim.run(0.35)
    air, fl = net.fluid.components[0], net.fluid.raw[0]
    c, gam = float(air.sound_speed(T)), float(air.gamma(T))
    nu = fl[13] * (T / 300) ** fl[14] * air.R * T / 101325

    def eq(w):
        Fv, Ft = (_bessel_ratio(np.array([a * np.sqrt(-1j * w * q / nu)]))[0] for q in (1.0, fl[15]))
        k, Z = w / c * np.sqrt((1 + (gam - 1) * Ft) / (1 - Fv)), 1 / np.sqrt((1 - Fv) * (1 + (gam - 1) * Ft))
        s = 1j * w * a / c
        Zr = ((1.393 - 0.167) * s + 0.457 * s * s) / (2 + (1.393 + 0.167) * s + 0.457 * s * s)
        return 1j * Z * np.cos(k * L) - Zr * np.sin(k * L)

    w = math.pi * c / 2 / (L + 0.6 * a) * (1 + 0.005j)
    for _ in range(40):
        h = w * 1e-6
        w -= eq(w) * h / ((eq(w + h) - eq(w - h)) / 2)
    # demodulate at the expected pitch; the slope of the phase and of the log amplitude remain
    t, p, P = r.t, r.p("m") - 101325, 2 * math.pi / w.real
    n = int(round(4 * P * sim.rate))
    z = np.convolve(p * np.exp(-1j * w.real * t), np.ones(n) / n, "valid")
    tz = t[: len(z)] + 2 * P
    k = (tz > 10 * P) & (tz < 45 * P)
    df = np.polyfit(tz[k], np.unwrap(np.angle(z[k])), 1)[0] / 2 / math.pi
    F = w.real / 2 / math.pi
    lin = peaks(np.linspace(100, 200, 4000), LinearResponse(net).impedance(np.linspace(100, 200, 4000), "a.a"))[0][0]
    return [Row("pitch, time domain", F + df, F, 6e-4, "Hz"), Row("decay rate", -np.polyfit(tz[k], np.log(np.abs(z[k])), 1)[0], w.imag, 0.03, "1/s"),
            Row("pitch, frequency-domain solver", lin, F, 5e-4, "Hz")]


@check("helmholtz", "Bottle resonance", "Helmholtz formula with end corrections 0.82 r and 0.6 r")
def _helmholtz():
    V, Ln, r = 1e-3, 0.05, 0.01
    net = Network(T=293.15)
    net.node("v", "volume", V=V, p=101325 + 20.0)
    net.neck("n", "v", "ambient", math.pi * r * r, length=Ln, radiation="flanged", end_correction=0.6)
    net.probe("p", node="v")
    sim = net.build(48000)
    y = sim.run(0.25)
    y, t = y.p("p") - 101325, y.t
    z = np.nonzero((y[:-1] > 0) & (y[1:] <= 0))[0]
    z = t[z] + y[z] / (y[z] - y[z + 1]) / sim.rate
    c = float(net.fluid.components[0].sound_speed(293.15))
    return [Row("pitch of 1 litre with a 5 cm neck", (len(z) - 1) / (z[-1] - z[0]), c / 2 / math.pi * math.sqrt(math.pi * r * r / (V * (Ln + 1.4216 * r))), 0.01, "Hz")]


@check("muffler", "Expansion chamber muffler", "transmission loss 10 lg(1 + (m - 1/m)² sin²(kL)/4)")
def _muffler():
    L, d1, d2 = 0.3, 0.04, 0.16
    kw = dict(acoustic_loss=0.0, friction=0.0, dx=0.0075)
    net = Network()
    net.mixing = False
    for n in ("j1", "j2"):
        net.node(n, "junction")
    net.pipe("in", "wall", "j1", length=18.0, diameter=d1, init=_pulse(18, 17.0, 0.05), **kw)
    net.pipe("chamber", "j1", "j2", length=L, diameter=d2, **kw)
    net.pipe("out", "j2", "ambient", length=18.0, diameter=d1, **kw)
    net.probe("i", pipe="in", x=17.3)
    net.probe("t", pipe="out", x=0.4)
    sim = net.build(48000)
    r = sim.run(0.098)
    n = 1 << 16
    f = np.fft.rfftfreq(n, 1 / sim.rate)
    i, t = r.p("i") - 101325, r.p("t") - 101325
    k = int(0.0021 * sim.rate)  # the incident pulse is past the probe, its echo is not yet back
    TL = -20 * np.log10(np.abs(np.fft.rfft(t, n)) / np.maximum(np.abs(np.fft.rfft(np.where(np.arange(len(i)) < k, i, 0), n)), 1e-30))
    m, c = (d2 / d1) ** 2, float(net.fluid.components[0].sound_speed(293.15))
    want = lambda F: 10 * math.log10(1 + 0.25 * (m - 1 / m) ** 2 * math.sin(2 * math.pi * F / c * L) ** 2)  # noqa: E731
    return [Row(f"attenuation at {F:.0f} Hz", float(np.interp(F, f, TL)), want(F), 0.4, "dB", 1.0) for F in (100, 0.25 * c / L, 450, 800)]


# --- engines -------------------------------------------------------------------------------------------
@check("compression", "Compression in a cylinder without heat loss", "isentrope of a Noble-Abel gas with temperature-dependent heat capacity")
def _compression():
    from .config import parse_text, read_text
    from .net import layout as LA
    from .session import Session

    p = parse_text(read_text("single_450")[0])
    p.net.probe("c", node=p.net.cylinders[0]["node"])
    s = Session(p, 48000.0)
    s.sim.set("fuel", 0, now=True)
    s.sim.model.cyl_f[:, LA.CF_HMULT] = 0.0
    s.run(0.2)
    r = s.run(0.05)
    P, T, rho = r.probes["c"][:, 0], r.probes["c"][:, 1], r.probes["c"][:, 2]
    k = int(np.argmax(P))
    k += int(np.argmax(P[k:])) if k > 400 else 400 + int(np.argmax(P[400:])) - k
    turn = np.unwrap(np.radians(r.crank[:, 0]))
    j = int(np.searchsorted(turn, turn[k] - math.radians(60)))  # the same charge 60 degrees earlier
    f, b = p.net.fluid, float(s.sim.model.cyl_f[0, LA.CF_COVOL])
    lo, hi = T[j], 3 * T[j]
    for _ in range(60):
        T2 = 0.5 * (lo + hi)
        x = np.linspace(T[j], T2, 200)
        y = (f.cp(x) - f.R()) / x
        gain = float(np.sum((y[1:] + y[:-1]) / 2 * np.diff(x)))
        lo, hi = (T2, hi) if gain < f.R() * math.log((1 / rho[j] - b) / (1 / rho[k] - b)) else (lo, T2)
    return [Row("temperature at top dead centre", T[k], T2, 3e-3, "K"), Row("pressure at top dead centre", P[k] / 1e5, f.R() * T2 / (1 / rho[k] - b) / 1e5, 3e-3, "bar")]


def _engine_at(preset, rpm, rate, controls=()):
    from .config import load
    from .net import layout as LA
    from .session import Session

    s = Session(load(preset), rate)
    s.sim.set("rpm", rpm, now=True)
    s.sim.model.crank[LA.X_OMEGA] = rpm * math.pi / 30
    for k, v in controls:
        s.sim.set(k, v, now=True)
    s.warm_up()
    s.run(max(0.15, 360 / rpm))
    return s.engine()


@check("petrol", "Modern 2.0 litre petrol engine at full load, 3000 rpm", "typical published ranges (Heywood; port-injected engines with 10-11:1)")
def _petrol():
    e = _engine_at("i4_2.0", 3000, 32000.0)
    return [Row("mean effective pressure", e["bmep"] / 1e5, 12.0, 0.12, "bar"), Row("fuel consumption", e["bsfc"], 255, 0.10, "g/kWh"),
            Row("volumetric efficiency", e["ve"] * 100, 95, 0.10, "%"), Row("peak pressure", e["pmax"] / 1e5, 80, 0.2, "bar")]


@check("r26b", "Mazda R26B four-rotor racing engine", "published: 608 Nm at 6500 rpm, 515 kW at 9000 rpm; port details are estimates")
def _r26b():
    a, b = _engine_at("rotary_4rotor", 6500, 24000.0), _engine_at("rotary_4rotor", 9000, 24000.0)
    return [Row("torque at 6500 rpm", a["torque"], 608, 0.15, "Nm"), Row("power at 9000 rpm", b["power"] / 1e3, 515, 0.15, "kW")]


# --- instruments ----------------------------------------------------------------------------------------
@check("flute", "Flute played at A4", "equal temperament, 440 Hz")
def _flute():
    from .config import load
    from .session import Session

    p = load("flute")
    s = Session(p, 48000.0)
    for k, v in p.notes["A4"].items():
        s.sim.set(k, v, now=True)
    s.run(0.5)
    y = s.run(0.4).mics[0]
    X = np.abs(np.fft.rfft(y * np.hanning(len(y)), 1 << 19))
    f = np.fft.rfftfreq(1 << 19, 1 / s.rate)
    m = (f > 200) & (f < 1000)
    return [Row("sounding pitch", float(f[m][np.argmax(X[m])]), 440.0, 0.009, "Hz")]


# --- 2D field --------------------------------------------------------------------------------------------
@check("shock2d", "Shock tube, 2D solver, along both axes", "exact solution of the Riemann problem", own_thread=False)
def _shock2d():
    from .field2d.sim import FieldSim

    rows = []
    for ax in ("x", "y"):
        half = {"x": [0, 0.2], "y": [0, 1]} if ax == "x" else {"x": [0, 1], "y": [0, 0.2]}
        d = {"gas": "argon", "ambient": {"pressure": 1e5, "temperature": 300},
             "field": {"x": [0, 0.4] if ax == "x" else [0, 0.01], "y": [0, 0.4] if ax == "y" else [0, 0.01], "cell": 1e-3, "viscosity": 0, "no_slip": False,
                       "borders": {k: "wall" for k in ("left", "right", "bottom", "top")}, "initial": [{**half, "pressure": 1e6, "temperature": 300}]}}
        s = FieldSim(d, "cpu")
        m0 = float(s.primitives()[0].sum())
        s.advance(2.0e-4)
        rho, u, v, dp, _ = s.primitives()
        ps, us = riemann(1e6 / s.R / 300, 1e6, 1e5 / s.R / 300, 1e5, 5 / 3)
        x = s.x if ax == "x" else s.y
        vel = (u if ax == "x" else v).mean(0 if ax == "x" else 1)
        p = (dp + s.p0).mean(0 if ax == "x" else 1)
        xs = 0.2 + math.sqrt(5 / 3 * s.R * 300) * math.sqrt(0.8 * ps / 1e5 + 0.2) * s.t
        m = (x > 0.2 + us * s.t + 0.15 * (xs - 0.2 - us * s.t)) & (x < xs - 0.15 * (xs - 0.2 - us * s.t))
        rows += [Row(f"along {ax}: pressure behind the shock", p[m].mean() / 1e3, ps / 1e3, 3e-3, "kPa"), Row(f"along {ax}: speed behind the shock", vel[m].mean(), us, 3e-3, "m/s"),
                 Row(f"along {ax}: mass lost", abs(float(rho.sum()) / m0 - 1), 0.0, 1e-7, "", 1.0)]
    return rows


@check("round2d", "A quiet pulse spreads as a circle", "exact solution of the 2D wave equation (Fourier-Bessel integral)", own_thread=False)
def _round2d():
    from .field2d.sim import FieldSim

    w = 0.012
    s = FieldSim({"field": {"x": [-0.1, 0.1], "y": [-0.1, 0.1], "cell": 1e-3, "viscosity": 0,
                            "initial": [{"pulse": {"center": [0, 0], "overpressure": 1.0, "width": w}}]}}, "cpu")
    s.advance(0.07 / s.c0)
    dp, n = s.primitives()[3], s.nx // 2

    def crest(r, p):  # top of the wave between the samples: radius and height
        i = int(np.argmax(p))
        a, b = 0.5 * (p[i - 1] - p[i + 1]), p[i - 1] - 2 * p[i] + p[i + 1]
        return r[i] + a / b * (r[1] - r[0]), p[i] - 0.5 * a * a / b

    k = (np.arange(600) + 0.5) * 12 / w / 600
    r = np.linspace(0.065, 0.085, 81)
    j0 = np.cos(np.outer(k, r)[..., None] * np.sin((np.arange(120) + 0.5) * math.pi / 120)).mean(-1)
    R, H = crest(r, (w * w / 2 * k * np.exp(-((k * w) ** 2) / 4) * np.cos(k * s.c0 * s.t)) @ j0 * (k[1] - k[0]))
    q, d = np.arange(n + 30, s.nx - 12), np.arange(n + 20, s.nx - 30)
    a, b = crest(s.x[q], 0.5 * (dp[n - 1, q] + dp[n, q])), crest(math.sqrt(2) * s.x[d], dp[d, d])
    return [Row("along the grid: radius of the crest", a[0] * 1e3, R * 1e3, 2e-3, "mm"), Row("along the grid: height of the crest", a[1], H, 0.01, "Pa"),
            Row("along the diagonal: radius of the crest", b[0] * 1e3, R * 1e3, 2e-3, "mm"), Row("along the diagonal: height of the crest", b[1], H, 0.01, "Pa")]


@check("gpu", "Graphics processor against processor", "the same scheme, once in WebGPU and once in Numba", own_thread=False)
def _gpu():
    from .field2d.sim import FieldSim

    d = {"field": {"x": [0, 0.12], "y": [0, 0.06], "cell": 1e-3, "axisymmetric": True, "walls": [{"x": [0, 0.05], "y": [0.015, 0.018]}],
                   "initial": [{"x": [0, 0.02], "y": [0, 0.015], "pressure": "1.2 bar", "temperature": "400 K"}]}, "probes": [{"at": [0.09, 0.02]}]}
    try:
        g = FieldSim(d, os.environ.get("GASCOUSTIC_GPU", "auto"))
    except ValueError:
        return []
    if "GPU" not in g.backend.device:
        return []  # none on this computer
    c = FieldSim(d, "cpu")
    t, a = g.advance(2.5e-4)
    q, b = c.advance(2.5e-4)
    y, z = g.probe_series(a, 0, "sound"), c.probe_series(b, 0, "sound")
    return [Row("largest difference at a probe, against the peak", float(np.abs(np.interp(q, t, y) - z).max() / np.abs(z).max()), 0.0, 2e-3, "", 1.0)]


from .field2d import checks as _  # noqa: E402, F401  registers the checks of the 2D solver


# --- running them -----------------------------------------------------------------------------------------
def fmt(x):
    a = abs(x)
    return "0" if a == 0 else f"{x:.2e}" if a < 1e-3 or a >= 1e6 else f"{x:.4g}" if a < 1000 else f"{x:,.0f}"


def run_check(name):
    t = time.perf_counter()
    rows = CHECKS[name][2]()
    return rows, time.perf_counter() - t


def run_all(only=(), markdown=None):
    from .units import ConfigError

    bad = [n for n in only or () if n not in CHECKS]
    if bad:
        raise ConfigError(f"there is no check named '{bad[0]}' (checks: {', '.join(CHECKS)})")
    names = list(only or CHECKS)
    failed, total, lines, t0 = 0, 0, [], time.perf_counter()
    with ThreadPoolExecutor(max(1, min(4, (os.cpu_count() or 2)))) as ex:
        jobs = {n: ex.submit(run_check, n) for n in names if CHECKS[n][3]}  # the 2D solver uses all cores by itself
        for n in names:
            title, source, *_ = CHECKS[n]
            rows, secs = jobs[n].result() if n in jobs else run_check(n)
            print(f"\n{title}   [{n}, {secs:.1f} s]\n  reference: {source}", flush=True)
            lines += [f"\n### {title}\n", f"Reference: {source}.\n"]
            if not rows:
                print("  skipped: no graphics processor was found")
                lines.append("Skipped on this computer: no graphics processor was found.")
                continue
            lines += ["| Quantity | Result | Reference | Error | Allowed |", "| --- | ---: | ---: | ---: | ---: |"]
            for r in rows:
                total += 1
                failed += not r.ok
                rel = r.span is None
                err = f"{r.error * 100:+.2f} %" if rel else f"{r.got - r.want:+.2g}"
                tol = f"{r.tol * 100:g} %" if rel else f"{r.tol:g}"
                print(f"  {'ok  ' if r.ok else 'FAIL'} {r.what:<58} {fmt(r.got):>10}  {fmt(r.want):>10} {r.unit:<7} {err:>10}  (allowed {tol})", flush=True)
                lines.append(f"| {r.what} | {fmt(r.got)} {r.unit} | {fmt(r.want)} {r.unit} | {err} | {tol} |")
    print(f"\n{total - failed} of {total} comparisons passed in {time.perf_counter() - t0:.0f} s")
    if markdown:
        with open(markdown, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines).strip() + "\n")
    return 1 if failed else 0
