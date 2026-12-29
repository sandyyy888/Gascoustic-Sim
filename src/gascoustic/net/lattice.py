"""Compiled kernels: mufflers whose sound field is resolved in three dimensions.

The gas in such a chamber is one well-mixed volume (mass, energy, composition), and on top of it a
lattice of cells carries the pressure differences: linear acoustics with flows between neighbours,
advanced by leapfrog steps. That is accurate as long as pressures inside differ by a few per cent,
and it lets sound travel across the chamber, which plane-wave models cannot do.
"""
from math import ceil, sqrt

import numba as nb

from .._jit import FAST, INLINE
from .layout import *  # noqa: F401,F403


@nb.njit(**INLINE)
def windows(m, lo, hi, stiff):
    """Mean pressure deviation, and its rate, where pipes look into the chamber."""
    c, gi, gf = m.lat_c, m.win_i, m.win_f
    for w in range(gi.shape[0]):
        a = gi[w, GI_FIRST]
        if not lo <= m.win_l[a] < hi:
            continue
        p = r = 0.0
        for j in range(a, a + gi[w, GI_N]):
            q = m.win_l[j]
            p += c[q, CL_P]
            r += c[q, CL_R] * c[q, CL_IV]
        gf[w, GF_P], gf[w, GF_R] = p / gi[w, GI_N], stiff * r / gi[w, GI_N]


@nb.njit(**FAST)
def lattice(m, dt):
    nf, li, lf, c, gi, gf = m.nodes_f, m.lat_i, m.lat_f, m.lat_c, m.win_i, m.win_f
    for h in range(m.cham_i.shape[0]):
        n, c0, c1, f0, f1 = m.cham_i[h, 0], m.cham_i[h, 1], m.cham_i[h, 2], m.cham_i[h, 3], m.cham_i[h, 4]
        rho = nf[n, NF_M] / nf[n, NF_V]
        g = nf[n, NF_CP] / (nf[n, NF_CP] - nf[n, NF_R])
        stiff = g * nf[n, NF_P]  # rho c^2
        for q in range(c0, c1):
            c[q, CL_Q] = 0.0
        total = 0.0
        for w in range(gi.shape[0]):
            if gi[w, GI_NODE] != n:
                continue
            total += gf[w, GF_Q] / rho
            for j in range(gi[w, GI_FIRST], gi[w, GI_FIRST] + gi[w, GI_N]):
                c[m.win_l[j], CL_Q] += gf[w, GF_Q] / rho / gi[w, GI_N]
            gf[w, GF_Q] = 0.0
        sub = max(int(ceil(dt * sqrt(stiff / rho) * m.cham_f[h] / 0.95)), 1)
        ts = dt / sub
        mean = total / nf[n, NF_V]
        ir = 1.0 / rho
        for _ in range(sub):
            for q in range(c0, c1):
                c[q, CL_R] = 0.0
            for f in range(f0, f1):
                a, b = li[f, AI_A], li[f, AI_B]
                q0 = lf[f, AF_Q]
                q1 = (q0 + ts * lf[f, AF_AL] * ir * (c[a, CL_P] - c[b, CL_P])) / (1.0 + ts * (lf[f, AF_RES] * ir + lf[f, AF_K] * abs(q0)))
                lf[f, AF_Q] = q1
                c[a, CL_R] -= q1
                c[b, CL_R] += q1
            for q in range(c0, c1):
                c[q, CL_P] += ts * stiff * ((c[q, CL_R] + c[q, CL_Q]) * c[q, CL_IV] - mean)
        windows(m, c0, c1, stiff)
