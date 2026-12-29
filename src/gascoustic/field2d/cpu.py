"""2D compressible flow on the CPU: dimensionally split PPM + HLLC in single precision, all cores.

Unknowns are deviations from the ambient state (rho', two momenta, p', density of the source gas), so
quiet sound keeps full precision next to an atmosphere of pressure, even with 32-bit numbers. The GPU
version runs the same scheme. Sweeps alternate x-y, y-x (Strang), which is second-order accurate and
needs one flux per direction.

* Pressure instead of energy: each cell balances energy with its own heat capacity ratio, held for one
  sweep and corrected to the mean of before and after ("double flux", Abgrall & Karni 2001). A border
  between hot and cold gas, or air and helium, then drifts along without making any sound of its own;
  with one total energy per cell it would hiss. Energy is conserved to the accuracy of the time step.
* Walls may cut cells anywhere. The gas presses against the wall state found from its velocity normal
  to the wall; faces partly shaded by the wall pass a blended flux, which keeps tiny cells stable at
  the full time step (Klein, Bates & Nikiforakis 2009). Mass is conserved to rounding.
* Friction, heat conduction, mixing and the turbulence model run in a pass of their own every few
  steps, because they are much slower than sound.
"""
from __future__ import annotations

from math import sqrt

import numba as nb
import numpy as np

from .._jit import ALLOC as FAST, ALLOC_INLINE as INLINE, STRICT
from . import gases as G
from .geometry import Cells as K

NG = 3
PAR = {**FAST, "parallel": True}
WALL, OPEN, AXIS = 0, 1, 2
F = np.float32
ZERO, ONE, TWO, THREE, SIX, HALF, FIFTH, EIGHTH, TWELFTH = F(0), F(1), F(2), F(3), F(6), F(0.5), F(0.2), F(0.125), F(1 / 12)
TWOTHIRDS, LIM, TINY, TENTH, TEN, THIRD, FLAT0, MILLI = F(2 / 3), F(1.25), F(1e-30), F(0.1), F(10), F(0.33), F(0.75), F(1e-3)
AXL, IV, WXL, NX, SRC, UX, UY = K.AXL, K.IV, K.WXL, K.NX, K.SRC, K.UX, K.UY
CX, CY, TW, BX, NB = K.CX, K.CY, K.TW, K.BX, K.NB
AROUND = np.array(K.AROUND, np.int32)
# Columns of the wall states. Density, velocity, p' and share right at the wall; pressure lever in x and y;
# changes of density, velocity and p' along the wall per cell
LEVER, SLOPE, WCOLS = 5, 7, 11
QUARTER, THREEQ, PRT = F(0.25), F(0.75), F(0.85)  # the last one: turbulent Prandtl number
NOTHING = F(1e-25)
EVERY = 4  # steps of sound between two steps of diffusion
# rows of the working lines
E0, FLT, CS, GEO, GM, FX, LS, RS, ROWS = 5, 15, 16, 17, 18, 20, 28, 34, 40


@nb.njit(**INLINE)
def _limit(d0, d1, d2, d3, flat):
    """Fourth-order edge values with the extremum-preserving PPM limiter: (right-a, a-left), from the
    four differences between five neighbouring cells."""
    dr = (SIX * d2 + d1 - d3) * TWELFTH
    dl = (SIX * d1 + d2 - d0) * TWELFTH
    e2 = SIX * (dr - dl)
    s = ONE if e2 > ZERO else -ONE
    t = LIM * s
    mn = max(min(min(t * (d1 - d0), t * (d3 - d2)), min(t * (d2 - d1), s * e2)), ZERO)
    sc = mn / (abs(e2) + TINY)
    ext = (dr * dl <= ZERO) | (d2 * d1 <= ZERO)
    r1 = TWO * dl if abs(dr) > TWO * abs(dl) else dr
    l1 = TWO * dr if abs(dl) > TWO * abs(dr) else dl
    return flat * (dr * sc if ext else r1), flat * (dl * sc if ext else l1)


@nb.njit(**FAST)
def _edges(n, a, fl, R, Lf):
    m = n - 4
    q0, q1, q2, q3, q4 = a[0:m], a[1:m + 1], a[2:m + 2], a[3:m + 3], a[4:m + 4]
    f, r, l = fl[2:m + 2], R[2:m + 2], Lf[2:m + 2]
    for i in range(m):
        r[i], l[i] = _limit(q1[i] - q0[i], q2[i] - q1[i], q3[i] - q2[i], q4[i] - q3[i], f[i])


@nb.njit(**INLINE)
def _strip(a, dr, dl, s, side):
    """Parabola averaged over the strip next to a face that a wave crosses in one step (s = |v| dt/dx);
    side: +1 for the right face, -1 for the left one."""
    edge = a + HALF * ((dr - dl) + side * (dr + dl))
    return edge - side * HALF * s * ((dr + dl) - side * (ONE - TWOTHIRDS * s) * THREE * (dl - dr))


@nb.njit(**INLINE)
def _poly(z, g, k):
    return g[k] + z * (g[k + 1] + z * (g[k + 2] + z * (g[k + 3] + z * (g[k + 4] + z * g[k + 5]))))


@nb.njit(**INLINE)
def _gm1(th, y, g, two):
    """gamma - 1 from th = p / rho and the share of the second gas."""
    if two:
        rm = g[G.R1] + y * g[G.DR]
        t = th / rm
        x1, x2 = t * g[G.S1], t * g[G.S2]
        c1, c2 = _poly(x1 / (ONE + x1), g, G.A1), _poly(x2 / (ONE + x2), g, G.A2)
        return rm / (c1 + (c2 - c1) * y)
    x = th * (g[G.S1] / g[G.R1])
    return g[G.R1] / _poly(x / (ONE + x), g, G.A1)


@nb.njit(**FAST)
def _sound(n, w, g):
    """Speed of sound and gamma - 1 along a line; returns the fastest wave."""
    R, U, P, Y, C, H = w[0], w[1], w[3], w[4], w[CS], w[GM]
    p0, r0 = g[G.P0], g[G.RHO0]
    if g[G.TWO] > ZERO:
        for i in range(n):
            th = (p0 + P[i]) / (r0 + R[i])
            H[i] = _gm1(th, Y[i], g, True)
            C[i] = sqrt((ONE + H[i]) * th)
    else:
        for i in range(n):
            th = (p0 + P[i]) / (r0 + R[i])
            H[i] = _gm1(th, ZERO, g, False)
            C[i] = sqrt((ONE + H[i]) * th)
    top = ZERO
    for i in range(n):
        s = abs(U[i]) + C[i]
        if s > top:
            top = s
    return top


