"""Compiled kernels, part 1: gas state and the finite-volume scheme inside the pipes.

Equations (quasi-1D compressible flow, per unit volume of a duct with area A(x)):

    d(rho)/dt   + 1/A d(rho u A)/dx            = 0
    d(rho u)/dt + 1/A d(rho u^2 A)/dx + dp/dx  = - wall friction
    d(rho E)/dt + 1/A d(rho u H A)/dx          = wall heat
    d(rho Y)/dt + 1/A d(rho u Y A)/dx          = reactions, turbulent mixing
    d(rho k)/dt + 1/A d(rho u k A)/dx          = production - decay   (k: turbulence energy per kg)

Scheme: Godunov type. Extremum-preserving piecewise-parabolic reconstruction with characteristic
tracing (Colella & Woodward 1984; Colella & Sekora 2008) and the HLLC Riemann solver (Toro 1994)
with a general caloric equation of state. One flux evaluation per step, stable to CFL 1.
"""
from math import exp, log, sqrt

import numba as nb
import numpy as np

from .._jit import FAST, INLINE
from .layout import *  # noqa: F401,F403  (column numbers)


@nb.njit(**INLINE)
def coefs(TH):
    """All thermodynamic coefficients as a tuple of scalars, so loops never reload them."""
    a, b, c = TH[0], TH[1], TH[2]
    return (a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7], a[8], a[9], a[10], a[11], a[12],
            b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7], b[8], b[9], b[10], b[11], b[12],
            c[0], c[1], c[2], c[3], c[4], c[5], c[6], c[7], c[8], c[9], c[10], c[11], c[12])


@nb.njit(**INLINE)
def mix(c, y1, y2, hot):
    """cv polynomial, energy offset and gas constant of the local mixture."""
    b0 = (c[6] + y1 * c[19] + y2 * c[32]) if hot else (c[0] + y1 * c[13] + y2 * c[26])
    b1 = (c[7] + y1 * c[20] + y2 * c[33]) if hot else (c[1] + y1 * c[14] + y2 * c[27])
    b2 = (c[8] + y1 * c[21] + y2 * c[34]) if hot else (c[2] + y1 * c[15] + y2 * c[28])
    b3 = (c[9] + y1 * c[22] + y2 * c[35]) if hot else (c[3] + y1 * c[16] + y2 * c[29])
    b4 = (c[10] + y1 * c[23] + y2 * c[36]) if hot else (c[4] + y1 * c[17] + y2 * c[30])
    b5 = (c[11] + y1 * c[24] + y2 * c[37]) if hot else (c[5] + y1 * c[18] + y2 * c[31])
    return b0, b1, b2, b3, b4, b5, c[12] + y1 * c[25] + y2 * c[38]


@nb.njit(**INLINE)
def cv_e(b, T):
    """cv(T) and internal energy e(T); linear extension outside the polynomial range."""
    t = min(max(T, 60.0), 6000.0)
    cv = b[0] + t * (b[1] + t * (b[2] + t * (b[3] + t * b[4])))
    e = (t * (b[0] + t * (b[1] * 0.5 + t * (b[2] * (1 / 3) + t * (b[3] * 0.25 + t * (b[4] * 0.2)))))
         + b[5] + cv * (T - t))
    return cv, e


@nb.njit(**INLINE)
def gas(TH, T, y1, y2):
    """Scalar gas state: (R, cv, e)."""
    b = mix(coefs(TH), y1, y2, T >= 1000.0)
    cv, e = cv_e(b, T)
    return b[6], cv, e


@nb.njit(**FAST)
def temperature(TH, e, y1, y2, T):
    """Invert e(T) by Newton iteration."""
    for _ in range(12):
        _, cv, et = gas(TH, T, y1, y2)
        dT = (e - et) / cv
        T = min(max(T + dT, 0.4 * T), 2.5 * T)
        if abs(dT) < 1e-9 * T:
            break
    return max(T, 60.0)


