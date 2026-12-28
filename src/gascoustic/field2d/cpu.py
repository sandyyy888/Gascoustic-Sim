"""2D compressible Navier-Stokes on the CPU: dimensionally split PPM + HLLC, all cores.

Unknowns are deviations from the ambient state (rho', momentum, total energy', dye), so quiet sound
keeps full precision next to an atmosphere of pressure. The GPU version runs the same scheme.
Sweeps alternate x-y, y-x (Strang), which is second-order accurate and needs one flux per direction.
"""
from __future__ import annotations

from math import sqrt

import numba as nb
import numpy as np

from .._jit import FAST, INLINE, STRICT

NG = 3
PAR = {**FAST, "parallel": True}
WALL, OPEN, AXIS = 0, 1, 2


@nb.njit(**INLINE)
def _limit(am2, am1, a0, ap1, ap2, flat):
    """Fourth-order edge values with the extremum-preserving PPM limiter: (right-a, a-left)."""
    dr = (7 / 12) * (a0 + ap1) - (1 / 12) * (am1 + ap2) - a0
    dl = a0 - ((7 / 12) * (am1 + a0) - (1 / 12) * (am2 + ap1))
    d2 = 6.0 * (dr - dl)
    dc = am1 - 2.0 * a0 + ap1
    dL = am2 - 2.0 * am1 + a0
    dR = a0 - 2.0 * ap1 + ap2
    s = 1.0 if d2 > 0 else -1.0
    mn = max(min(min(1.25 * s * dL, 1.25 * s * dR), min(1.25 * s * dc, s * d2)), 0.0)
    sc = mn / (abs(d2) + 1e-300)
    ext = (dr * dl <= 0.0) | ((ap1 - a0) * (a0 - am1) <= 0.0)
    r1 = 2.0 * dl if abs(dr) > 2.0 * abs(dl) else dr
    l1 = 2.0 * dr if abs(dl) > 2.0 * abs(dr) else dl
    return flat * (dr * sc if ext else r1), flat * (dl * sc if ext else l1)


@nb.njit(**FAST)
def _edges(n, a, fl, R, Lf):
    m = n - 4
    q0, q1, q2, q3, q4 = a[0:m], a[1:m + 1], a[2:m + 2], a[3:m + 3], a[4:m + 4]
    f, r, l = fl[2:m + 2], R[2:m + 2], Lf[2:m + 2]
    for i in range(m):
        r[i], l[i] = _limit(q0[i], q1[i], q2[i], q3[i], q4[i], f[i])


@nb.njit(**INLINE)
def _right(a, dr, dl, s):
    """Parabola averaged over the strip next to the right face that a wave crosses (s = |v| dt/dx)."""
    return a + dr - 0.5 * s * ((dr + dl) - (1.0 - (2 / 3) * s) * 3.0 * (dl - dr))


@nb.njit(**INLINE)
def _left(a, dr, dl, s):
    return a - dl + 0.5 * s * ((dr + dl) + (1.0 - (2 / 3) * s) * 3.0 * (dl - dr))


