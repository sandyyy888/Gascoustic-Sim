"""Gas properties for the 2D solver: temperature-dependent, for one gas or two that mix.

The heat capacity comes from the NASA polynomials (gas/thermo.py), condensed into a fifth-degree
polynomial in z = T / (T + Ts) that single precision and a graphics processor can evaluate quickly.
It is exact at the ambient temperature and within about 0.3 % for air from 150 to 4000 K, which puts
the speed of sound within 0.1 %. Viscosity follows Sutherland's law, fitted to kinetic theory.
"""
from __future__ import annotations

import numpy as np

from ..gas.thermo import make_mixture

# places in the table that the kernels read
P0, RHO0, TWO, R1, DR, S1, A1, S2, A2, T0, MU1, SU1, MU2, SU2, PR, Q0, SC = 0, 1, 2, 3, 4, 5, 6, 12, 13, 19, 20, 21, 22, 23, 24, 25, 26
SIZE = 28
FIT_T = np.linspace(150.0, 4000.0, 500)


def heat_capacity_fit(gas, t0):
    """(1 / Ts, six coefficients): cv = sum a_k z^k with z = T / (T + Ts), exact at t0."""
    y, best = np.asarray(gas.cv(FIT_T)) * np.ones_like(FIT_T), None
    for ts in np.geomspace(250, 3000, 26):
        z, z0 = FIT_T / (FIT_T + ts), t0 / (t0 + ts)
        A = np.stack([z**k - z0**k for k in range(1, 6)], 1) / y[:, None]
        c = np.linalg.lstsq(A, y / y - float(gas.cv(t0)) / y, rcond=1e-13)[0]
        err = np.abs(A @ c + float(gas.cv(t0)) / y - 1).max()
        if best is None or err < best[0]:
            best = err, 1 / ts, np.array([float(gas.cv(t0)) - sum(c[k - 1] * z0**k for k in range(1, 6)), *c])
    return best[1], best[2]


def sutherland(gas, t0):
    """(viscosity at t0, S / t0) that follow kinetic theory best between 200 and 2500 K."""
    t = np.geomspace(200, 2500, 40)
    y, m0 = gas.viscosity(t), float(gas.viscosity(t0))
    s = np.linspace(0, 2, 401)[:, None]
    x = t / t0
    return m0, float(s[np.argmin(np.abs(x**1.5 * (1 + s) / (x + s) * m0 / y - 1).max(1)), 0])


class FieldGas:
    """The surrounding gas and, where given, a second one that comes out of the sources."""

    def __init__(self, ambient, source, p0, t0, viscosity=1.0):
        a = make_mixture(ambient)
        b = a if source is None else make_mixture(source)
        self.a, self.b, self.two = a, b, source is not None
        self.p0, self.T0 = p0, t0
        self.Ra, self.Rb = a.R, b.R
        self.fit = [heat_capacity_fit(m, t0) for m in (a, b)]
        self.rho0 = p0 / (a.R * t0)
        self.gamma0 = 1 + a.R / float(a.cv(t0))
        self.c0 = float(np.sqrt(self.gamma0 * a.R * t0))
        (m1, s1), (m2, s2) = sutherland(a, t0), sutherland(b, t0)
        self.mu0 = viscosity * m1
        t = self.table = np.zeros(SIZE, np.float32)
        t[[P0, RHO0, TWO, R1, DR, S1, S2, T0]] = p0, self.rho0, self.two, a.R, b.R - a.R, self.fit[0][0], self.fit[1][0], t0
        t[A1:A1 + 6], t[A2:A2 + 6] = self.fit[0][1], self.fit[1][1]
        t[[MU1, SU1, MU2, SU2, PR, SC]] = m1 * viscosity, s1, m2 * viscosity, s2, float(a.prandtl(t0)), 0.7
        t[Q0] = 0.5 * (self.gamma0 + 1) / self.gamma0

    # --- the same formulas as in the kernels, for whole fields -----------------------------------------
    def R(self, y=0.0):
        return self.Ra + (self.Rb - self.Ra) * y

    def temperature(self, rho, p, y=0.0):
        return p / (rho * self.R(y))

    def gm1(self, T, y=0.0):
        """gamma - 1 at temperature T for a mass fraction y of the second gas."""
        cv = []
        for s, a in self.fit:
            z = T * s / (1 + T * s)
            cv.append(a[0] + z * (a[1] + z * (a[2] + z * (a[3] + z * (a[4] + z * a[5])))))
        return self.R(y) / (cv[0] + (cv[1] - cv[0]) * y if self.two else cv[0])

    def sound_speed(self, rho, p, y=0.0):
        return np.sqrt((1 + self.gm1(self.temperature(rho, p, y), y)) * p / rho)

    def energy(self, rho, p, y=0.0):
        """Internal energy per volume, exact (NASA polynomials), counted from the ambient temperature."""
        T = self.temperature(rho, p, y)
        ea, eb = self.a.e(T) - self.a.e(self.T0), self.b.e(T) - self.b.e(self.T0)
        return rho * (ea + (eb - ea) * y if self.two else ea)