@nb.njit(**FAST)
def k_prims(n, S, W, TH):
    """Conserved -> primitive. S[TEM] already holds the temperature after the last flux update
    (see k_friction_heat), so a single Newton step brings the error to round-off level."""
    c = coefs(TH)
    rho, mom, ene, r1, r2, tem = S[RHO], S[MOM], S[ENE], S[SP1], S[SP2], S[TEM]
    U, P, C, Y1, Y2 = W[W_U], W[W_P], W[W_C], W[W_Y1], W[W_Y2]
    for i in range(n):
        ri = 1.0 / rho[i]
        u = mom[i] * ri
        y1 = r1[i] * ri
        y2 = r2[i] * ri
        T = tem[i]
        e = ene[i] * ri - 0.5 * u * u
        b = mix(c, y1, y2, T >= 1000.0)
        cv, et = cv_e(b, T)
        icv = 1.0 / cv
        T = max(T + (e - et) * icv, 60.0)
        rt = b[6] * T
        tem[i] = T
        U[i] = u
        Y1[i] = y1
        Y2[i] = y2
        P[i] = rho[i] * rt
        C[i] = sqrt((1.0 + b[6] * icv) * rt)


@nb.njit(**FAST)
def k_flatten(n, W):
    """Colella-Woodward shock flattening: 1 in smooth flow, down to 0 inside strong shocks."""
    P, U, F = W[W_P], W[W_U], W[W_FLAT]
    m = n - 4
    pm2, pm1, pp1, pp2 = P[0:m], P[1:m + 1], P[3:m + 3], P[4:m + 4]
    um1, up1, f = U[1:m + 1], U[3:m + 3], F[2:m + 2]
    for i in range(m):
        d1 = pp1[i] - pm1[i]
        d2 = pp2[i] - pm2[i]
        lo = min(pp1[i], pm1[i])
        z = abs(d1) / (abs(d2) + 1e-3)
        s = 1.0 - max(0.0, min(1.0, 10.0 * (z - 0.75)))
        strong = (abs(d1) > 0.33 * lo) & (um1[i] > up1[i])
        f[i] = s if strong else 1.0


@nb.njit(**FAST)
def k_edges(n, a, F, al, ar):
    """Sixth-order edge values, limited so that smooth peaks survive but new extrema do not form."""
    m = n - 6
    q0, q1, q2, q3 = a[0:m], a[1:m + 1], a[2:m + 2], a[3:m + 3]
    q4, q5, q6 = a[4:m + 4], a[5:m + 5], a[6:m + 6]
    fl, oL, oR = F[3:m + 3], al[3:m + 3], ar[3:m + 3]
    for i in range(m):
        am2 = q1[i]
        am1 = q2[i]
        a0 = q3[i]
        ap1 = q4[i]
        ap2 = q5[i]
        dr = (37 / 60) * (a0 + ap1) - (2 / 15) * (am1 + ap2) + (1 / 60) * (am2 + q6[i]) - a0
        dl = a0 - ((37 / 60) * (am1 + a0) - (2 / 15) * (am2 + ap1) + (1 / 60) * (q0[i] + ap2))
        d2 = 6.0 * (dr - dl)
        dc = am1 - 2.0 * a0 + ap1
        dL = am2 - 2.0 * am1 + a0
        dR = a0 - 2.0 * ap1 + ap2
        s = 1.0 if d2 > 0 else -1.0
        mn = max(min(min(1.25 * s * dL, 1.25 * s * dR), min(1.25 * s * dc, s * d2)), 0.0)
        sc = mn / (abs(d2) + 1e-300)
        ext = (dr * dl <= 0.0) | ((ap1 - a0) * (a0 - am1) <= 0.0)
        dr1 = 2.0 * dl if abs(dr) > 2.0 * abs(dl) else dr
        dl1 = 2.0 * dr if abs(dl) > 2.0 * abs(dr) else dl
        f = fl[i]
        oR[i] = a0 + f * (dr * sc if ext else dr1)
        oL[i] = a0 - f * (dl * sc if ext else dl1)