@nb.njit(**FAST)
def _trace_right(n, k, r0, p0, geo, w, out):
    """Time-centred state on the right face of every cell, from its right-running waves."""
    R, U, V, P, Y, C = w[0], w[1], w[2], w[3], w[4], w[16]
    e0, e1, e2, e3, e4, e5, e6, e7, e8, e9 = w[5], w[6], w[7], w[8], w[9], w[10], w[11], w[12], w[13], w[14]
    oR, oU, oV, oP, oY = out[0], out[1], out[2], out[3], out[4]
    for i in range(n):
        rh, u, c = r0 + R[i], U[i], C[i]
        c2 = c * c
        iv = 1.0 / (c2 * rh)
        s, s0, sm = max((u + c) * k, 0.0), max(u * k, 0.0), max((u - c) * k, 0.0)
        xr, xu, xp = _right(R[i], e0[i], e1[i], s), _right(u, e2[i], e3[i], s), _right(P[i], e6[i], e7[i], s)
        w0 = (xr - _right(R[i], e0[i], e1[i], s0)) - (xp - _right(P[i], e6[i], e7[i], s0)) * iv * rh
        w0 = w0 if u > 0.0 else 0.0
        wm = 0.5 * iv * rh * ((xp - _right(P[i], e6[i], e7[i], sm)) - rh * c * (xu - _right(u, e2[i], e3[i], sm)))
        wm = wm if u > c else 0.0
        g = 0.5 * geo[i] * u * rh
        fr = xr - wm - w0 - g
        fp = xp - (wm + g) * c2
        ok = (r0 + fr > 0.1 * rh) & (p0 + fp > 0.1 * (p0 + P[i]))
        oR[i] = fr if ok else R[i]
        oP[i] = fp if ok else P[i]
        oU[i] = xu + c * c2 * iv * wm if ok else u
        oV[i] = _right(V[i], e4[i], e5[i], s0)
        oY[i] = _right(Y[i], e8[i], e9[i], s0)


@nb.njit(**FAST)
def _trace_left(n, k, r0, p0, geo, w, out):
    """The mirror image: left face, left-running waves."""
    R, U, V, P, Y, C = w[0], w[1], w[2], w[3], w[4], w[16]
    e0, e1, e2, e3, e4, e5, e6, e7, e8, e9 = w[5], w[6], w[7], w[8], w[9], w[10], w[11], w[12], w[13], w[14]
    oR, oU, oV, oP, oY = out[0], out[1], out[2], out[3], out[4]
    for i in range(n):
        rh, u, c = r0 + R[i], U[i], C[i]
        c2 = c * c
        iv = 1.0 / (c2 * rh)
        s, s0, sm = max((c - u) * k, 0.0), max(-u * k, 0.0), max((-u - c) * k, 0.0)
        xr, xu, xp = _left(R[i], e0[i], e1[i], s), _left(u, e2[i], e3[i], s), _left(P[i], e6[i], e7[i], s)
        w0 = (xr - _left(R[i], e0[i], e1[i], s0)) - (xp - _left(P[i], e6[i], e7[i], s0)) * iv * rh
        w0 = w0 if u < 0.0 else 0.0
        wm = 0.5 * iv * rh * ((xp - _left(P[i], e6[i], e7[i], sm)) + rh * c * (xu - _left(u, e2[i], e3[i], sm)))
        wm = wm if u < -c else 0.0
        g = 0.5 * geo[i] * u * rh
        fr = xr - wm - w0 - g
        fp = xp - (wm + g) * c2
        ok = (r0 + fr > 0.1 * rh) & (p0 + fp > 0.1 * (p0 + P[i]))
        oR[i] = fr if ok else R[i]
        oP[i] = fp if ok else P[i]
        oU[i] = xu - c * c2 * iv * wm if ok else u
        oV[i] = _left(V[i], e4[i], e5[i], s0)
        oY[i] = _left(Y[i], e8[i], e9[i], s0)


