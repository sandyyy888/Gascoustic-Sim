"""Turbocharger data: compressor maps from the size of the wheel, or from measured points.

The calculated map uses dimensionless laws for peak pressure, choking and surge flow. Their constants
were fitted to two maps published by Garrett (GT1544 and GT3076R, 44 and 76 mm wheels); over all 84
points of both maps the pressure ratio is met within 1.3 % on average and 4 % at worst.
"""
from __future__ import annotations

import math

import numpy as np

from ..net import layout as L
from ..units import ConfigError

T_REF, P_REF = 298.15, 1.0e5
CP, R = 1005.0, 287.05
KAPPA = R / CP


def characteristic(wheel, inducer, efficiency=0.76, backsweep=35.0, t=T_REF, p=P_REF):
    """Functions of the tip speed u2 (m/s): peak pressure ratio, surge flow and choking flow (kg/s, corrected)."""
    a0 = math.sqrt(1.4 * R * t)
    size = wheel / 0.0762
    psi0 = efficiency * (0.86 - 0.0036 * backsweep) * size**0.214  # small wheels suffer from gaps and friction
    flow = p / (R * t) * a0 * math.pi / 4 * inducer**2 * min(size, 1.6) ** 0.30

    def line(u2):
        mu = u2 / a0
        m1 = mu * inducer / wheel
        head = max(psi0 * (1 - 0.049 * mu**3), 0.2 * psi0) * u2**2
        ratio = (1 + head / (CP * t)) ** (1 / KAPPA)
        choke = flow * max(0.453 * m1 / (1 + (m1 / 0.993) ** 13.0) ** (1 / 13.0), 0.13)
        surge = choke * min(0.348 + 0.065 * mu**3, 0.8)
        return ratio, surge, choke, mu

    return line


def _shape(mu):  # speed lines fall gently at low tip speed and get a sharp knee at high speed
    return max(2.84 * mu - 0.51, 1.0), 0.346 + 0.22 * mu


def pressure_ratio(m, peak, surge, choke, mu):
    """One speed line, including the unstable part left of the surge point and reverse flow."""
    n, k = _shape(mu)
    m = np.asarray(m, float)
    rise = peak - 1.0
    x = np.clip((m - surge) / (choke - surge), 0.0, 1.0)
    right = 1.0 + rise * (1.0 - x**n) ** k
    s = np.clip(m / surge, 0.0, 1.0)
    left = 1.0 + rise * (0.72 + 0.28 * s * s * (3 - 2 * s))
    back = 1.0 + 0.72 * rise + (m / choke) ** 2 * (0.5 + 1.5 * rise)
    y = np.where(m < 0, back, np.where(m < surge, left, right))
    over = np.clip(m / choke - 1.0, 0.0, None)  # past choking the pressure falls off a cliff
    return np.maximum(y - over * (3.0 + 6.0 * rise), 0.05)


def efficiency_of(m, best, surge, choke, mu):
    x = (np.asarray(m, float) - surge) / (choke - surge)
    e = best * max(1.0 - 0.28 * (mu - 1.0) ** 2, 0.5) * (1.0 - 0.68 * (x - 0.42) ** 2 - 4.0 * np.clip(x - 0.92, 0, None))
    return np.clip(e, 0.12, 0.95)


def _grid(line, best, nmax_u2):
    """Sample speed lines on the grid the kernel interpolates."""
    ratio, eta, choke = np.zeros((L.MAP_NS, L.MAP_NM)), np.zeros((L.MAP_NS, L.MAP_NM)), np.zeros(L.MAP_NS)
    share = np.linspace(L.MAP_LO, L.MAP_HI, L.MAP_NM)
    for i, f in enumerate(np.linspace(0, 1, L.MAP_NS)):
        peak, surge, ch, mu = line(max(f, 1e-3) * nmax_u2)
        ratio[i], eta[i], choke[i] = pressure_ratio(share * ch, peak, surge, ch, mu), efficiency_of(share * ch, best, surge, ch, mu), ch
    return ratio, eta, choke


def compressor_map(wheel, inducer, efficiency=0.76, backsweep=35.0):
    """(ratio, eta, choke, largest speed in rad/s) for a wheel of the given size."""
    if not inducer < wheel:
        raise ConfigError("the inlet of a compressor wheel must be smaller than its outer diameter")
    u2 = 610.0  # tip speed where aluminium wheels end
    return (*_grid(characteristic(wheel, inducer, efficiency, backsweep), efficiency, u2), 2 * u2 / wheel)