@nb.njit(**INLINE)
def _para(e, s, d, a6, g):
    """Average of a parabola over the part of the cell that reaches the face; g = +1 / -1 side."""
    return e - g * 0.5 * s * (d - g * (1.0 - (2 / 3) * s) * a6)


@nb.njit(**FAST)
def k_trace(n, dt, S, W, G):
    """Characteristic tracing: time-centred states on both faces of every cell."""
    r, u, p, c = S[RHO], W[W_U], W[W_P], W[W_C]
    rl, rr, ul, ur, pl, pr = (W[W_EDGE], W[W_EDGE + 1], W[W_EDGE + 2], W[W_EDGE + 3],
                              W[W_EDGE + 4], W[W_EDGE + 5])
    LR, LU, LP, RR, RU, RP = W[W_L], W[W_L + 1], W[W_L + 2], W[W_R], W[W_R + 1], W[W_R + 2]
    idx, dl = G[G_IDX], G[G_DL]
    for i in range(n):
        cc = c[i]
        uu = u[i]
        rh = r[i]
        pp = p[i]
        nu = dt * idx[i]
        c2 = cc * cc
        ic2 = 1.0 / c2
        rc = rh * cc
        cr = cc / rh
        dar = rr[i] - rl[i]
        a6r = 6.0 * rh - 3.0 * (rr[i] + rl[i])
        dau = ur[i] - ul[i]
        a6u = 6.0 * uu - 3.0 * (ur[i] + ul[i])
        dap = pr[i] - pl[i]
        a6p = 6.0 * pp - 3.0 * (pr[i] + pl[i])
        lp = (uu + cc) * nu
        l0 = uu * nu
        lm = (uu - cc) * nu
        ga = 0.5 * dt * uu * dl[i]  # duct taper compresses / expands the gas during the half step
        # right face: only right-running waves reach it
        s = max(lp, 0.0)
        xr = _para(rr[i], s, dar, a6r, 1.0)
        xu = _para(ur[i], s, dau, a6u, 1.0)
        xp = _para(pr[i], s, dap, a6p, 1.0)
        s = max(l0, 0.0)
        w0 = (xr - _para(rr[i], s, dar, a6r, 1.0)) - (xp - _para(pr[i], s, dap, a6p, 1.0)) * ic2
        w0 = w0 if l0 > 0.0 else 0.0
        s = max(lm, 0.0)
        wm = 0.5 * ic2 * ((xp - _para(pr[i], s, dap, a6p, 1.0))
                          - rc * (xu - _para(ur[i], s, dau, a6u, 1.0)))
        wm = wm if lm > 0.0 else 0.0
        fr = xr - wm - w0 - rh * ga
        fp = xp - c2 * wm - rh * c2 * ga
        ok = (fr > 0.1 * rh) & (fp > 0.1 * pp)  # fall back to the cell mean near a vacuum
        LR[i] = fr if ok else rh
        LP[i] = fp if ok else pp
        LU[i] = (xu + cr * wm) if ok else uu
        # left face: only left-running waves reach it
        s = max(-lm, 0.0)
        xr = _para(rl[i], s, dar, a6r, -1.0)
        xu = _para(ul[i], s, dau, a6u, -1.0)
        xp = _para(pl[i], s, dap, a6p, -1.0)
        s = max(-l0, 0.0)
        w0 = (xr - _para(rl[i], s, dar, a6r, -1.0)) - (xp - _para(pl[i], s, dap, a6p, -1.0)) * ic2
        w0 = w0 if l0 < 0.0 else 0.0
        s = max(-lp, 0.0)
        wp = 0.5 * ic2 * ((xp - _para(pl[i], s, dap, a6p, -1.0))
                          + rc * (xu - _para(ul[i], s, dau, a6u, -1.0)))
        wp = wp if lp < 0.0 else 0.0
        fr = xr - wp - w0 - rh * ga
        fp = xp - c2 * wp - rh * c2 * ga
        ok = (fr > 0.1 * rh) & (fp > 0.1 * pp)
        RR[i] = fr if ok else rh
        RP[i] = fp if ok else pp
        RU[i] = (xu - cr * wp) if ok else uu