@nb.njit(**FAST)
def _hllc(n, gam, r0, p0, mu, kap, w, L, Q, F):
    """Fluxes between cells i-1 and i, stored at i. L, Q: left and right states; F: 5 fluxes + face p'."""
    m = n - 1
    Lr, Lu, Lv, Lp, Ly = L[0][:m], L[1][:m], L[2][:m], L[3][:m], L[4][:m]
    Rr, Ru, Rv, Rp, Ry = Q[0][1:n], Q[1][1:n], Q[2][1:n], Q[3][1:n], Q[4][1:n]
    C0, C1 = w[16][:m], w[16][1:n]
    F0, F1, F2, F3, F4, F5 = F[0][1:n], F[1][1:n], F[2][1:n], F[3][1:n], F[4][1:n], F[5][1:n]
    ig = 1.0 / (gam - 1.0)
    H0 = p0 * gam * ig  # ambient enthalpy per volume, e0 + p0
    q = 0.5 * (gam + 1.0) / gam
    for i in range(m):
        rl, ul, pl, rr, ur, pr = r0 + Lr[i], Lu[i], Lp[i], r0 + Rr[i], Ru[i], Rp[i]
        cl, cr = C0[i], C1[i]
        pm = 0.5 * (pl + pr) - 0.125 * (ur - ul) * (rl + rr) * (cl + cr)
        sl = ul - cl * sqrt(1.0 + q * max(pm - pl, 0.0) / (p0 + pl))
        sr = ur + cr * sqrt(1.0 + q * max(pm - pr, 0.0) / (p0 + pr))
        ml, mr = rl * (sl - ul), rr * (sr - ur)
        ss = (pr - pl + ml * ul - mr * ur) / (ml - mr)
        ps = 0.5 * (pl + pr + ml * (ss - ul) + mr * (ss - ur))
        vl, vr, yl, yr = Lv[i], Rv[i], Ly[i], Ry[i]
        left = ss >= 0.0
        z = 1.0 if left else 0.0  # arithmetic blend keeps the loop vectorised
        d, u, p, s = rl if left else rr, ul if left else ur, pl if left else pr, sl if left else sr
        v, y = z * vl + (1.0 - z) * vr, z * yl + (1.0 - z) * yr
        en = p * ig + 0.5 * d * (u * u + v * v)
        out = (s if left else -s) >= 0.0  # the whole wave fan has passed the face
        a = 1.0 / (s - ss)
        es = (H0 * (ss - u) + (s - u) * en + ps * ss - p * u) * a
        un, pf = u if out else ss, p if out else ps
        fm = (d if out else d * (s - u) * a) * un
        F0[i] = fm
        F1[i] = fm * un + pf
        F2[i] = fm * v
        F3[i] = (H0 + (en if out else es) + pf) * un
        F4[i] = fm * y
        F5[i] = pf
    if mu == 0.0 and kap == 0.0:
        return
    R0, R1, U0, U1, V0, V1, P0, P1 = w[0][:m], w[0][1:n], w[1][:m], w[1][1:n], w[2][:m], w[2][1:n], w[3][:m], w[3][1:n]
    for i in range(m):  # viscous stress and heat conduction (normal derivatives)
        tn, tt = (4 / 3) * mu * (U1[i] - U0[i]), mu * (V1[i] - V0[i])
        F1[i] -= tn
        F2[i] -= tt
        F3[i] -= (tn * 0.5 * (U0[i] + U1[i]) + tt * 0.5 * (V0[i] + V1[i])
                  + kap * ((p0 + P1[i]) / (r0 + R1[i]) - (p0 + P0[i]) / (r0 + R0[i])))


@nb.njit(**FAST)
def _line(n, k, w, gam, r0, p0, geo, mu, kap):
    """One line of n cells, ghosts included. Fluxes land in w[20:26]; returns the fastest wave.

    w rows: 0-4 rho', un, ut, p', dye; 5-14 edge offsets; 15 flattening; 16 sound speed; 17 geometry;
    20-25 fluxes and face pressure; 26-30 left states; 31-35 right states. k = dt/dx.
    """
    R, U, P, fl, C = w[0], w[1], w[3], w[15], w[16]
    for i in range(n):
        C[i] = sqrt(gam * (p0 + P[i]) / (r0 + R[i]))
        fl[i] = 1.0
    smax = 0.0
    for i in range(n):
        s = abs(U[i]) + C[i]
        if s > smax:
            smax = s
    m = n - 4
    pa, pb, pc, pd, ua, ub, ff = P[0:m], P[1:m + 1], P[3:m + 3], P[4:m + 4], U[1:m + 1], U[3:m + 3], fl[2:m + 2]
    for i in range(m):  # flatten inside strong shocks
        d1 = pc[i] - pb[i]
        z = 1.0 - max(0.0, min(1.0, 10.0 * (abs(d1) / (abs(pd[i] - pa[i]) + 1e-3) - 0.75)))
        ff[i] = z if (abs(d1) > 0.33 * (p0 + min(pc[i], pb[i]))) & (ua[i] > ub[i]) else 1.0
    for v in range(5):
        _edges(n, w[v], fl, w[5 + 2 * v], w[6 + 2 * v])
    _trace_right(n, k, r0, p0, geo, w, w[26:31])
    _trace_left(n, k, r0, p0, geo, w, w[31:36])
    _hllc(n, gam, r0, p0, mu, kap, w, w[26:31], w[31:36], w[20:26])
    return smax