@nb.njit(**FAST)
def _trace(n, k, r0, p0, geo, w, out, side):
    """Time-centred state of every cell at its right (side = 1) or left face (-1), from the waves that
    reach this face during the step."""
    R, U, V, P, Y, C = w[0], w[1], w[2], w[3], w[4], w[CS]
    e0, e1, e2, e3, e4, e5, e6, e7, e8, e9 = w[5], w[6], w[7], w[8], w[9], w[10], w[11], w[12], w[13], w[14]
    oR, oU, oV, oP, oY = out[0], out[1], out[2], out[3], out[4]
    for i in range(n):
        rh, u, c = r0 + R[i], U[i], C[i]
        c2 = c * c
        ic2 = ONE / c2
        v = side * u  # speed towards the face
        s, s0, sm = max((v + c) * k, ZERO), max(v * k, ZERO), max((v - c) * k, ZERO)
        xr, xu, xp = _strip(R[i], e0[i], e1[i], s, side), _strip(u, e2[i], e3[i], s, side), _strip(P[i], e6[i], e7[i], s, side)
        w0 = (xr - _strip(R[i], e0[i], e1[i], s0, side)) - (xp - _strip(P[i], e6[i], e7[i], s0, side)) * ic2
        w0 = w0 * (ONE if v > ZERO else ZERO)
        wm = HALF * ic2 * ((xp - _strip(P[i], e6[i], e7[i], sm, side)) - side * rh * c * (xu - _strip(u, e2[i], e3[i], sm, side)))
        wm = wm * (ONE if v > c else ZERO)
        g = HALF * geo[i] * u * rh
        fr = xr - wm - w0 - g
        fp = xp - (wm + g) * c2
        ok = (ONE if r0 + fr > TENTH * rh else ZERO) * (ONE if p0 + fp > TENTH * (p0 + P[i]) else ZERO)
        oR[i] = R[i] + ok * (fr - R[i])  # products instead of branches keep the loop vectorised
        oP[i] = P[i] + ok * (fp - P[i])
        oU[i] = u + ok * (xu + side * c * wm / rh - u)
        oV[i] = _strip(V[i], e4[i], e5[i], s0, side)
        oY[i] = _strip(Y[i], e8[i], e9[i], s0, side)


@nb.njit(**FAST)
def _hllc(n, q, r0, p0, w, L, Q, X):
    """Fluxes between cells i-1 and i, stored at i: mass, normal and tangential momentum, second gas,
    face pressure, and the two halves of the energy flux: pressure carried along (times 1/(gamma-1) of
    the receiving cell) and everything else (kinetic energy and work)."""
    m = n - 1
    Lr, Lu, Lv, Lp, Ly = L[0][:m], L[1][:m], L[2][:m], L[3][:m], L[4][:m]
    Rr, Ru, Rv, Rp, Ry = Q[0][1:n], Q[1][1:n], Q[2][1:n], Q[3][1:n], Q[4][1:n]
    C0, C1 = w[CS][:m], w[CS][1:n]
    F0, F1, F2, F3, F4, FA, FB = X[0][1:n], X[1][1:n], X[2][1:n], X[3][1:n], X[4][1:n], X[5][1:n], X[6][1:n]
    for i in range(m):
        rl, ul, pl, rr, ur, pr = r0 + Lr[i], Lu[i], Lp[i], r0 + Rr[i], Ru[i], Rp[i]
        cl, cr = C0[i], C1[i]
        pm = HALF * (pl + pr) - EIGHTH * (ur - ul) * (rl + rr) * (cl + cr)
        sl = ul - cl * sqrt(ONE + q * max(pm - pl, ZERO) / (p0 + pl))
        sr = ur + cr * sqrt(ONE + q * max(pm - pr, ZERO) / (p0 + pr))
        ml, mr = rl * (sl - ul), rr * (sr - ur)
        ss = (pr - pl + ml * ul - mr * ur) / (ml - mr)
        ps = HALF * (pl + pr + ml * (ss - ul) + mr * (ss - ur))
        left = ss >= ZERO
        z = ONE if left else ZERO  # arithmetic blend keeps the loop vectorised
        d, u, p, s = rl if left else rr, ul if left else ur, pl if left else pr, sl if left else sr
        v, y = z * Lv[i] + (ONE - z) * Rv[i], z * Ly[i] + (ONE - z) * Ry[i]
        out = (s if left else -s) >= ZERO  # the whole wave fan has passed the face
        a = ONE / (s - ss)
        un, pf = u if out else ss, p if out else ps
        h = ONE if out else (s - u) * a
        fv = un * h
        fm = d * fv
        ke = HALF * d * (u * u + v * v)
        F0[i] = fm
        F1[i] = fm * un + pf
        F2[i] = fm * v
        F3[i] = fm * y
        F4[i] = pf
        FA[i] = fv * (p0 + p)
        FB[i] = un * (h * (ke + p0 + pf) + (pf - p) * u * a * (ZERO if out else ONE))


@nb.njit(**FAST)
def _line(n, k, w, g, geo):
    """One line of n cells, ghosts included. Fluxes land in w[FX:FX+7]; returns the fastest wave."""
    p0, r0 = g[G.P0], g[G.RHO0]
    U, P, fl = w[1], w[3], w[FLT]
    top = _sound(n, w, g)
    fl[:n] = ONE
    m = n - 4
    pa, pb, pc, pd, ua, ub, ff = P[0:m], P[1:m + 1], P[3:m + 3], P[4:m + 4], U[1:m + 1], U[3:m + 3], fl[2:m + 2]
    for i in range(m):  # flatten inside strong shocks
        d1 = pc[i] - pb[i]
        z = ONE - max(ZERO, min(ONE, TEN * (abs(d1) / (abs(pd[i] - pa[i]) + MILLI) - FLAT0)))
        ff[i] = z if (abs(d1) > THIRD * (p0 + min(pc[i], pb[i]))) & (ua[i] > ub[i]) else ONE
    for v in range(5):
        _edges(n, w[v], fl, w[E0 + 2 * v], w[E0 + 1 + 2 * v])
    _trace(n, k, r0, p0, geo, w, w[LS:LS + 5], ONE)
    _trace(n, k, r0, p0, geo, w, w[RS:RS + 5], -ONE)
    _hllc(n, g[G.Q0], r0, p0, w, w[LS:LS + 5], w[RS:RS + 5], w[FX:FX + 7])
    return top