@nb.njit(**FAST)
def k_trace_scalar(n, dt, u, idx, a, al, ar, L, R):
    for i in range(n):
        s = u[i] * dt * idx[i]
        d = ar[i] - al[i]
        a6 = 6.0 * a[i] - 3.0 * (al[i] + ar[i])
        L[i] = _para(ar[i], max(s, 0.0), d, a6, 1.0)
        R[i] = _para(al[i], max(-s, 0.0), d, a6, -1.0)


@nb.njit(**FAST)
def k_hllc(n, W, G, TH):
    """HLLC flux through face i (between cells i-1 and i) for i = 1 .. n-1.

    Returns the largest wave speed / cell size, so the caller can verify the time step.
    """
    c = coefs(TH)
    m = n - 1
    Lr, Lu, Lp, L1, L2 = (W[W_L][:m], W[W_L + 1][:m], W[W_L + 2][:m], W[W_L + 3][:m], W[W_L + 4][:m])
    Rr, Ru, Rp, R1, R2 = (W[W_R][1:n], W[W_R + 1][1:n], W[W_R + 2][1:n], W[W_R + 3][1:n], W[W_R + 4][1:n])
    Cl, Cr = W[W_C][:m], W[W_C][1:n]
    F0, F1, F2, F3, F4, PS = (W[W_F][1:n], W[W_F + 1][1:n], W[W_F + 2][1:n], W[W_F + 3][1:n],
                              W[W_F + 4][1:n], W[W_PS][1:n])
    idx, i0, i1, RT = G[G_IDX][1:n], G[G_IV][:m], G[G_IV][1:n], W[W_RATE][1:n]
    for i in range(m):
        rl = Lr[i]
        ul = Lu[i]
        pl = Lp[i]
        rr = Rr[i]
        ur = Ru[i]
        pr = Rp[i]
        cl = Cl[i]
        cr = Cr[i]
        # Shock speeds from a pressure estimate: c sqrt(1 + x), x = 0.87 (pm/p - 1). The square
        # root is replaced by (1 + x + x^2/8)/(1 + x/2), which is never smaller than it.
        pm = 0.5 * (pl + pr) - 0.125 * (ur - ul) * (rl + rr) * (cl + cr)
        ql = 0.87 * max(pm - pl, 0.0)
        qr = 0.87 * max(pm - pr, 0.0)
        dl = pl * (pl + 0.5 * ql)
        dr = pr * (pr + 0.5 * qr)
        iv = 1.0 / (dl * dr)
        sl = ul - cl * (pl * (pl + ql) + 0.125 * ql * ql) * dr * iv
        sr = ur + cr * (pr * (pr + qr) + 0.125 * qr * qr) * dl * iv
        ml = rl * (sl - ul)
        mr = rr * (sr - ur)
        ss = (pr - pl + ml * ul - mr * ur) / (ml - mr)
        ps = 0.5 * (pl + pr + ml * (ss - ul) + mr * (ss - ur))
        y1l = L1[i]
        y2l = L2[i]
        y1r = R1[i]
        y2r = R2[i]
        left = ss >= 0.0
        r = rl if left else rr
        u = ul if left else ur
        p = pl if left else pr
        s = sl if left else sr
        # arithmetic blend: a plain select would let LLVM merge the loads and lose vectorisation
        wl = 1.0 if left else 0.0
        y1 = wl * y1l + (1.0 - wl) * y1r
        y2 = wl * y2l + (1.0 - wl) * y2r
        rR = r * (c[12] + y1 * c[25] + y2 * c[38])
        a1 = s - u
        a2 = s - ss
        iv = 1.0 / (a1 * a2 * rR)
        T = p * a1 * a2 * iv
        b = mix(c, y1, y2, T >= 1000.0)
        cv, e = cv_e(b, T)
        en = r * (e + 0.5 * u * u)
        q = s if left else -s  # >= 0 when the whole fan has been swept past the face
        ia2 = a1 * rR * iv
        f = a1 * ia2
        es = (a1 * en + ps * ss - p * u) * ia2
        v = u if q >= 0.0 else ss
        d = r if q >= 0.0 else r * f
        E = en if q >= 0.0 else es
        P = p if q >= 0.0 else ps
        fm = d * v
        F0[i] = fm
        F1[i] = fm * v + P
        F2[i] = (E + P) * v
        F3[i] = fm * y1
        F4[i] = fm * y2
        PS[i] = P
        RT[i] = max(-sl, sr) * idx[i]
    rate = 0.0
    for i in range(m):
        w = RT[i] if i0[i] + i1[i] > 0.0 else 0.0  # ignore the gaps between pipes
        if w > rate:
            rate = w
    return rate