def measured_compressor(rows, wheel):
    """The same from measured points: rows of [speed rpm, flow kg/s, pressure ratio, efficiency]."""
    a = np.array([r for r in rows], float)
    speeds = np.unique(a[:, 0])
    if len(speeds) < 2:
        raise ConfigError("a compressor map needs at least two speed lines")
    fits = []
    for n in speeds:
        q = a[a[:, 0] == n]
        q = q[np.argsort(q[:, 1])]
        if len(q) < 3:
            raise ConfigError(f"the speed line at {n:.0f} rpm needs at least three points")
        k = int(np.argmax(q[:, 2]))
        peak, surge = q[k, 2], max(q[0, 1], 1e-6)
        last = min((q[-1, 2] - 1) / max(peak - 1, 1e-3), 0.98)
        mu = n * math.pi / 30 * wheel / 2 / math.sqrt(1.4 * R * T_REF)
        e, kk = _shape(mu)
        x_last = max(1.0 - max(last, 0.05) ** (1 / kk), 1e-3) ** (1 / e)  # where the last point sits on the curve
        fits.append((n, peak, surge, surge + (q[-1, 1] - surge) / max(x_last, 0.4), q, mu))
    top = speeds[-1] * 1.1
    ratio, eta, choke = np.zeros((L.MAP_NS, L.MAP_NM)), np.zeros((L.MAP_NS, L.MAP_NM)), np.zeros(L.MAP_NS)
    share = np.linspace(L.MAP_LO, L.MAP_HI, L.MAP_NM)
    ns = np.array([f[0] for f in fits])
    psi = np.array([(f[1] ** KAPPA - 1) / f[0] ** 2 for f in fits])
    for i, n in enumerate(np.linspace(0, top, L.MAP_NS)):
        at = lambda y: float(np.interp(n, ns, y))  # noqa: E731
        peak = (1 + at(psi) * n * n) ** (1 / KAPPA)
        ch = at([f[3] for f in fits]) * (max(n / ns[0], 0.35) if n < ns[0] else 1.0)
        su = at([f[2] / f[3] for f in fits]) * ch
        curve = pressure_ratio(share * ch, peak, su, ch, n * math.pi / 30 * wheel / 2 / math.sqrt(1.4 * R * T_REF))
        eff = np.zeros_like(share)
        shape = np.zeros_like(share)
        for j, w in _between(n, ns):  # measured points correct the general shape
            _, pk, s0, c0, q, mu = fits[j]
            y = np.interp(share, q[:, 1] / c0, (q[:, 2] - 1) / max(pk - 1, 1e-3) - (pressure_ratio(q[:, 1], pk, s0, c0, mu) - 1) / max(pk - 1, 1e-3), left=0, right=0)
            shape += w * y
            eff += w * np.interp(share, q[:, 1] / c0, q[:, 3])
        ratio[i], eta[i], choke[i] = curve + shape * (peak - 1), np.clip(eff, 0.12, 0.95), ch
    return ratio, eta, choke, top * math.pi / 30


def _between(n, ns):
    if n <= ns[0]:
        return [(0, 1.0)]
    if n >= ns[-1]:
        return [(len(ns) - 1, 1.0)]
    j = int(np.searchsorted(ns, n)) - 1
    w = (n - ns[j]) / (ns[j + 1] - ns[j])
    return [(j, 1 - w), (j + 1, w)]


def measured_turbine(rows):
    """Rows of [pressure ratio, corrected flow kg/s, efficiency] -> (table for the kernel, largest ratio - 1)."""
    a = np.array(rows, float)
    a = a[np.argsort(a[:, 0])]
    if len(a) < 3:
        raise ConfigError("a turbine map needs at least three points")
    top = a[-1, 0] - 1.0
    er = 1.0 + np.linspace(0, top, L.MAP_NM)
    first = np.concatenate([[1.0], a[:, 0]]), np.concatenate([[0.0], a[:, 1]])
    ratio = np.zeros((L.MAP_NS, L.MAP_NM))
    ratio[0], ratio[1] = np.interp(er, *first), np.interp(er, a[:, 0], a[:, 2])
    return ratio, top


def wheel_inertia(diameter, turbine=False):
    """Compressor wheels are aluminium, turbine wheels a nickel alloy three times as heavy. Fitted to
    measured rotors: 1.06e-5 kg m2 (52 / 43 mm wheels) and 2.1e-5 kg m2 (T25, 53 mm turbine)."""
    return (8200.0 * 0.0052 if turbine else 2750.0 * 0.0040) * diameter**5