@nb.njit(**FAST)
def _sweep_rows(U, kind, stop, cut, busy, table, wall, src, a, b, d, k, g, lo, hi, rf, axi, work, speed, tid):
    """Advance rows a..b by one 1D step along the row. U: [5, rows, cells] = rho', m_n, m_t, p', rho Y."""
    nx = U.shape[2]
    w = work[tid]
    geo = w[GEO]
    p0, r0 = g[G.P0], g[G.RHO0]
    two = g[G.TWO] > ZERO
    top = ZERO
    for j in range(a, b):
        i = 0
        while i < nx:
            if kind[j, i] == 1:
                i += 1
                continue
            i0 = i
            while not stop[j, i]:
                i += 1
            i += 1
            n = i - i0  # an unbroken run of gas between two walls (or domain borders)
            N = n + 2 * NG
            _load(U, kind, src, j, i0, n, r0, w)
            if axi:
                for q in range(n):
                    geo[NG + q] = TWO * k / (rf[i0 + q] + rf[i0 + q + 1])
            else:
                geo[:N] = ZERO
            left = lo if i0 == 0 else WALL
            right = hi if i0 + n == nx else WALL
            for side in range(2):  # mirror images behind walls, copies beyond open borders
                bc, first, step = (left, NG, 1) if side == 0 else (right, NG + n - 1, -1)
                e = i0 if side == 0 else i0 + n - 1
                c = cut[j, e] if busy[j] and 0 < e < nx - 1 else -1  # borders of the field are straight
                nn, nt = (table[c, UX + d], table[c, UY - d]) if c >= 0 else (ONE, ZERO)
                for h in range(NG):
                    q, t = first + step * (min(h, n - 1) if bc != OPEN else 0), first - step * (h + 1)
                    if c >= 0 and bc != OPEN:  # a slanted wall: the mirror image lies beside this row
                        _mirror(w, first, t, wall, table, c, d, HALF - F(step * (h + 1)), r0, p0)
                    else:
                        for v in range(5):
                            w[v, t] = w[v, q]
                    if bc != OPEN:
                        un = TWO * (w[1, t] * nn + w[2, t] * nt)
                        w[1, t] -= un * nn
                        w[2, t] -= un * nt
                    geo[t] = ZERO
            s = _line(N, k, w, g, geo)
            top = max(top, s)
            for side in range(2):  # an aligned wall reflects exactly: nothing passes but pressure
                if (left if side == 0 else right) != OPEN:
                    f = NG if side == 0 else NG + n
                    w[FX, f] = w[FX + 2, f] = w[FX + 3, f] = w[FX + 5, f] = w[FX + 6, f] = ZERO
                    w[FX + 1, f] = w[FX + 4, f]
            if busy[j]:
                _update_cut(U, cut, table, wall, j, i0, n, d, k, r0, p0, g, two, rf, axi, w)
            elif axi:
                _update_ring(U, j, i0, 0, n, k, r0, p0, g, two, w, rf)
            else:
                _update(U, j, i0, 0, n, k, r0, p0, g, two, w)
            for q in range(n if len(src) else 0):
                if kind[j, i0 + q] >= 2:
                    s_ = src[kind[j, i0 + q] - 2]
                    dn = r0 + s_[0]
                    U[0, j, i0 + q], U[1, j, i0 + q], U[2, j, i0 + q], U[3, j, i0 + q], U[4, j, i0 + q] = s_[0], dn * s_[1], dn * s_[2], s_[3], dn * s_[4]
    speed[tid] = max(speed[tid], top)


@nb.njit(**INLINE)
def _mirror(w, q, t, wall, table, c, d, at, r0, p0):
    """State at the mirror image of the point `at` (cells along the row, from the corner of the cut cell q).
    Close to a wall the gas changes along the wall but hardly across it."""
    nn, nt = table[c, UX + d], table[c, UY - d]
    s = (HALF - table[c, CY - d]) * nn - (at - table[c, CX + d]) * nt  # distance along the wall
    s = s if d == 0 else -s
    if abs(s * wall[c, SLOPE]) > HALF * (r0 + w[0, q]) or abs(s * wall[c, SLOPE + 3]) > HALF * (p0 + w[3, q]):
        s = ZERO  # next to a shock
    w[0, t], w[3, t] = w[0, q] + s * wall[c, SLOPE], w[3, q] + s * wall[c, SLOPE + 3]
    w[1, t], w[2, t] = w[1, q] + s * wall[c, SLOPE + 1 + d], w[2, q] + s * wall[c, SLOPE + 2 - d]
    w[4, t] = w[4, q]


@nb.njit(**FAST)
def _load(U, kind, src, j, i0, n, r0, w):
    R, M, T, P, Y = U[0, j, i0:i0 + n], U[1, j, i0:i0 + n], U[2, j, i0:i0 + n], U[3, j, i0:i0 + n], U[4, j, i0:i0 + n]
    a, b, c, d, e = w[0, NG:NG + n], w[1, NG:NG + n], w[2, NG:NG + n], w[3, NG:NG + n], w[4, NG:NG + n]
    for q in range(n):
        ir = ONE / (r0 + R[q])
        a[q], b[q], c[q], d[q], e[q] = R[q], M[q] * ir, T[q] * ir, P[q], Y[q] * ir
    if len(src):
        for q in range(n):
            m = kind[j, i0 + q]
            if m >= 2:
                a[q], b[q], c[q], d[q], e[q] = src[m - 2, 0], src[m - 2, 1], src[m - 2, 2], src[m - 2, 3], src[m - 2, 4]


@nb.njit(**INLINE)
def _new_pressure(ro, rn, mn, mt, ry, un, ut, p, da, db, gm, r0, p0, g, two):
    """Energy balance of one cell: p' after the sweep. da, db: change by the two energy fluxes."""
    x = HALF * (mn * mn + mt * mt) / rn - HALF * ro * (un * un + ut * ut) + db
    pa = p - da
    g2 = _gm1(max(p0 + pa - gm * x, TENTH * p0) / rn, ry / rn, g, two)
    return pa - HALF * (gm + g2) * x