@nb.njit(**FAST)
def k_mixing(n, S, W, G, TH):
    """Axial turbulent mixing (Taylor dispersion): smears composition and temperature fronts the
    way pipe turbulence does. Adds to the fluxes computed by k_hllc."""
    c = coefs(TH)
    m = n - 1
    r0, r1, T0, T1 = S[RHO][:m], S[RHO][1:n], S[TEM][:m], S[TEM][1:n]
    a0, a1, b0, b1 = W[W_Y1][:m], W[W_Y1][1:n], W[W_Y2][:m], W[W_Y2][1:n]
    D0, D1, idx = G[G_DISP][:m], G[G_DISP][1:n], G[G_IDX][1:n]
    F2, F3, F4 = W[W_F + 2][1:n], W[W_F + 3][1:n], W[W_F + 4][1:n]
    for i in range(m):
        g = -0.25 * (r0[i] + r1[i]) * (D0[i] + D1[i]) * idx[i]
        j1 = g * (a1[i] - a0[i])
        j2 = g * (b1[i] - b0[i])
        T = 0.5 * (T0[i] + T1[i])
        y1 = 0.5 * (a0[i] + a1[i])
        y2 = 0.5 * (b0[i] + b1[i])
        hot = T >= 1000.0
        b = mix(c, y1, y2, hot)
        cv, _ = cv_e(b, T)
        z = mix(c, 0.0, 0.0, hot)
        e0 = cv_e(z, T)[1]
        o1 = mix(c, 1.0, 0.0, hot)
        e1 = cv_e(o1, T)[1]
        o2 = mix(c, 0.0, 1.0, hot)
        e2 = cv_e(o2, T)[1]
        F2[i] += (g * (cv + b[6]) * (T1[i] - T0[i]) + j1 * (e1 - e0 + (o1[6] - z[6]) * T)
                  + j2 * (e2 - e0 + (o2[6] - z[6]) * T))
        F3[i] += j1
        F4[i] += j2


@nb.njit(**FAST)
def k_turbulent_flux(n, S, W):
    """Turbulence energy drifts with the flow (first-order upwind: it need not be sharp)."""
    m = n - 1
    F0, F5 = W[W_F][1:n], W[W_F + 5][1:n]
    r0, r1, k0, k1 = S[RHO][:m], S[RHO][1:n], S[TKE][:m], S[TKE][1:n]
    for i in range(m):
        w = 1.0 if F0[i] > 0.0 else 0.0
        F5[i] = F0[i] * (w * k0[i] / r0[i] + (1.0 - w) * k1[i] / r1[i])


@nb.njit(**FAST)
def k_turbulent_source(n, dt, S, G):
    """Friction and bends feed the turbulence, eddies of the pipe's size drain it."""
    rho, mom, tke, PK, KD = S[RHO], S[MOM], S[TKE], G[G_PK], G[G_KD]
    for i in range(n):
        ri = 1.0 / rho[i]
        u = abs(mom[i]) * ri
        k = max(tke[i] * ri, 0.0)
        tke[i] = rho[i] * (k + dt * PK[i] * u * u * u) / (1.0 + dt * KD[i] * sqrt(k))


