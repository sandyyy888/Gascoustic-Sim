"""Checks of the 2D solver against exact solutions and measurements (part of `gascoustic validate`)."""
from __future__ import annotations

import math

import numpy as np

from ..validate import Row, check

SHUT = {k: "wall" for k in ("left", "right", "bottom", "top")}


def _sim(field, backend="cpu", **kw):
    from .sim import FieldSim

    return FieldSim({"field": field, **kw}, backend)


def _crest(x, p):
    """Place and height of the top of a pulse, between the samples."""
    i = int(np.argmax(p))
    a, b = 0.5 * (p[i - 1] - p[i + 1]), p[i - 1] - 2 * p[i] + p[i + 1]
    return x[i] + a / b * (x[1] - x[0]), p[i] - 0.5 * a * a / b


@check("hot2d", "Hot gas and gas that changes its heat capacity, 2D", "NASA heat capacities; exact Riemann problem of a gas with variable heat capacity", own_thread=False)
def _hot():
    from ..gas.thermo import make_mixture

    air, rows = make_mixture("air"), []
    for T in (900.0, 2000.0):
        s = _sim({"x": [0, 0.8], "y": [0, 0.008], "cell": 1e-3, "viscosity": 0, "no_slip": False, "borders": SHUT, "initial": [{"x": [-1, 2], "y": [-1, 1], "temperature": T}]})
        c, rho = float(air.sound_speed(T)), s.p0 / s.R / T
        U, g = np.array(s.backend.download(), float), 20 * np.exp(-(((s.x - 0.2) / 0.01) ** 2))
        U[0], U[1], U[3] = U[0] + g / c**2, U[1] + g / c, U[3] + g
        s.backend.upload(U)
        s.advance(0.4 / c)
        rows.append(Row(f"speed of sound in air at {T:.0f} K", (_crest(s.x, s.primitives()[3][4])[0] - 0.2) / s.t, c, 2e-3, "m/s"))
    # shock tube: 30 bar at 900 K against 1 bar at 300 K
    pl, Tl, pr, Tr, R = 30e5, 900.0, 1e5, 300.0, air.R

    def shock(p):  # speed and temperature behind a shock (Hugoniot)
        lo, hi, r1, h1 = Tr, 8000.0, pr / R / Tr, float(air.h(Tr))
        for _ in range(60):
            T = 0.5 * (lo + hi)
            lo, hi = (lo, T) if float(air.h(T)) - h1 > 0.5 * (p - pr) * (1 / r1 + R * T / p) else (T, hi)
        return math.sqrt((p - pr) * (1 / r1 - R * T / p)), T

    def fan(p):  # expansion at constant entropy
        q, T, u = np.geomspace(pl, p, 401), Tl, 0.0
        for a, b in zip(q[:-1], q[1:]):
            m = math.sqrt(a * b)
            Tm = T * (m / a) ** (R / float(air.cp(T)))
            u += (a - b) * R * Tm / (m * float(air.sound_speed(Tm)))
            T *= (b / a) ** (R / float(air.cp(Tm)))
        return u

    lo, hi = pr, pl
    for _ in range(30):
        p = 0.5 * (lo + hi)
        lo, hi = (lo, p) if shock(p)[0] > fan(p) else (p, hi)
    us, Ts = shock(p)
    W = us / (1 - (pr / R / Tr) / (p / R / Ts))
    s = _sim({"x": [0, 0.6], "y": [0, 0.004], "cell": 5e-4, "viscosity": 0, "no_slip": False, "borders": SHUT, "initial": [{"x": [-1, 0.2], "y": [-1, 1], "pressure": pl, "temperature": Tl}]},
             ambient={"pressure": pr, "temperature": Tr})
    s.advance(0.25 / W)
    rho, u, _, dp, y = s.primitives()
    a, b = 0.2 + us * s.t, 0.2 + W * s.t
    m = (s.x > a + 0.3 * (b - a)) & (s.x < b - 0.15 * (b - a))
    rows += [Row("pressure behind the shock", (dp[4][m].mean() + pr) / 1e5, p / 1e5, 3e-3, "bar"), Row("temperature behind the shock", s.gas.temperature(rho, dp + pr, y)[4][m].mean(), Ts, 6e-3, "K")]
    # helium drifting through air at 100 m/s must not make a sound
    s = _sim({"x": [0, 0.4], "y": [0, 0.008], "cell": 1e-3, "viscosity": 0, "no_slip": False, "sponge": 0, "wind": [100, 0], "borders": {"bottom": "wall", "top": "wall"},
              "source_gas": "helium", "initial": [{"x": [0.1, 0.2], "y": [-1, 1], "velocity": [100, 0], "dye": 1}]})
    s.advance(1e-3)
    rows.append(Row("false noise of a drifting border helium/air, share of 1 atm", float(np.abs(s.primitives()[3]).max()) / s.p0, 0.0, 1e-5, "", 1.0))
    return rows