@nb.njit(**FAST)
def _update(U, j, i0, q0, n, k, r0, p0, g, two, w):
    """Plain cells q0 .. q0+n of a run that starts at i0."""
    i, a, b = i0 + q0, NG + q0, NG + q0 + 1
    R, M, T, P, Y = U[0, j, i:i + n], U[1, j, i:i + n], U[2, j, i:i + n], U[3, j, i:i + n], U[4, j, i:i + n]
    X = w[FX:FX + 7]
    f0, f1, f2, f3, f5, f6 = X[0, a:a + n], X[1, a:a + n], X[2, a:a + n], X[3, a:a + n], X[5, a:a + n], X[6, a:a + n]
    h0, h1, h2, h3, h5, h6 = X[0, b:b + n], X[1, b:b + n], X[2, b:b + n], X[3, b:b + n], X[5, b:b + n], X[6, b:b + n]
    un, ut, gm = w[1, a:a + n], w[2, a:a + n], w[GM, a:a + n]
    if two:
        for q in range(n):
            ro = r0 + R[q]
            R[q] -= k * (h0[q] - f0[q])
            M[q] -= k * (h1[q] - f1[q])
            T[q] -= k * (h2[q] - f2[q])
            Y[q] -= k * (h3[q] - f3[q])
            P[q] = _new_pressure(ro, r0 + R[q], M[q], T[q], Y[q], un[q], ut[q], P[q], k * (h5[q] - f5[q]), k * (h6[q] - f6[q]), gm[q], r0, p0, g, True)
    else:
        for q in range(n):
            ro = r0 + R[q]
            R[q] -= k * (h0[q] - f0[q])
            M[q] -= k * (h1[q] - f1[q])
            T[q] -= k * (h2[q] - f2[q])
            Y[q] -= k * (h3[q] - f3[q])
            P[q] = _new_pressure(ro, r0 + R[q], M[q], T[q], ZERO, un[q], ut[q], P[q], k * (h5[q] - f5[q]), k * (h6[q] - f6[q]), gm[q], r0, p0, g, False)


@nb.njit(**FAST)
def _update_ring(U, j, i0, q0, n, k, r0, p0, g, two, w, rf):
    """The same for rings around an axis: faces grow with their radius."""
    i, a, b = i0 + q0, NG + q0, NG + q0 + 1
    R, M, T, P, Y = U[0, j, i:i + n], U[1, j, i:i + n], U[2, j, i:i + n], U[3, j, i:i + n], U[4, j, i:i + n]
    X = w[FX:FX + 7]
    f0, f1, f2, f3, f4, f5, f6 = X[0, a:a + n], X[1, a:a + n], X[2, a:a + n], X[3, a:a + n], X[4, a:a + n], X[5, a:a + n], X[6, a:a + n]
    h0, h1, h2, h3, h4, h5, h6 = X[0, b:b + n], X[1, b:b + n], X[2, b:b + n], X[3, b:b + n], X[4, b:b + n], X[5, b:b + n], X[6, b:b + n]
    un, ut, gm, ra, rb = w[1, a:a + n], w[2, a:a + n], w[GM, a:a + n], rf[i:i + n], rf[i + 1:i + 1 + n]
    for q in range(n):
        z = TWO * k / (ra[q] + rb[q])
        ka, kb = z * ra[q], z * rb[q]
        ro = r0 + R[q]
        R[q] -= kb * h0[q] - ka * f0[q]
        M[q] -= kb * h1[q] - ka * f1[q] - z * HALF * (f4[q] + h4[q])  # the ring's own pressure force
        T[q] -= kb * h2[q] - ka * f2[q]
        Y[q] -= kb * h3[q] - ka * f3[q]
        P[q] = _new_pressure(ro, r0 + R[q], M[q], T[q], Y[q], un[q], ut[q], P[q], kb * h5[q] - ka * f5[q], kb * h6[q] - ka * f6[q], gm[q], r0, p0, g, two)


@nb.njit(**INLINE)
def _wall_flux(wall, c, d, p0):
    """Flux of the gas right at the wall of the cut cell c (mass, normal and tangential momentum, second gas,
    two energies). What passes "through" a slanted wall in one sweep comes back in the other one, because
    the gas moves along the wall and both sweeps use the same state."""
    r, un, ut, p = wall[c, 0], wall[c, 1 + d], wall[c, 2 - d], wall[c, 3]
    fm = r * un
    return (fm, fm * un + p, fm * ut, fm * wall[c, 4],
            un * (p0 + p), un * (HALF * r * (un * un + ut * ut) + p0 + p))


@nb.njit(**INLINE)
def _blend(w, h, z, x, y):
    """Add z (y - x) to the flux at face h."""
    w[FX, h] += z * (y[0] - x[0])
    w[FX + 1, h] += z * (y[1] - x[1])
    w[FX + 2, h] += z * (y[2] - x[2])
    w[FX + 3, h] += z * (y[3] - x[3])
    w[FX + 5, h] += z * (y[4] - x[4])
    w[FX + 6, h] += z * (y[5] - x[5])


@nb.njit(**INLINE)
def _flux_at(w, h):
    return w[FX, h], w[FX + 1, h], w[FX + 2, h], w[FX + 3, h], w[FX + 5, h], w[FX + 6, h]


@nb.njit(**FAST)
def _update_cut(U, cut, table, wall, j, i0, n, d, k, r0, p0, g, two, rf, axi, w):
    """A run that contains cut cells."""
    lo, hi, wl, wh = AXL + 2 * d, AXL + 1 + 2 * d, WXL + 2 * d, WXL + 1 + 2 * d
    for q in range(n):  # flux times open area; where a wall shades the face, blended with the flux at the wall
        c = cut[j, i0 + q]
        if c < 0:
            continue
        f = NG + q
        before, after = cut[j, i0 + q - 1] if q > 0 else -1, cut[j, i0 + q + 1] if q < n - 1 else -1
        own = _wall_flux(wall, c, d, p0)
        if before < 0:  # otherwise done with the cell before
            x = _flux_at(w, f)
            _blend(w, f, ONE - table[c, lo], x, (ZERO, ZERO, ZERO, ZERO, ZERO, ZERO))
            if q > 0:  # not on the border of the field
                _blend(w, f, table[c, wl], x, own)
        x = _flux_at(w, f + 1)
        _blend(w, f + 1, ONE - table[c, hi], x, (ZERO, ZERO, ZERO, ZERO, ZERO, ZERO))
        if q < n - 1:
            _blend(w, f + 1, table[c, wh], x, own)
            if after >= 0 and table[after, wl] > ZERO:
                _blend(w, f + 1, table[after, wl], x, _wall_flux(wall, after, d, p0))
    q = 0
    while q < n:
        c = cut[j, i0 + q]
        if c < 0:
            first = q
            while q < n and cut[j, i0 + q] < 0:
                q += 1
            if axi:
                _update_ring(U, j, i0, first, q - first, k, r0, p0, g, two, w, rf)
            else:
                _update(U, j, i0, first, q - first, k, r0, p0, g, two, w)
            continue
        f, i = NG + q, i0 + q
        ra = rb = ONE
        if axi:
            rc = HALF * (rf[i] + rf[i + 1])
            ra, rb = rf[i] / rc, rf[i + 1] / rc
        kv, nw = k * table[c, IV], table[c, NX + d]
        o, a, b = _wall_flux(wall, c, d, p0), _flux_at(w, f), _flux_at(w, f + 1)
        ro = r0 + U[0, j, i]
        force = wall[c, LEVER + d] + (table[c, SRC] * w[3, f] if axi else ZERO)
        U[0, j, i] -= kv * (rb * b[0] - ra * a[0] - nw * o[0])
        U[1, j, i] -= kv * (rb * b[1] - ra * a[1] - nw * o[1] - force)
        U[2, j, i] -= kv * (rb * b[2] - ra * a[2] - nw * o[2])
        U[4, j, i] -= kv * (rb * b[3] - ra * a[3] - nw * o[3])
        U[3, j, i] = _new_pressure(ro, r0 + U[0, j, i], U[1, j, i], U[2, j, i], U[4, j, i], w[1, f], w[2, f], U[3, j, i],
                                   kv * (rb * b[4] - ra * a[4] - nw * o[4]), kv * (rb * b[5] - ra * a[5] - nw * o[5]), w[GM, f], r0, p0, g, two)
        q += 1