@nb.njit(**FAST)
def k_stress(n, dt, S, W, G, rnd, scale):
    """Turbulent eddies push and pull at the gas column at random: the noise of pipe flow.

    The part of the Reynolds stress that is even over the cross-section is a random process with the
    size of rho k and the life of an eddy, 0.3 D / (u + 2 sqrt(k)). It enters the momentum flux through
    each face, so it radiates sound exactly as Lighthill's stress does, and only where it changes.
    """
    m = n - 1
    r0, r1, m0, m1, k0, k1 = S[RHO][:m], S[RHO][1:n], S[MOM][:m], S[MOM][1:n], S[TKE][:m], S[TKE][1:n]
    d0, d1, i0, i1 = G[G_KD][:m], G[G_KD][1:n], G[G_IV][:m], G[G_IV][1:n]
    F1, OU, R = W[W_F + 1][1:n], W[W_OU][1:n], rnd[1:n]
    for i in range(m):
        q = (R[i] * np.int64(1664525) + np.int64(1013904223)) & np.int64(0xFFFFFFFF)
        R[i] = q
        xi = (q * (1.0 / 4294967296.0) - 0.5) * 3.4641016151377544  # even distribution of unit variance
        rm = r0[i] + r1[i]
        km = max(k0[i] + k1[i], 0.0)
        r = dt * (abs(m0[i] + m1[i]) / rm + 2.0 * sqrt(km / rm)) * (d0[i] + d1[i]) * 0.71
        a = 1.0 / (1.0 + r)
        ou = a * OU[i] + sqrt(1.0 - a * a) * xi
        OU[i] = ou
        w = 1.0 if (i0[i] > 0.0) & (i1[i] > 0.0) else 0.0
        F1[i] += scale * w * 0.5 * km * ou


@nb.njit(**FAST)
def k_update(n, dt, S, W, G):
    """Finite-volume update of mass, momentum (with the wall reaction in tapers) and energy."""
    m = n - 1
    rho, mom, ene = S[RHO], S[MOM], S[ENE]
    F0, F1, F2 = W[W_F], W[W_F + 1], W[W_F + 2]
    f0, f1, f2, p0 = F0[:m], F1[:m], F2[:m], W[W_PS][:m]
    g0, g1, g2, p1 = F0[1:n], F1[1:n], F2[1:n], W[W_PS][1:n]
    a0, a1, IV, DA = G[G_AF][:m], G[G_AF][1:n], G[G_IV], G[G_DA]
    for i in range(m):
        k = dt * IV[i]
        rho[i] -= k * (a1[i] * g0[i] - a0[i] * f0[i])
        mom[i] -= k * (a1[i] * g1[i] - a0[i] * f1[i]) - dt * DA[i] * 0.5 * (p0[i] + p1[i])
        ene[i] -= k * (a1[i] * g2[i] - a0[i] * f2[i])


@nb.njit(**FAST)
def k_update_scalar(n, dt, U, F, G):
    m = n - 1
    f, g, a0, a1, IV = F[:m], F[1:n], G[G_AF][:m], G[G_AF][1:n], G[G_IV]
    for i in range(m):
        U[i] -= dt * IV[i] * (a1[i] * g[i] - a0[i] * f[i])


@nb.njit(**FAST)
def k_friction_heat(n, dt, S, W, G, TH):
    """Quasi-steady wall friction and heat transfer (semi-implicit, so never unstable)."""
    c = coefs(TH)
    rho, mom, ene, tem, r1, r2 = S[RHO], S[MOM], S[ENE], S[TEM], S[SP1], S[SP2]
    RCP = W[W_RCP]
    FA, FB, HC, TW, RES = G[G_FA], G[G_FB], G[G_HC], G[G_TW], G[G_RES]
    for i in range(n):
        ri = 1.0 / rho[i]
        T = tem[i]
        b = mix(c, r1[i] * ri, r2[i] * ri, T >= 1000.0)
        cv, e = cv_e(b, T)
        d1 = 1.0 + dt * (FA[i] + (RES[i] + FB[i] * abs(mom[i])) * ri)
        rcv = rho[i] * cv
        d2 = rcv + dt * HC[i]
        iv = 1.0 / (d1 * d2 * rcv)
        mom[i] *= d2 * rcv * iv
        # temperature after the flux update, then the wall heat implicitly
        T += (ene[i] - rho[i] * e - 0.5 * mom[i] * mom[i] * ri) * d1 * d2 * iv
        dE = dt * HC[i] * (TW[i] - T) * rcv * rcv * d1 * iv
        ene[i] += dE
        tem[i] = T
        RCP[i] = rcv + rho[i] * b[6]