@nb.njit(**FAST)
def _sweep_rows(U, mask, src, a, b, k, dx, gam, r0, p0, mu, kap, lo, hi, rf, axi, slip, work, speed, tid):
    """Advance rows a..b by one 1D step along the row. U: [5, rows, cells] = rho', m_n, m_t, e', dye."""
    nx = U.shape[2]
    w = work[tid]
    geo = w[17]
    smax = 0.0
    for j in range(a, b):
        i = 0
        while i < nx:
            if mask[j, i] == 1:
                i += 1
                continue
            i0 = i
            while i < nx and mask[j, i] != 1:
                i += 1
            n = i - i0  # an unbroken run of gas between two walls (or domain borders)
            N = n + 2 * NG
            for q in range(n):
                c = q + NG
                m = mask[j, i0 + q]
                if m >= 2:
                    s = src[m - 2]
                    w[0, c], w[1, c], w[2, c], w[3, c], w[4, c] = s[0], s[1], s[2], s[3], s[4]
                else:
                    d = r0 + U[0, j, i0 + q]
                    ir = 1.0 / d
                    un, ut = U[1, j, i0 + q] * ir, U[2, j, i0 + q] * ir
                    w[0, c], w[1, c], w[2, c] = d - r0, un, ut
                    w[3, c] = (gam - 1.0) * (U[3, j, i0 + q] - 0.5 * d * (un * un + ut * ut))
                    w[4, c] = U[4, j, i0 + q] * ir
                geo[c] = k * dx / (0.5 * (rf[i0 + q] + rf[i0 + q + 1])) if axi else 0.0
            left = lo if i0 == 0 else WALL
            right = hi if i0 + n == nx else WALL
            for g in range(NG):
                q = NG + min(g, n - 1) if left != OPEN else NG
                t = NG - 1 - g
                for v in range(5):
                    w[v, t] = w[v, q]
                if left != OPEN:
                    w[1, t] = -w[1, t]
                q = NG + n - 1 - min(g, n - 1) if right != OPEN else NG + n - 1
                t = NG + n + g
                for v in range(5):
                    w[v, t] = w[v, q]
                if right != OPEN:
                    w[1, t] = -w[1, t]
                geo[NG - 1 - g] = geo[NG + n + g] = 0.0
            s = _line(N, k, w, gam, r0, p0, geo, mu / dx, kap / dx)
            smax = max(smax, s)
            # walls: exact reflection, plus the shear of a no-slip surface half a cell away
            for side in range(2):
                bc = left if side == 0 else right
                if bc == OPEN:
                    continue
                f = NG if side == 0 else NG + n
                c = f if side == 0 else f - 1
                w[20, f] = w[23, f] = w[24, f] = 0.0
                w[21, f] = w[25, f]
                shear = 0.0 if (bc == AXIS or slip) else 2.0 * mu / dx * w[2, c]
                w[22, f] = -shear if side == 0 else shear
            if not axi:
                for v in range(5):
                    u_, f_, g_ = U[v, j, i0:i0 + n], w[20 + v, NG:NG + n], w[20 + v, NG + 1:NG + n + 1]
                    for q in range(n):
                        u_[q] -= k * (g_[q] - f_[q])
            for q in range(n):
                if mask[j, i0 + q] >= 2:
                    s_ = src[mask[j, i0 + q] - 2]
                    d = r0 + s_[0]
                    U[0, j, i0 + q], U[1, j, i0 + q], U[2, j, i0 + q] = s_[0], d * s_[1], d * s_[2]
                    U[3, j, i0 + q] = s_[3] / (gam - 1.0) + 0.5 * d * (s_[1] ** 2 + s_[2] ** 2)
                    U[4, j, i0 + q] = d * s_[4]
                    continue
                f = q + NG
                if axi:
                    ra, rb = rf[i0 + q], rf[i0 + q + 1]
                    z = 2.0 * dx / (rb * rb - ra * ra)
                    for v in range(5):
                        U[v, j, i0 + q] -= k * z * (rb * w[20 + v, f + 1] - ra * w[20 + v, f])
                    U[1, j, i0 + q] += k * z * (rb - ra) * 0.5 * (w[25, f] + w[25, f + 1])
    speed[tid] = max(speed[tid], smax)