@nb.njit(**PAR)
def sweep(U, kind, stop, cut, busy, table, wall, src, d, k, g, lo, hi, rf, axi, work, speed):
    nt = work.shape[0]
    ny = U.shape[1]
    for t in nb.prange(nt):
        _sweep_rows(U, kind, stop, cut, busy, table, wall, src, ny * t // nt, ny * (t + 1) // nt, d, k, g, lo, hi, rf, axi, work, speed, t)


@nb.njit(**INLINE)
def _reflected(p, z, p0, q):
    """Pressure at a wall that gas approaches with z = rho c u_n < 0 (or leaves, z > 0)."""
    return p - z * sqrt(ONE - q * z / (p0 + p)) if z < ZERO else max(p - z, FIFTH * (p0 + p) - p0)


@nb.njit(**FAST)
def _wall_states(U, at, cut, table, g, k, wall, first, last):
    """For every cut cell: how the gas changes along the wall (from the neighbours), then its state right at
    the wall and at the shaded faces half a step later. At the wall it moves along the wall, so what one
    sweep pushes through is exactly what the other one takes back."""
    p0, r0, q = g[G.P0], g[G.RHO0], g[G.Q0]
    two = g[G.TWO] > ZERO
    for c in range(first, last):
        j, i, t, ws = at[c, 0], at[c, 1], table[c], wall[c]
        r = r0 + U[0, j, i]
        u, v, p, y = U[1, j, i] / r, U[2, j, i] / r, U[3, j, i], U[4, j, i] / r
        nx, ny = t[UX], t[UY]
        s0 = s1 = s2 = s3 = lo = hi = ZERO
        ss = TINY
        bits = int(t[NB])
        for e in range(8):
            if not (bits >> e) & 1:
                continue
            a, b = j + AROUND[e, 0], i + AROUND[e, 1]
            m = cut[a, b]
            dx = F(AROUND[e, 1]) + (table[m, CX] if m >= 0 else HALF) - t[CX]
            dy = F(AROUND[e, 0]) + (table[m, CY] if m >= 0 else HALF) - t[CY]
            s = dy * nx - dx * ny
            z = s / max(dx * dx + dy * dy, F(0.05))
            rn = r0 + U[0, a, b]
            dp = U[3, a, b] - p
            s0 += z * (rn - r)
            s1 += z * (U[1, a, b] / rn - u)
            s2 += z * (U[2, a, b] / rn - v)
            s3 += z * dp
            ss += z * s
            lo, hi = min(lo, dp), max(hi, dp)
        # close to a shock the slopes fade out
        f = max(ZERO, ONE - TWO * max((hi - lo) / (p0 + p + lo) - FIFTH, ZERO)) / ss
        s0, s1, s2, s3 = f * s0, f * s1, f * s2, f * s3
        th = (p0 + p) / r
        c2 = (ONE + _gm1(th, y, g, two)) * th
        ut, st = v * nx - u * ny, s2 * nx - s1 * ny  # velocity along the wall and its slope
        hk = HALF * k
        r1 = r - hk * (ut * s0 + r * st)  # half a step later
        u1 = u - hk * (ut * s1 - ny * s3 / r)
        v1 = v - hk * (ut * s2 + nx * s3 / r)
        p1 = p - hk * (ut * s3 + r * c2 * st)
        d = t[TW]
        rw, uw, vw, pw = r1 + d * s0, u1 + d * s1, v1 + d * s2, p1 + d * s3
        if rw < HALF * r or rw > TWO * r or p0 + pw < HALF * (p0 + p) or p0 + pw > TWO * (p0 + p):
            rw, uw, vw, pw = r, u, v, p
        un = uw * nx + vw * ny
        ps = _reflected(pw, rw * sqrt(c2) * un, p0, q)
        ws[0], ws[1], ws[2], ws[3], ws[4] = max(rw + (ps - pw) / c2, F(0.3) * rw), uw - un * nx, vw - un * ny, ps, y
        ws[LEVER], ws[LEVER + 1] = s3 * t[BX], s3 * t[BX + 1]
        ws[SLOPE], ws[SLOPE + 1], ws[SLOPE + 2], ws[SLOPE + 3] = s0, s1, s2, s3


@nb.njit(**PAR)
def wall_states(U, at, cut, table, g, k, wall, n):
    for t in nb.prange(n):
        _wall_states(U, at, cut, table, g, k, wall, len(at) * t // n, len(at) * (t + 1) // n)


@nb.njit(**FAST)
def share_out(U, small, big, share, g, old):
    """State redistribution (after Berger & Giuliani 2021): each cut cell evens out with its neighbour away
    from the wall. Mass, momentum and energy of the pair stay the same. This is what keeps slivers stable;
    a version that spared the slope along the wall lost less sound but grew at some angles."""
    p0, r0 = g[G.P0], g[G.RHO0]
    two = g[G.TWO] > ZERO
    for q in range(len(small)):
        j, i, a, b = small[q, 0], small[q, 1], big[q, 0], big[q, 1]
        r, rn = r0 + U[0, j, i], r0 + U[0, a, b]
        u, v, un, vn = U[1, j, i] / r, U[2, j, i] / r, U[1, a, b] / rn, U[2, a, b] / rn
        ig = ONE / _gm1((p0 + U[3, j, i]) / r, U[4, j, i] / r, g, two)
        for e in (0, 1, 2, 4):
            old[q, e] = U[e, a, b] - U[e, j, i]
        old[q, 3], old[q, 5] = ig * (U[3, a, b] - U[3, j, i]) + HALF * (rn * (un * un + vn * vn) - r * (u * u + v * v)), ig
    for q in range(len(small)):
        _give(U, small[q, 0], small[q, 1], share[q, 0], old, q, r0)
        _give(U, big[q, 0], big[q, 1], -share[q, 1], old, q, r0)


@nb.njit(**INLINE)
def _give(U, j, i, s, d, q, r0):
    r = r0 + U[0, j, i]
    ke = HALF * (U[1, j, i] ** 2 + U[2, j, i] ** 2) / r
    U[0, j, i] += s * d[q, 0]
    U[1, j, i] += s * d[q, 1]
    U[2, j, i] += s * d[q, 2]
    U[4, j, i] += s * d[q, 4]
    U[3, j, i] += (s * d[q, 3] + ke - HALF * (U[1, j, i] ** 2 + U[2, j, i] ** 2) / (r0 + U[0, j, i])) / d[q, 5]


@nb.njit(**INLINE)
def _sutherland(x, m, s):
    return m * x * sqrt(x) * (ONE + s) / (x + s)


@nb.njit(**FAST)
def _primitives(U, solid, g, Q, rim, a, b):
    """Velocity, temperature and share of the source gas with a rim of one cell: the edge repeated, times
    rim[side, quantity], which turns the velocity round behind a wall."""
    p0, r0, nx = g[G.P0], g[G.RHO0], U.shape[2]
    r1, dr = g[G.R1], g[G.DR]
    for j in range(a, b):
        R, X, Z, P, C, S = U[0, j], U[1, j], U[2, j], U[3, j], U[4, j], solid[j]
        u, v, T, Y = Q[0, j + 1, 1:nx + 1], Q[1, j + 1, 1:nx + 1], Q[2, j + 1, 1:nx + 1], Q[3, j + 1, 1:nx + 1]
        for i in range(nx):
            ir = ONE / (r0 + R[i])
            y = C[i] * ir
            u[i], v[i], Y[i] = S[i] * X[i] * ir, S[i] * Z[i] * ir, y
            T[i] = (p0 + P[i]) * ir / (r1 + y * dr)
        for q in range(4):
            Q[q, j + 1, 0], Q[q, j + 1, nx + 1] = rim[0, q] * Q[q, j + 1, 1], rim[1, q] * Q[q, j + 1, nx]


@nb.njit(**FAST)
def _viscosity(U, g, Q, M, cs, dx, axi, rf, a, b):
    """Viscosity M[0], conductivity M[1] and turbulent share M[2] of every cell. Turbulence below the size
    of a cell: Vreman's model (2004), silent in plain shear and in still gas."""
    nx = U.shape[2]
    r0, two, t0, ip = g[G.RHO0], g[G.TWO] > ZERO, ONE / g[G.T0], ONE / g[G.PR]
    m1, s1, m2, s2, r1, dr = g[G.MU1], g[G.SU1], g[G.MU2], g[G.SU2], g[G.R1], g[G.DR]
    for j in range(a, b):
        R, mu, lam, mt = U[0, j], M[0, j + 1, 1:nx + 1], M[1, j + 1, 1:nx + 1], M[2, j + 1, 1:nx + 1]
        T, Y = Q[2, j + 1, 1:nx + 1], Q[3, j + 1, 1:nx + 1]
        if two:
            for i in range(nx):
                x, rm = T[i] * t0, r1 + Y[i] * dr
                m = _sutherland(x, m1, s1)
                mu[i] = m + Y[i] * (_sutherland(x, m2, s2) - m)
                lam[i] = rm * (ONE + ONE / _gm1(rm * T[i], Y[i], g, True))  # heat capacity cp, for now
        else:
            for i in range(nx):
                mu[i] = _sutherland(T[i] * t0, m1, s1)
                lam[i] = r1 * (ONE + ONE / _gm1(r1 * T[i], ZERO, g, False))
        if cs > ZERO:
            u, v, us, un, vs, vn = Q[0, j + 1], Q[1, j + 1], Q[0, j], Q[0, j + 2], Q[1, j], Q[1, j + 2]
            ring = ONE / (rf[j] + rf[j + 1]) if axi else ZERO  # stretching of rings
            for i in range(nx):
                ux, uy, vx, vy = HALF * (u[i + 2] - u[i]), HALF * (un[i + 1] - us[i + 1]), HALF * (v[i + 2] - v[i]), HALF * (vn[i + 1] - vs[i + 1])
                w = TWO * v[i + 1] * ring
                b1, b2, b3, bx = ux * ux + uy * uy, vx * vx + vy * vy, w * w, ux * vx + uy * vy
                mt[i] = cs * dx * (r0 + R[i]) * sqrt(max(b1 * b2 - bx * bx + (b1 + b2) * b3, ZERO) / (b1 + b2 + b3 + TINY))
            for i in range(nx):
                lam[i] *= mu[i] * ip + mt[i] / PRT
                mu[i] += mt[i]
        else:
            for i in range(nx):
                lam[i] *= mu[i] * ip
        for q in range(3):
            M[q, j + 1, 0], M[q, j + 1, nx + 1] = M[q, j + 1, 1], M[q, j + 1, nx]


@nb.njit(**FAST)
def _face(n, c, Q, M, un, ut, ja, ia, jb, ib, dj, di, sc, X):
    """Fluxes through n faces between the cells (ja, ia..) and (jb, ib..); un, ut: rows of Q that hold the
    velocity across and along the face; (dj, di): one step along the face. c: open part of the faces."""
    a, b, p, q = Q[un, ja, ia:ia + n], Q[un, jb, ib:ib + n], Q[ut, ja, ia:ia + n], Q[ut, jb, ib:ib + n]
    ta, tb, ya, yb = Q[2, ja, ia:ia + n], Q[2, jb, ib:ib + n], Q[3, ja, ia:ia + n], Q[3, jb, ib:ib + n]
    ma, mb, la, lb = M[0, ja, ia:ia + n], M[0, jb, ib:ib + n], M[1, ja, ia:ia + n], M[1, jb, ib:ib + n]
    a1, a2 = Q[un, ja + dj, ia + di:ia + di + n], Q[un, ja - dj, ia - di:ia - di + n]
    b1, b2 = Q[un, jb + dj, ib + di:ib + di + n], Q[un, jb - dj, ib - di:ib - di + n]
    p1, p2 = Q[ut, ja + dj, ia + di:ia + di + n], Q[ut, ja - dj, ia - di:ia - di + n]
    q1, q2 = Q[ut, jb + dj, ib + di:ib + di + n], Q[ut, jb - dj, ib - di:ib - di + n]
    f0, f1, f2, f3 = X[0], X[1], X[2], X[3]
    for i in range(n):
        m = c[i] * HALF * (ma[i] + mb[i])
        d, e = b[i] - a[i], QUARTER * (p1[i] + q1[i] - p2[i] - q2[i])
        tn = m * (TWO * d - TWOTHIRDS * (d + e))
        tt = m * (q[i] - p[i] + QUARTER * (a1[i] + b1[i] - a2[i] - b2[i]))
        f0[i], f1[i], f3[i] = tn, tt, m * sc * (yb[i] - ya[i])
        f2[i] = HALF * (tn * (a[i] + b[i]) + tt * (p[i] + q[i]) + c[i] * (la[i] + lb[i]) * (tb[i] - ta[i]))


@nb.njit(**FAST)
def _spread(U, g, Q, M, ax, ay, iv, wu, wv, s, dx, rf, axi, law, a, b):
    """One explicit step of friction, conduction and mixing for the rows a..b. s = dt / dx^2."""
    nx = U.shape[2]
    r0, sc, two = g[G.RHO0], ONE / g[G.SC], g[G.TWO] > ZERO
    X, B, A = np.zeros((4, nx + 1), F), np.zeros((4, nx), F), np.zeros((4, nx), F)
    if b > a:
        _face(nx, ay[a], Q, M, 1, 0, a, 1, a + 1, 1, 0, 1, sc, B)
    for j in range(a, b):
        _face(nx + 1, ax[j], Q, M, 0, 1, j + 1, 0, j + 1, 1, 1, 0, sc, X)
        _face(nx, ay[j + 1], Q, M, 1, 0, j + 1, 1, j + 2, 1, 0, 1, sc, A)
        rc = HALF * (rf[j] + rf[j + 1]) if axi else ONE
        ab, at, hoop = (rf[j] / rc, rf[j + 1] / rc, TWO * s / (rc * rc)) if axi else (ONE, ONE, ZERO)
        R, Mx, My, P, C, V, wa, wb = U[0, j], U[1, j], U[2, j], U[3, j], U[4, j], iv[j], wu[j], wv[j]
        u, v, T, Y, mu, mt = Q[0, j + 1, 1:nx + 1], Q[1, j + 1, 1:nx + 1], Q[2, j + 1, 1:nx + 1], Q[3, j + 1, 1:nx + 1], M[0, j + 1, 1:nx + 1], M[2, j + 1, 1:nx + 1]
        x0, x1, x2, x3 = X[0], X[1], X[2], X[3]
        t0, t1, t2, t3, o0, o1, o2, o3 = A[0], A[1], A[2], A[3], B[0], B[1], B[2], B[3]
        for i in range(nx):
            r, k = r0 + R[i], s * V[i]
            m = mu[i] - mt[i]
            if law:  # turbulent friction at walls that the cells do not resolve: the 1/7 power law
                q = r * sqrt(u[i] * u[i] + v[i] * v[i]) * dx / m
                m *= max(ONE, F(0.02435) * sqrt(q) * sqrt(sqrt(q)))
            x = Mx[i] + k * (x0[i + 1] - x0[i] + at * t1[i] - ab * o1[i])
            y = My[i] + k * (x1[i + 1] - x1[i] + at * t0[i] - ab * o0[i])
            e = k * (x2[i + 1] - x2[i] + at * t2[i] - ab * o2[i])
            c = k * (x3[i + 1] - x3[i] + at * t3[i] - ab * o3[i])
            x /= ONE + s * m * wa[i] / r  # a wall holds on to the gas
            y /= ONE + (s * m * wb[i] + hoop * mu[i]) / r
            ke = HALF * (Mx[i] * Mx[i] + My[i] * My[i] - x * x - y * y) / r
            rm = g[G.R1] + Y[i] * g[G.DR]
            gm = _gm1(rm * T[i], Y[i], g, True) if two else _gm1(rm * T[i], ZERO, g, False)
            Mx[i], My[i] = x, y
            C[i] += c
            # light molecules that move in take more room than the heavy ones that leave
            P[i] += gm * (e + ke) + (ONE + gm) * T[i] * g[G.DR] * c
        A, B = B, A


@nb.njit(**PAR)
def diffuse(U, solid, g, Q, M, rim, ax, ay, iv, wu, wv, s, cs, dx, rf, axi, law, nt):
    ny = U.shape[1]
    for t in nb.prange(nt):
        _primitives(U, solid, g, Q, rim, ny * t // nt, ny * (t + 1) // nt)
    for q in range(4):
        Q[q, 0], Q[q, ny + 1] = rim[2, q] * Q[q, 1], rim[3, q] * Q[q, ny]
    for t in nb.prange(nt):
        _viscosity(U, g, Q, M, cs, dx, axi, rf, ny * t // nt, ny * (t + 1) // nt)
    M[:3, 0], M[:3, ny + 1] = M[:3, 1], M[:3, ny]
    for t in nb.prange(nt):
        _spread(U, g, Q, M, ax, ay, iv, wu, wv, s, dx, rf, axi, law, ny * t // nt, ny * (t + 1) // nt)


@nb.njit(**{**STRICT, "parallel": True})
def transpose(A, B, swap):
    """B[v, i, j] = A[v, j, i], exchanging the two momentum components. Vanishing numbers become zero;
    broken ones (NaN) must survive, hence no fast maths here."""
    ny, nx = A.shape[1], A.shape[2]
    nb_ = (nx + 15) // 16  # small blocks: power-of-two sizes would otherwise fight over cache lines
    for b in nb.prange(nb_):
        for v in range(5):
            t = (0, 2, 1, 3, 4)[v] if swap else v
            for j in range(ny):
                for i in range(16 * b, min(16 * b + 16, nx)):
                    x = A[v, j, i]
                    B[t, i, j] = ZERO if abs(x) < NOTHING else x  # processors crawl through denormal numbers


@nb.njit(**PAR)
def damp(U, D, mx, my):
    """Sponge layers: deviations from the surroundings (with their wind) fade towards open borders."""
    for j in nb.prange(U.shape[1]):
        for v in range(5):
            m = mx if v == 1 else my if v == 2 else ZERO
            for i in range(U.shape[2]):
                U[v, j, i] = m + (U[v, j, i] - m) * D[j, i]


@nb.njit(**STRICT)
def finite(U):
    for v in range(U.shape[0]):
        for j in range(U.shape[1]):
            s = 0.0
            for i in range(U.shape[2]):
                s += abs(U[v, j, i])
            if not s < 1e30:
                return False
    return True


class CpuBackend:
    name = "CPU"

    def __init__(self, s):
        self.s = s
        self.U = np.zeros((5, s.ny, s.nx), F)
        self.T = np.zeros((5, s.nx, s.ny), F)
        nt = max(1, nb.get_num_threads())
        self.work = np.zeros((nt, ROWS, max(s.nx, s.ny) + 2 * NG + 2), F)
        self.rf = s.rf.astype(F) / F(s.dx)
        self.set_mask()
        self.Q, self.M = np.zeros((4, s.ny + 2, s.nx + 2), F), np.zeros((3, s.ny + 2, s.nx + 2), F)
        self.flip = False
        self.count = 0
        self.speed = s.c0
        self.saved = None

    @property
    def device(self):
        return f"CPU, {self.work.shape[0]} threads"

    def set_mask(self):
        """Take over the walls and sources of the simulation (s.mask, s.cells)."""
        s, c = self.s, self.s.cells
        self.at, self.table = c.at, c.table if len(c.table) else np.zeros((1, K.COLUMNS), F)
        self.wall = np.zeros((len(self.table), WCOLS), F)
        # small cells and the neighbours they share with, for the field and for its transpose
        a, b = c.at[c.pairs[:, 0]], c.pairs[:, 1:]
        self.pairs = [(np.ascontiguousarray(p), np.ascontiguousarray(q)) for p, q in ((a, b), (a[:, ::-1], b[:, ::-1]))]
        self.share, self.old = c.share, np.zeros((len(a), 6), F)
        cut = np.where(s.mask >= 2, -1, c.cut).astype(np.int32)
        sx, sy = np.ones((s.ny, s.nx), np.uint8), np.ones((s.ny, s.nx), np.uint8)
        sx[:, :-1], sy[:-1] = c.ax[:, 1:-1] <= 0, c.ay[1:-1] <= 0
        kind = s.mask.astype(np.int32)
        both = lambda a, b: (np.ascontiguousarray(a), np.ascontiguousarray(b.T))  # noqa: E731
        self.kind, self.stop, self.cut = both(kind, kind), both(sx, sy), both(cut, cut)
        ax, ay = c.ax.astype(F), c.ay.astype(F)
        ax[:, 0] = ax[:, -1] = ay[0] = ay[-1] = 0  # nothing diffuses through the borders of the field
        self.gas = (s.mask != 1).astype(F)
        self.rim = np.ones((4, 4), F)
        for side, bc in enumerate(s.bc):
            if bc != OPEN:
                self.rim[side, side // 2] = -1
                self.rim[side, 1 - side // 2] = 1 if bc == AXIS or s.slip else -1
        self.open = (ax, ay, np.where(c.vol > 0, 1 / np.maximum(c.vol, 0.05), 0).astype(F))
        wu, wv = c.wu.copy(), c.wv.copy()
        if s.slip:
            wu[:], wv[:] = 0, 0
        else:  # borders of the field that are walls
            for side, line in enumerate((wv[:, 0], wv[:, -1], wu[0], wu[-1])):
                line += 2.0 * (s.bc[side] == WALL)
        self.drag = (wu.astype(F), wv.astype(F))
        self.busy = ((cut >= 0).any(1).astype(np.uint8), (cut >= 0).any(0).astype(np.uint8))

    def upload(self, U):
        self.U[:] = U

    def download(self):
        return self.U

    def save(self):
        self.saved = (self.U.copy(), self.flip, self.count)

    def restore(self):
        self.U[:], self.flip, self.count = self.saved

    def advance(self, dt, sources, probes, damping):
        """Take len(sources) steps of size dt; returns probe samples [steps, probes, 5]."""
        s, g = self.s, self.s.gas.table
        out = np.empty((len(sources), len(probes), 5))
        k = F(dt / s.dx)
        every = max(1, min(EVERY, int(0.08 * s.dx**2 * s.rho0 / max(s.mu * dt, 1e-30))))
        sp = np.zeros(self.work.shape[0], F)
        damping = None if damping is None else damping.astype(F)
        for n, src in enumerate(sources):
            src = np.ascontiguousarray(src, F).reshape(-1, 5)
            flipped = src[:, [0, 2, 1, 3, 4]]
            if len(self.at):
                wall_states(self.U, self.at, self.cut[0], self.table, g, k, self.wall, self.work.shape[0])
            for d in ((1, 0) if self.flip else (0, 1)):
                if d == 0:
                    sweep(self.U, self.kind[0], self.stop[0], self.cut[0], self.busy[0], self.table, self.wall, src, 0, k, g, s.bc[0], s.bc[1], self.rf, False, self.work, sp)
                    share_out(self.U, *self.pairs[0], self.share, g, self.old)
                else:
                    transpose(self.U, self.T, True)
                    sweep(self.T, self.kind[1], self.stop[1], self.cut[1], self.busy[1], self.table, self.wall, flipped, 1, k, g, s.bc[2], s.bc[3], self.rf, s.axisymmetric, self.work, sp)
                    share_out(self.T, *self.pairs[1], self.share, g, self.old)
                    transpose(self.T, self.U, True)
            self.flip = not self.flip
            self.count += 1
            if s.mu > 0 and self.count % every == 0:
                diffuse(self.U, self.gas, g, self.Q, self.M, self.rim, *self.open, *self.drag, F(every * dt / s.dx**2), F(s.les), F(s.dx), self.rf, s.axisymmetric, s.les > 0, self.work.shape[0])
            if damping is not None:
                damp(self.U, damping, F(s.rho0 * s.wind[0]), F(s.rho0 * s.wind[1]))
            for q, (i, j) in enumerate(probes):
                out[n, q] = self.U[:, j, i]
        self.speed = float(sp.max()) if finite(self.U) else np.nan
        return out
