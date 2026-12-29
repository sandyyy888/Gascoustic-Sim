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

from .._jit import FAST, INLINE, STRICT
from . import gases as G
from .geometry import Cells as K

NG = 3
PAR = {**FAST, "parallel": True}
WALL, OPEN, AXIS = 0, 1, 2
F = np.float32
ZERO, ONE, TWO, THREE, SIX, HALF, FIFTH, EIGHTH, TWELFTH = F(0), F(1), F(2), F(3), F(6), F(0.5), F(0.2), F(0.125), F(1 / 12)
TWOTHIRDS, LIM, TINY, TENTH, TEN, THIRD, FLAT0, MILLI = F(2 / 3), F(1.25), F(1e-30), F(0.1), F(10), F(0.33), F(0.75), F(1e-3)
AXL, IV, WXL, NX, SRC, UX, UY, FR = K.AXL, K.IV, K.WXL, K.NX, K.SRC, K.UX, K.UY, K.FR
CX, CY, WX, WY, TW, TX, BX, NB = K.CX, K.CY, K.WX, K.WY, K.TW, K.TX, K.BX, K.NB
AROUND = np.array(K.AROUND, np.int32)
# Columns of the wall states. Density, velocity, p' and share right at the wall; pressure lever in x and y;
# what to add to the cell's present density, velocity and p' to get to the wall half a step later; changes of
# density, velocity and p' along the wall per cell
LEVER, STEP, SLOPE, WCOLS = 5, 7, 11, 15
import os  # DEBUG
DS, DK, DM, DF = [F(x) for x in os.environ.get('DBG', '1,1,1,1').split(',')]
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


@nb.njit(**INLINE)
def _state_flux(r, un, ut, p, y, p0, f):
    fm, ke = r * un, HALF * r * (un * un + ut * ut)
    f[0], f[1], f[2], f[3], f[4], f[5], f[6] = fm, fm * un + p, fm * ut, fm * y, p, un * (p0 + p), un * (ke + p0 + p)


@nb.njit(**FAST)
def _sweep_rows(U, kind, stop, cut, busy, table, wall, src, a, b, d, k, g, lo, hi, rf, axi, work, speed, tid):
    """Advance rows a..b by one 1D step along the row. U: [5, rows, cells] = rho', m_n, m_t, p', rho Y."""
    nx = U.shape[2]
    w = work[tid]
    geo = w[GEO]
    p0, r0 = g[G.P0], g[G.RHO0]
    two = g[G.TWO] > ZERO
    top = ZERO
    fb = np.zeros(7, F)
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
                        _mirror(w, first, t, wall[c], table[c], d, HALF - F(step * (h + 1)))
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
                _update_cut(U, cut, table, wall, j, i0, n, d, k, r0, p0, g, two, rf, axi, w, fb)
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
def _mirror(w, q, t, ws, tc, d, at):
    """State at the mirror image of the point `at` (cells along the row, from the corner of the cut cell q).
    Close to a wall the gas changes along the wall but hardly across it."""
    nn, nt = tc[UX + d], tc[UY - d]
    s = (HALF - tc[CY - d]) * nn - (at - tc[CX + d]) * nt  # distance along the wall
    z = ONE if d == 0 else -ONE
    w[0, t], w[3, t] = w[0, q] + z * s * ws[SLOPE], w[3, q] + z * s * ws[SLOPE + 3]
    w[1, t], w[2, t] = w[1, q] + z * s * ws[SLOPE + 1 + d], w[2, q] + z * s * ws[SLOPE + 2 - d]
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


@nb.njit(**FAST)
def _wall_flux(w, f, ws, tc, d, shift, r0, p0, q, fb):
    """Flux of the gas at the wall of the cut cell in column f, `shift` cells along the wall from its middle.
    What passes "through" a slanted wall in one sweep comes back in the other one, because the gas moves
    along the wall. The pressure answers to the velocity of this very moment."""
    un = (w[1, f] + ws[STEP + 1 + d]) * tc[UX + d] + (w[2, f] + ws[STEP + 2 - d]) * tc[UY - d]
    p = _reflected(w[3, f] + ws[STEP + 3], (r0 + w[0, f]) * w[CS, f] * un, p0, q)
    if shift == ZERO:
        _state_flux(ws[0], ws[1 + d], ws[2 - d], ws[3], ws[4], p0, fb)
        fb[1] += p - ws[3]
    else:
        _state_flux(ws[0] + shift * ws[SLOPE], ws[1 + d] + shift * ws[SLOPE + 1 + d], ws[2 - d] + shift * ws[SLOPE + 2 - d], p + shift * ws[SLOPE + 3], ws[4], p0, fb)