# Relaxation modes z' = r (u - z) are advanced with the (0,2) Pade form of exp(-x): second-order
# accurate for slow modes, free of ringing for modes much faster than the time step (narrow
# channels such as catalyst cells), where it reduces to the correct added-mass limit.
@nb.njit(**FAST)
def k_memory_u(n, dt, mom, rho, za, zb, rate, aa, ga, ab, gb):
    """Two relaxation modes of the unsteady wall shear (acoustic boundary layer)."""
    for i in range(n):
        r = dt * rate[i]
        xa = aa * r
        xb = ab * r
        na = 1.0 + 0.5 * xa
        nb_ = 1.0 + 0.5 * xb
        ea = 1.0 + xa * na
        eb = 1.0 + xb * nb_
        iv = 1.0 / (ea * eb * rho[i])
        u = mom[i] * iv * ea * eb
        da = (u - za[i]) * na * iv * eb * rho[i]
        db = (u - zb[i]) * nb_ * iv * ea * rho[i]
        mom[i] -= r * rho[i] * (ga * da + gb * db)
        za[i] += xa * da
        zb[i] += xb * db


@nb.njit(**FAST)
def k_memory_t(n, dt, ene, rcp, tem, za, zb, rate, aa, ga, ab, gb):
    """Two relaxation modes of the unsteady wall heat flux (rcp = rho cp)."""
    for i in range(n):
        r = dt * rate[i]
        xa = aa * r
        xb = ab * r
        na = 1.0 + 0.5 * xa
        nb_ = 1.0 + 0.5 * xb
        ea = 1.0 + xa * na
        eb = 1.0 + xb * nb_
        iv = 1.0 / (ea * eb)
        da = (tem[i] - za[i]) * na * iv * eb
        db = (tem[i] - zb[i]) * nb_ * iv * ea
        ene[i] -= r * rcp[i] * (ga * da + gb * db)
        za[i] += xa * da
        zb[i] += xb * db