@check("wedge2d", "Oblique shock on a wedge, with slanted walls on a square grid", "theory of oblique shocks (theta-beta-M relation)", own_thread=False)
def _wedge():
    M, deg, dx, c = 2.5, 15.0, 5e-4, 343.24
    th = math.radians(deg)
    lo, hi = math.asin(1 / M), math.radians(64)
    for _ in range(60):
        b = 0.5 * (lo + hi)
        lo, hi = (b, hi) if 2 / math.tan(b) * (M * M * math.sin(b) ** 2 - 1) / (M * M * (1.4 + math.cos(2 * b)) + 2) < math.tan(th) else (lo, b)
    ratio = 1 + 2.8 / 2.4 * (M * M * math.sin(b) ** 2 - 1)
    h = 0.1 * math.tan(th)
    s = _sim({"x": [0, 0.1], "y": [0, 0.07], "cell": dx, "viscosity": 0, "no_slip": False, "sponge": 0, "wind": [M * c, 0], "borders": {"bottom": "wall"},
              "walls": [{"shape": "polygon", "points": [[0.02, -0.01], [0.02, 0], [0.12, h], [0.12, -0.01]]}],
              "sources": [{"x": [0, 2 * dx], "y": [0, 0.07], "velocity": [M * c, 0], "ramp": 0}]})
    s.advance(0.3 / (M * c))
    p, mid = s.primitives()[3] / s.p0 + 1, 0.5 * (1 + ratio)
    i = np.arange(int(0.045 / dx), int(0.085 / dx))
    j = np.array([np.nonzero(p[:, k] > mid)[0].max() for k in i])
    y = s.y[j] + dx * (p[j, i] - mid) / (p[j, i] - p[j + 1, i])
    X, Y = np.meshgrid(s.x, s.y)
    m = (X > 0.05) & (X < 0.08) & (Y > (X - 0.02) * math.tan(th) + 2 * dx) & (Y < (X - 0.02) * math.tan(b) - 4 * dx)
    return [Row("angle of the shock", math.degrees(math.atan(np.polyfit(s.x[i], y, 1)[0])), math.degrees(b), 5e-3, "deg"), Row("pressure ratio", p[m].mean(), ratio, 5e-3)]


@check("slant2d", "Sound in a pipe that lies 30 degrees to the grid", "a straight pipe of any direction carries sound unchanged at the speed of sound", own_thread=False)
def _slant():
    a, L, w = math.radians(30), 0.5, 0.02
    c, n, m = math.cos(a), math.sin(a), 1.2 * w
    s = _sim({"x": [-m, L * c + m], "y": [-m, L * n + m], "cell": 1e-3, "viscosity": 0, "no_slip": False, "borders": SHUT,
              "walls": [{"x": [-9, 9], "y": [-9, 9]}, {"shape": "line", "points": [[-0.9 * m * c, -0.9 * m * n], [(L + 0.9 * m) * c, (L + 0.9 * m) * n]], "thickness": w, "gas": True}]})
    X, Y = np.meshgrid(s.x, s.y)
    t, gas = X * c + Y * n, s.mask == 0
    g = 100 * np.exp(-(((t - 0.1) / 0.03) ** 2)) * gas
    s.backend.upload(np.stack([g / s.c0**2, g / s.c0 * c, g / s.c0 * n, g, 0 * g]))
    V = s.cells.vol
    mass = lambda: float((s.backend.download()[0] * V).sum())  # noqa: E731
    m0, T, S = mass(), [], []
    at = [np.nonzero(gas & (np.abs(t - q) < 7.5e-4)) for q in (0.15, 0.45)]
    while s.t < 0.4 / s.c0 + 1e-4:
        s.advance(steps=2)
        T.append(s.t)
        S.append([s.backend.download()[3][q].mean() for q in at])
    (ta, pa), (tb, pb) = (_crest(np.array(T), np.array(S)[:, q]) for q in (0, 1))
    return [Row("speed", 0.3 / (tb - ta), s.c0, 6e-3, "m/s"), Row("height after 30 cm (15 pipe widths)", pb / pa, 1.0, 0.02),
            Row("change of the pulse's mass", mass() / m0 - 1, 0.0, 1e-4, "", 1.0)]