@nb.njit(**FAST)
def _update_cut(U, cut, table, wall, j, i0, n, d, k, r0, p0, g, two, rf, axi, w, fb):
    """A run that contains cut cells."""
    X = w[FX:FX + 7]
    lo, hi, wl, wh = AXL + 2 * d, AXL + 1 + 2 * d, WXL + 2 * d, WXL + 1 + 2 * d
    x = np.empty(7, F)
    for q in range(n):  # flux times open area; where a wall shades the face, blended with the shaded cell's own
        c = cut[j, i0 + q]
        if c < 0:
            continue
        f = NG + q
        before, after = cut[j, i0 + q - 1] if q > 0 else -1, cut[j, i0 + q + 1] if q < n - 1 else -1
        for side in range(2):
            if side == 0 and before >= 0:
                continue  # done with the cell before
            h = f + side
            for v in range(7):
                x[v] = X[v, h]
                if v != 4:
                    X[v, h] *= table[c, hi if side else lo]
            z = table[c, wh if side else wl]
            if z > ZERO:
                _wall_flux(w, f, wall[c], table[c], d, table[c, TX + d], r0, p0, g[G.Q0], fb)
                for v in range(7):
                    if v != 4:
                        X[v, h] += z * (fb[v] - x[v])
            if side == 1 and after >= 0 and table[after, wl] > ZERO:
                _wall_flux(w, f + 1, wall[after], table[after], d, table[after, TX + d], r0, p0, g[G.Q0], fb)
                for v in range(7):
                    if v != 4:
                        X[v, h] += table[after, wl] * (fb[v] - x[v])
    q = 0
    while q < n:
        c = cut[j, i0 + q]
        if c < 0:
            q0 = q
            while q < n and cut[j, i0 + q] < 0:
                q += 1
            if axi:
                _update_ring(U, j, i0, q0, q - q0, k, r0, p0, g, two, w, rf)
            else:
                _update(U, j, i0, q0, q - q0, k, r0, p0, g, two, w)
            continue
        f, i = NG + q, i0 + q
        ra = rb = ONE
        if axi:
            rc = HALF * (rf[i] + rf[i + 1])
            ra, rb = rf[i] / rc, rf[i + 1] / rc
        kv, nw = k * table[c, IV], table[c, NX + d]
        _wall_flux(w, f, wall[c], table[c], d, ZERO, r0, p0, g[G.Q0], fb)
        for v in range(7):
            fb[v] = rb * X[v, f + 1] - ra * X[v, f] - nw * fb[v]
        fb[1] -= wall[c, LEVER + d]
        if axi:
            fb[1] -= table[c, SRC] * w[3, f]
        ro = r0 + U[0, j, i]
        U[0, j, i] -= kv * fb[0]
        U[1, j, i] -= kv * fb[1]
        U[2, j, i] -= kv * fb[2]
        U[4, j, i] -= kv * fb[3]
        U[3, j, i] = _new_pressure(ro, r0 + U[0, j, i], U[1, j, i], U[2, j, i], U[4, j, i], w[1, f], w[2, f], U[3, j, i],
                                   kv * fb[5], kv * fb[6], w[GM, f], r0, p0, g, two)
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