@nb.njit(**PAR)
def sweep(U, mask, src, k, dx, gam, r0, p0, mu, kap, lo, hi, rf, axi, slip, work, speed):
    nt = work.shape[0]
    ny = U.shape[1]
    for t in nb.prange(nt):
        _sweep_rows(U, mask, src, ny * t // nt, ny * (t + 1) // nt, k, dx, gam, r0, p0, mu, kap, lo, hi, rf, axi, slip, work, speed, t)


@nb.njit(**PAR)
def transpose(A, B, swap):
    """B[v, i, j] = A[v, j, i], exchanging the two momentum components."""
    ny, nx = A.shape[1], A.shape[2]
    nb_ = (nx + 7) // 8  # small blocks: power-of-two sizes would otherwise fight over cache lines
    for b in nb.prange(nb_):
        for v in range(5):
            t = (0, 2, 1, 3, 4)[v] if swap else v
            for j in range(ny):
                for i in range(8 * b, min(8 * b + 8, nx)):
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
            if not s < 1e300:
                return False
    return True


class CpuBackend:
    name = "CPU"

    def __init__(self, s):
        self.s = s
        self.U = np.zeros((5, s.ny, s.nx))
        self.T = np.zeros((5, s.nx, s.ny))
        self.set_mask(s.mask)
        nt = max(1, nb.get_num_threads())
        self.work = np.zeros((nt, 36, max(s.nx, s.ny) + 2 * NG + 2))
        self.flip = False
        self.speed = s.c0
        self.saved = None

    @property
    def device(self):
        return f"CPU, {self.work.shape[0]} threads"

    def set_mask(self, mask):
        self.mask = np.ascontiguousarray(mask.astype(np.int32))
        self.maskT = np.ascontiguousarray(self.mask.T)
        self.probe_ij = None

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
        s = self.s
        out = np.empty((len(sources), len(probes), 5))
        k = dt / s.dx
        sp = np.zeros(self.work.shape[0])
        one = np.ones(1)
        bx, by = s.bc[:2], s.bc[2:]
        for n, src in enumerate(sources):
            srcT = src[:, [0, 2, 1, 3, 4]] if len(src) else src
            for d in ((1, 0) if self.flip else (0, 1)):
                if d == 0:
                    sweep(self.U, self.mask, src, k, s.dx, s.gamma, s.rho0, s.p0, s.mu, s.kappa, bx[0], bx[1], one, False, s.slip, self.work, sp)
                else:
                    transpose(self.U, self.T, True)
                    sweep(self.T, self.maskT, srcT, k, s.dx, s.gamma, s.rho0, s.p0, s.mu, s.kappa, by[0], by[1], s.rf, s.axisymmetric, s.slip, self.work, sp)
                    transpose(self.T, self.U, True)
            self.flip = not self.flip
            if damping is not None:
                damp(self.U, damping)
            for q, (i, j) in enumerate(probes):
                out[n, q] = self.U[:, j, i]
        self.speed = float(sp.max()) if finite(self.U) else np.nan
        return out