@nb.njit(**FAST)
def k_coefficients(n, S, G, TH, weight):
    """Slowly varying wall coefficients (friction factor, heat transfer, boundary-layer rates).

    Friction: laminar Hagen-Poiseuille below Re 2300, Haaland above, blended in between.
    Heat: Chilton-Colburn analogy, i.e. the same turbulence carries momentum and heat.
    """
    for i in range(n):
        if G[G_IV, i] <= 0.0:
            continue
        rho = S[RHO, i]
        ri = 1.0 / rho
        u = S[MOM, i] * ri
        T = S[TEM, i]
        y1, y2 = S[SP1, i] * ri, S[SP2, i] * ri
        G[G_U2, i] += weight * (u * u - G[G_U2, i])
        G[G_K2, i] += weight * (max(S[TKE, i], 0.0) * ri - G[G_K2, i])
        ur = sqrt(G[G_U2, i])
        R, cv, _ = gas(TH, T, y1, y2)
        cp = cv + R
        mu = ((TH[0, 13] + y1 * TH[1, 13] + y2 * TH[2, 13])
              * exp((TH[0, 14] + y1 * TH[1, 14] + y2 * TH[2, 14]) * log(T / 300.0)))
        pr = TH[0, 15] + y1 * TH[1, 15] + y2 * TH[2, 15]
        D = G[G_DH, i]
        nu = mu * ri
        re = rho * ur * D / mu
        shape = G[G_SHAPE, i]
        lam = 1.0 / (1.0 + exp((re - 2700.0) / 250.0)) if re < 8000.0 else 0.0
        rt = max(re, 3000.0)
        x = -1.8 * log(exp(1.11 * log(G[G_RGH, i] / 3.7 + 1e-12)) + 6.9 / rt) / 2.302585093
        ft = 1.0 / (x * x)
        G[G_FA, i] = lam * 32.0 * shape * nu / (D * D) * G[G_FM, i]
        G[G_FB, i] = (1.0 - lam) * ft / (2.0 * D) * G[G_FM, i] + 0.5 * G[G_KB, i]
        h_lam = 3.66 * mu * cp / (pr * D)
        # turbulence beyond what the pipe itself would make (behind valves, bends) scrubs the wall too
        extra = max(G[G_K2, i] - 3.0 * 0.125 * ft * ur * ur, 0.0)
        h_tur = 0.125 * ft * rho * sqrt(ur * ur + 5.0 * extra) * cp * exp(-0.6667 * log(pr))
        h = lam * h_lam + (1.0 - lam) * max(h_tur, h_lam)
        G[G_HC, i] = h * G[G_HM, i] * 4.0 / D
        # 15 % of the friction power reaches the large eddies: gives k = 3 u*^2 in a long pipe
        G[G_PK, i] = 0.15 * (1.0 - lam) * ft / (2.0 * D) * G[G_FM, i] + 0.5 * G[G_KB, i]
        G[G_KD, i] = 2.35 / D
        a2 = 0.25 * D * D
        G[G_VR, i] = nu / a2 * G[G_AC, i]
        G[G_KR, i] = nu / (pr * a2) * G[G_AC, i]
        # Taylor (1954): D = 10.1 a u*, u* = U sqrt(f/8); capped for the explicit update
        disp = (1.0 - lam) * 10.1 * 0.5 * D * ur * sqrt(0.125 * ft) + nu
        G[G_DISP, i] = min(disp, 2000.0 / G[G_IDX, i] ** 2)


@nb.njit(**FAST)
def k_coldest(n, S, IV):
    T, lo = S[TEM], 1e9
    for i in range(n):
        t = T[i] if IV[i] > 0.0 else 1e9  # not the padding between pipes
        if t < lo:
            lo = t
    return lo


@nb.njit(**FAST)
def k_react(cells, dt, S, afr, y_o2, m_fuel):
    """Finite-rate oxidation of leftover fuel (Westbrook & Dryer one-step rate for C8 fuels).

    Burning only relabels mass, the formation energies do the rest. This is what lights off
    unburned mixture in a hot exhaust: overrun pops and rev-limiter bangs.
    """
    for k in range(len(cells)):
        i = cells[k]
        if i < 0:  # catalyst (stored as -1 - cell): lights off near 520 K, then burns what is left in a few ms
            i = -1 - i
            T, rf = S[TEM, i], S[SP2, i]
            ro = (S[RHO, i] - S[SP1, i] - rf) * y_o2
            if T > 450.0 and rf > 1e-7 and ro > 0.0:
                dr = min(rf * (1.0 - exp(-dt / 3e-3 / (1.0 + exp((520.0 - T) / 20.0)))), 0.3 * ro / y_o2 / afr)
                S[SP2, i] -= dr
                S[SP1, i] += dr * (1.0 + afr)
            continue
        T = S[TEM, i]
        if T < 750.0:
            continue
        rf = S[SP2, i]
        if rf < 1e-6:
            continue
        ro = (S[RHO, i] - S[SP1, i] - rf) * y_o2
        if ro <= 1e-6:
            continue
        cf = rf / m_fuel * 1e-6  # mol/cm3
        co = ro / 0.032 * 1e-6
        w = 4.6e11 * exp(-15098.0 / T + 0.25 * log(cf) + 1.5 * log(co))  # mol/cm3/s
        dr = min(w * 1e6 * m_fuel * dt, 0.3 * rf, 0.3 * ro / y_o2 / afr)
        S[SP2, i] -= dr
        S[SP1, i] += dr * (1.0 + afr)