@nb.njit(**PAR)
def wall_states(U, at, cut, table, g, k, wall):
    """For every cut cell: how the gas changes along the wall (from the neighbours), then its state right at
    the wall and at the shaded faces half a step later. At the wall it moves along the wall, so what one
    sweep pushes through is exactly what the other one takes back."""
    p0, r0, q = g[G.P0], g[G.RHO0], g[G.Q0]
    two = g[G.TWO] > ZERO
    for c in nb.prange(len(at)):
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
        rw, uw, vw, pw = r + DS * (r1 - r) + d * DF * s0, u + DS * (u1 - u) + d * DF * s1, v + DS * (v1 - v) + d * DF * s2, p + DS * (p1 - p) + d * DF * s3
        if rw < HALF * r or rw > TWO * r or p0 + pw < HALF * (p0 + p) or p0 + pw > TWO * (p0 + p):
            rw, uw, vw, pw = r, u, v, p
        ws[STEP], ws[STEP + 1], ws[STEP + 2], ws[STEP + 3] = rw - r, uw - u, vw - v, pw - p
        un = uw * nx + vw * ny
        ps = _reflected(pw, rw * sqrt(c2) * un, p0, q)
        ws[0], ws[1], ws[2], ws[3], ws[4] = max(rw + (ps - pw) / c2, F(0.3) * rw), uw - un * nx, vw - un * ny, ps, y
        ws[LEVER], ws[LEVER + 1] = DK * s3 * t[BX], DK * s3 * t[BX + 1]
        ws[SLOPE], ws[SLOPE + 1], ws[SLOPE + 2], ws[SLOPE + 3] = DM * s0, DM * s1, DM * s2, DM * s3


@nb.njit(**PAR)
def transpose(A, B, swap):
    """B[v, i, j] = A[v, j, i], exchanging the two momentum components."""
    ny, nx = A.shape[1], A.shape[2]
    nb_ = (nx + 15) // 16  # small blocks: power-of-two sizes would otherwise fight over cache lines
    for b in nb.prange(nb_):
        for v in range(5):
            t = (0, 2, 1, 3, 4)[v] if swap else v
            for j in range(ny):
                for i in range(16 * b, min(16 * b + 16, nx)):
                    B[t, i, j] = A[v, j, i]


@nb.njit(**PAR)
def damp(U, D):
    """Sponge layers: deviations fade to zero towards open borders, so nothing is reflected."""
    for j in nb.prange(U.shape[1]):
        for v in range(5):
            for i in range(U.shape[2]):
                U[v, j, i] *= D[j, i]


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
        self.flip = False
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
        cut = np.where(s.mask >= 2, -1, c.cut).astype(np.int32)
        sx, sy = np.ones((s.ny, s.nx), np.uint8), np.ones((s.ny, s.nx), np.uint8)
        sx[:, :-1], sy[:-1] = c.ax[:, 1:-1] <= 0, c.ay[1:-1] <= 0
        kind = s.mask.astype(np.int32)
        both = lambda a, b: (np.ascontiguousarray(a), np.ascontiguousarray(b.T))  # noqa: E731
        self.kind, self.stop, self.cut = both(kind, kind), both(sx, sy), both(cut, cut)
        self.busy = ((cut >= 0).any(1).astype(np.uint8), (cut >= 0).any(0).astype(np.uint8))

    def upload(self, U):
        self.U[:] = U

    def download(self):
        return self.U

    def save(self):
        self.saved = (self.U.copy(), self.flip)

    def restore(self):
        self.U[:], self.flip = self.saved

    def advance(self, dt, sources, probes, damping):
        """Take len(sources) steps of size dt; returns probe samples [steps, probes, 5]."""
        s, g = self.s, self.s.gas.table
        out = np.empty((len(sources), len(probes), 5))
        k = F(dt / s.dx)
        sp = np.zeros(self.work.shape[0], F)
        damping = None if damping is None else damping.astype(F)
        for n, src in enumerate(sources):
            src = np.ascontiguousarray(src, F).reshape(-1, 5)
            flipped = src[:, [0, 2, 1, 3, 4]]
            if len(self.at):
                wall_states(self.U, self.at, self.cut[0], self.table, g, k, self.wall)
            for d in ((1, 0) if self.flip else (0, 1)):
                if d == 0:
                    sweep(self.U, self.kind[0], self.stop[0], self.cut[0], self.busy[0], self.table, self.wall, src, 0, k, g, s.bc[0], s.bc[1], self.rf, False, self.work, sp)
                else:
                    transpose(self.U, self.T, True)
                    sweep(self.T, self.kind[1], self.stop[1], self.cut[1], self.busy[1], self.table, self.wall, flipped, 1, k, g, s.bc[2], s.bc[3], self.rf, s.axisymmetric, self.work, sp)
                    transpose(self.T, self.U, True)
            self.flip = not self.flip
            if damping is not None:
                damp(self.U, damping)
            for q, (i, j) in enumerate(probes):
                out[n, q] = self.U[:, j, i]
        self.speed = float(sp.max()) if finite(self.U) else np.nan
        return out