@check("friction2d", "Friction and heat conduction, 2D", "slowest eddy in a square box (Stokes eigenvalue 52.34); exact decay of a temperature wave", own_thread=False)
def _friction():
    L = 0.02
    f = {"x": [0, L], "y": [0, L], "cell": L / 40, "viscosity": 500, "borders": SHUT}
    s = _sim(f)
    X, Y = np.meshgrid(s.x / L, s.y / L)
    a, b = (lambda q: np.sin(math.pi * q) ** 2), (lambda q: np.sin(2 * math.pi * q))
    s.backend.upload(np.stack([0 * X, 2 * s.rho0 * a(X) * b(Y), -2 * s.rho0 * b(X) * a(Y), 0 * X, 0 * X]))
    tau, E = L * L * s.rho0 / s.mu, []
    for _ in range(2):
        s.advance(0.03 * tau)
        _, u, v, _, _ = s.primitives()
        E.append((u * u + v * v).mean())
    rows = [Row("decay constant of the eddy", 0.5 * math.log(E[0] / E[1]) / 0.03, 52.34, 0.01)]
    s = _sim({**f, "no_slip": False})
    k = math.pi / L
    w = np.cos(k * np.tile(s.x, (s.ny, 1)))
    s.backend.upload(np.stack([s.rho0 * (s.T0 / (s.T0 + w) - 1), 0 * w, 0 * w, 0 * w, 0 * w]))
    D = 500 * float(s.gas.a.conductivity(s.T0)) / (s.rho0 * float(s.gas.a.cp(s.T0)))
    s.advance(0.5 / (D * k * k))
    rho, _, _, dp, y = s.primitives()
    left = ((s.gas.temperature(rho, dp + s.p0, y) - s.T0) * w).mean() * 2
    return [*rows, Row("decay of a temperature wave, exponent", -math.log(left), 0.5, 0.01)]


@check("street2d", "Vortex street behind a round wire at Reynolds number 100", "C. H. K. Williamson, J. Fluid Mech. 206 (1989): St = 0.164", own_thread=False)
def _street():
    D, N, Re, U = 1e-3, 12, 100.0, 0.3 * 343.24
    s = _sim({"x": [-5 * D, 11 * D], "y": [-7 * D, 7 * D], "cell": D / N, "wind": [U, 0], "viscosity": U * D / Re / 1.508e-5, "sponge": N,
              "walls": [{"shape": "circle", "center": [0, 0], "radius": D / 2}], "initial": [{"shape": "circle", "center": [1.5 * D, 0.4 * D], "radius": 0.6 * D, "velocity": [0, 0.5 * U]}]},
             probes=[{"at": [2.5 * D, 0.6 * D], "quantity": "velocity_y"}])
    T, S, drag = [], [], []
    while s.t < 22 * D / (0.164 * U):
        t, o = s.advance(steps=256)
        T.append(t)
        S.append(s.probe_series(o, 0, "velocity_y"))
        if s.t > 13 * D / (0.164 * U):
            fx = s.force((-D, D), (-D, D))
            drag.append(fx[0] + fx[2])
    t, y = np.concatenate(T), np.concatenate(S)
    late = t > 0.55 * t[-1]
    t, y = t[late], y[late] - y[late].mean()
    z = np.nonzero((y[:-1] < 0) & (y[1:] >= 0))[0]
    up = t[z] - y[z] * (t[z + 1] - t[z]) / (y[z + 1] - y[z])
    return [Row("Strouhal number", (len(up) - 1) / (up[-1] - up[0]) * D / U, 0.164, 0.05), Row("drag coefficient (free stream: 1.32 to 1.36; here in a tunnel)", np.mean(drag) / (0.5 * s.rho0 * U * U * D), 1.34, 0.1)]


@check("les2d", "The turbulence model knows when to be silent", "A. W. Vreman, Phys. Fluids 16 (2004): zero in plain shear, C (cell)^2 |a| / sqrt(2) in plane strain", own_thread=False)
def _les():
    rows = []
    for name, want in (("plain shear", 0.0), ("plane strain", 1.0)):
        s = _sim({"x": [-0.02, 0.02], "y": [-0.02, 0.02], "cell": 1e-3, "turbulence": "les", "sponge": 0})
        X, Y = np.meshgrid(s.x, s.y)
        a = 1000.0
        u, v = (a * Y, 0 * Y) if name == "plain shear" else (a * X, -a * Y)
        s.backend.upload(np.stack([0 * X, s.rho0 * u, s.rho0 * v, 0 * X, 0 * X]))
        from .cpu import diffuse

        b = s.backend
        diffuse(b.U, b.gas, s.gas.table, b.Q, b.M, b.rim, *b.open, *b.drag, np.float32(0), np.float32(s.les), np.float32(s.dx), b.rf, False, True, 1)
        got = float(b.M[2, 20, 20]) / (0.07 * s.rho0 * s.dx**2 * a / math.sqrt(2))
        rows.append(Row(f"turbulent viscosity in {name}, against the formula", got, want, 1e-3 if want else 1e-6, "", None if want else 1.0))
    return rows
