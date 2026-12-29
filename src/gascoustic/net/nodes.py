"""Compiled kernels, part 2: what happens where pipes end.

Every pipe end hands over the state its outgoing wave carries; the node decides the pressure and
flow that wave meets. All relations are the full nonlinear ones (shock/rarefaction jump across the
wave, compressible nozzle flow, choking) and reduce to linear acoustics for small signals.
"""
from math import exp, log, pi, sqrt

import numba as nb
import numpy as np

from .._jit import FAST, INLINE
from .flow import gas, temperature
from .layout import *  # noqa: F401,F403
from .machines import blower, compressor, inject, orifice_mdot, speaker, turbine


PINK = 0.843  # scales three first-order filters, eight apart, to a flat spectrum per octave (+/- 0.5 dB)
JET_K = 0.07  # turbulence energy of a breaking jet over the square of its excess speed (u'/v = 0.21)


@nb.njit(**INLINE)
def wave_jump(dv, Zc, pb, k):
    """Pressure rise that changes the velocity behind the end wave by dv (two-shock relation).

    Exact for shocks, third-order accurate for rarefactions, and equal to rho c dv for sound.
    """
    B = (Zc * dv) ** 2
    b = B * k / pb
    x = 0.5 * (b + sqrt(b * b + 4.0 * B)) if dv > 0 else 0.5 * (b - sqrt(b * b + 4.0 * B))
    return max(x, -0.95 * pb)


@nb.njit(**FAST)
def port_solve(p0, T0, R0, cp0, a, kin, ZA, rb, vb, pb, cb, Rb, cpb):
    """Match one pipe end to a reservoir through an opening of a = A_eff/A_pipe.

    (rb, vb, pb, cb): state carried to the end by the pipe, vb positive into the pipe.
    ZA: radiation resistance per unit outflow velocity (open ends). Returns (v, p*, rho*).
    """
    Zc = rb * cb
    k = 0.5 + 0.5 * pb / (rb * cb * cb)
    if a < 1e-5:  # closed: a rigid wall
        x = wave_jump(-vb, Zc, pb, k)
        return 0.0, pb + x, 1.0 / (1.0 / rb - (x / (Zc * Zc * (1 + k * x / pb))))
    x0 = wave_jump(-vb, Zc, pb, k)  # pressure if the gas at the end were brought to rest
    if pb + x0 < p0:  # --- reservoir -> pipe
        ai = a / sqrt(1.0 + kin * a * a)
        r0 = p0 / (R0 * T0)
        W = Zc
        kq = 0.5 * r0 / (ai * ai)
        X = p0 - pb + W * vb
        v = 0.0
        if X > 0.0:
            B = W + ZA
            v = 2.0 * X / (B + sqrt(B * B + 4.0 * kq * X))
        ps = pb + Zc * (v - vb)
        g1 = R0 / cp0
        g = 1.0 / (1.0 - g1)
        if (abs(v) < 0.12 * cb and abs(ps - pb) < 0.04 * pb and p0 - ps < 0.04 * p0
                and v < 0.12 * ai * sqrt(g * R0 * T0)):
            return v, ps, ps / (R0 * (T0 - 0.5 * v * v / cp0))
        zc = 2.0 / (g + 1.0)
        prc = exp(log(zc) / g1)
        vs = sqrt(2.0 * cp0 * T0 * (1.0 - zc))
        lo, hi, flo, fhi = 0.0, vs, 1.0, 0.0
        x_ = vs
        root = vs
        side = 0
        for it in range(40):
            ps = pb + wave_jump(x_ - vb, Zc, pb, k)
            P0 = p0 - ZA * x_
            if ps >= P0:
                G = 0.0
            else:
                z = exp(g1 * log(ps / P0))
                pr = ps / P0
                if z < zc:
                    z, pr = zc, prc
                G = ai * P0 * pr / (R0 * T0 * z) * sqrt(2.0 * cp0 * T0 * (1.0 - z))
            f = G - ps / (R0 * (T0 - 0.5 * x_ * x_ / cp0)) * x_
            if it == 0:
                if f >= 0.0:  # the nozzle can feed more than the pipe can swallow: sonic entry
                    rs = G / vs
                    return vs, rs * R0 * T0 * zc, rs
                fhi = f
                P0 = p0
                z = exp(g1 * log(max(pb + x0, 1e-3 * p0) / P0))
                pr = max(pb + x0, 1e-3 * p0) / P0
                if z < zc:
                    z, pr = zc, prc
                flo = ai * P0 * pr / (R0 * T0 * z) * sqrt(2.0 * cp0 * T0 * (1.0 - z))
                x_ = min(max(v, 0.02 * vs), 0.98 * vs)
                continue
            if f > 0.0:
                lo, flo = x_, f
                if side == 1:
                    fhi *= 0.5
                side = 1
            else:
                hi, fhi = x_, f
                if side == -1:
                    flo *= 0.5
                side = -1
            root = x_
            new = (lo * fhi - hi * flo) / (fhi - flo)
            if abs(new - x_) < 1e-5 * vs or hi - lo < 1e-5 * vs:
                root = new
                break
            x_ = new
        ps = pb + wave_jump(root - vb, Zc, pb, k)
        return root, ps, ps / (R0 * (T0 - 0.5 * root * root / cp0))
    # --- pipe -> reservoir
    wb = -vb
    g1 = Rb / cpb
    g = 1.0 / (1.0 - g1)
    if wb >= cb and a > 0.98:  # supersonic exit: nothing outside can be felt unless a shock enters
        push = p0 - pb
        if push <= 0.0 or cb * sqrt(1.0 + k * push / pb) < wb:
            return vb, pb, rb
    X = pb + Zc * wb - p0
    kq = 0.5 * rb * max(1.0 / (a * a) - 1.0, 0.0)
    B = Zc + ZA
    w = 2.0 * X / (B + sqrt(B * B + 4.0 * kq * max(X, 0.0))) if X > 0 else 0.0
    x = Zc * (wb - w)
    quick = w < 0.12 * a * cb and abs(x) < 0.04 * pb
    if not quick:
        # largest outflow: end pressure equals the reservoir's, or sonic exit
        lo = 0.0
        hi = max(((g - 1.0) * wb + 2.0 * cb) / (g + 1.0), 1e-6)
        flo, fhi = -1.0, 1.0
        x_ = hi
        root = hi
        side = 0
        for it in range(40):
            j = wave_jump(wb - x_, Zc, pb, k)
            ps = pb + j
            rs = 1.0 / (1.0 / rb - j / (Zc * Zc * (1.0 + k * j / pb)))
            Ts = ps / (rs * Rb)
            Tt = Ts + 0.5 * x_ * x_ / cpb
            pn = p0 + ZA * x_
            zs = Ts / Tt
            z = exp(g1 * log(pn / ps)) * zs
            zc = 2.0 / (g + 1.0)
            if z >= 1.0:
                G = 0.0
            else:
                pt = ps * exp(-log(zs) / g1)  # stagnation pressure in the pipe
                if z < zc:
                    z = zc
                    pthr = pt * exp(log(zc) / g1)
                else:
                    pthr = pn
                G = a * pthr / (Rb * Tt * z) * sqrt(2.0 * cpb * Tt * (1.0 - z))
            f = rs * x_ - G
            if it == 0:
                if f <= 0.0:
                    root = hi
                    break
                fhi = f
                flo = -a * rb * cb
                x_ = min(max(w, 1e-4 * cb), 0.98 * hi)
                continue
            if f > 0.0:
                hi, fhi = x_, f
                if side == -1:
                    flo *= 0.5
                side = -1
            else:
                lo, flo = x_, f
                if side == 1:
                    fhi *= 0.5
                side = 1
            root = x_
            new = (lo * fhi - hi * flo) / (fhi - flo)
            if abs(new - x_) < 1e-5 * cb or hi - lo < 1e-5 * cb:
                root = new
                break
            x_ = new
        w = root
        x = wave_jump(wb - w, Zc, pb, k)
    return -w, pb + x, 1.0 / (1.0 / rb - x / (Zc * Zc * (1.0 + k * x / pb)))


@nb.njit(**INLINE)
def rad_begin(rad, q, dt):
    """Radiation load p = Z0 U + H for this step (second-order model of Silva et al. 2009,
    integrated with the trapezoidal rule)."""
    h = dt / rad[q, R_TAU]
    n1, b1, d2 = rad[q, R_N1], rad[q, R_D1] + rad[q, R_N1], rad[q, R_D2]
    w, v = rad[q, R_W], rad[q, R_V]
    den = 1.0 + h * b1 / (2 * d2) + h * h / (2 * d2)
    al = h / (2 * d2) / den
    be = (v * (1.0 - h * b1 / (2 * d2) - h * h / (2 * d2)) + h * rad[q, R_UPREV] / (2 * d2)
          - 2 * h * w / d2) / den
    Z = rad[q, R_Z]
    rad[q, R_Z0] = Z * (1.0 - (h + 2 * n1) * al)
    rad[q, R_H] = -Z * (2 * w + h * v + (h + 2 * n1) * be)


@nb.njit(**INLINE)
def rad_end(rad, q, dt, U):
    h = dt / rad[q, R_TAU]
    b1, d2 = rad[q, R_D1] + rad[q, R_N1], rad[q, R_D2]
    w, v = rad[q, R_W], rad[q, R_V]
    den = 1.0 + h * b1 / (2 * d2) + h * h / (2 * d2)
    vn = (v * (1.0 - h * b1 / (2 * d2) - h * h / (2 * d2)) + h * (rad[q, R_UPREV] + U) / (2 * d2)
          - 2 * h * w / d2) / den
    rad[q, R_W] = w + 0.5 * h * (v + vn)
    rad[q, R_V] = vn
    rad[q, R_UPREV] = U


@nb.njit(**INLINE)
def neck_begin(m, k, dt):
    """Half-step response of a lumped neck: mdot = alpha + beta (pa - pb)."""
    ki, kf, nf = m.necks_i, m.necks_f, m.nodes_f
    a, b, kind, valve = ki[k, K_A], ki[k, K_B], ki[k, K_KIND], ki[k, K_VALVE]
    pa, pb = nf[a, NF_PBAR], nf[b, NF_PBAR]
    if kind == NK_BLOWER:
        blower(m, k, ki[k, K_MACH], dt)
        return
    if kind == NK_SPEAKER:
        speaker(m, k, dt)
        return
    area = kf[k, KF_AREA]
    if valve >= 0:
        area = m.valves_f[valve, VF_NOW]
        m.valves_f[valve, VF_DP], m.valves_f[valve, VF_PSIDE], m.valves_f[valve, VF_CSIDE] = pa - pb, pa, pb
    kf[k, KF_AEFF] = area
    if area < 1e-10:
        kf[k, KF_ALPHA] = kf[k, KF_BETA] = kf[k, KF_MDOT] = 0.0
        return
    rz = 0.0
    H = 0.0
    if ki[k, K_RAD] >= 0:
        rad_begin(m.rad, ki[k, K_RAD], dt)
        rz, H = m.rad[ki[k, K_RAD], R_Z0], m.rad[ki[k, K_RAD], R_H] * ki[k, K_OPEN]
    md = kf[k, KF_MDOT]
    push, slope = 0.0, 0.0
    if kind == NK_COMPRESSOR:
        push, slope = compressor(m, k, ki[k, K_MACH], dt)
    src = kf[k, KF_DP] + kf[k, KF_NOISE] - H + push
    dp = pa - pb + src
    fwd = (md > 0.0) if abs(md) > 1e-12 else (dp > 0.0)
    up, dn = (a, b) if fwd else (b, a)
    cd = kf[k, KF_CDF] if fwd else kf[k, KF_CDR]
    rho = nf[up, NF_P] / (nf[up, NF_R] * nf[up, NF_T])
    kf[k, KF_RHO] = rho
    # Pressure loss: the jet keeps what it does not lose by widening again (Borda-Carnot). Pipes that
    # run straight in and out bring and keep their dynamic pressure; volumes and the open air do not.
    ia, ib = (kf[k, KF_INA], kf[k, KF_INB]) if fwd else (kf[k, KF_INB], kf[k, KF_INA])
    jet = 1.0 / (cd * area)
    loss = ib * ib - ia * ia + (jet - ib) * (jet - ib)
    kap = 0.5 / rho * max(loss, 0.02 * jet * jet)
    pu, pd = nf[up, NF_PBAR], nf[dn, NF_PBAR]
    if kind == NK_TURBINE:
        kap = turbine(m, k, ki[k, K_MACH], pu, pd, nf[up, NF_T], nf[up, NF_R], nf[up, NF_CP])
    elif kind != NK_COMPRESSOR and pu - pd > 0.03 * pu and jet > 1.8 * max(ia, ib):  # compressible, perhaps choked
        q = orifice_mdot(cd * area, pu, nf[up, NF_T], nf[up, NF_R], nf[up, NF_CP], pd)
        kap = (pu - pd) / (q * q)
    elif kind == NK_COMPRESSOR:
        kap = 0.0  # the map already contains the losses
    Rl = rz / rho + kf[k, KF_RV]
    h = 0.5 * dt * area / kf[k, KF_LEN]
    # implicit half step for the mid-step flow: x + h (kap |x| x + (Rl - slope) x) = md + h (dp - slope md)
    c1 = max(1.0 + h * (Rl - slope), 0.2)
    src -= slope * md
    rhs = md + h * (pa - pb + src)
    x = 2.0 * abs(rhs) / (c1 + sqrt(c1 * c1 + 4.0 * h * kap * abs(rhs)))
    den = c1 + h * kap * x
    kf[k, KF_KAPPA] = h * kap * x
    kf[k, KF_ALPHA] = (md + h * src) / den
    kf[k, KF_BETA] = h / den


@nb.njit(**INLINE)
def add_flow(nf, n, dm, dh, d1, d2):
    nf[n, NF_DM] += dm
    nf[n, NF_DE] += dh
    nf[n, NF_DM1] += d1
    nf[n, NF_DM2] += d2


@nb.njit(**FAST)
def enthalpy(TH, T, y1, y2):
    R, cv, e = gas(TH, T, y1, y2)
    return e + R * T


@nb.njit(**FAST)
def temperature_h(TH, h, y1, y2, T):
    """Invert h(T) by Newton iteration."""
    for _ in range(12):
        R, cv, e = gas(TH, T, y1, y2)
        dT = (h - e - R * T) / (cv + R)
        T = min(max(T + dT, 0.4 * T), 2.5 * T)
        if abs(dT) < 1e-8 * T:
            break
    return max(T, 60.0)


@nb.njit(**INLINE)
def put_flux(m, e, v, ps, rs, h0, z1, z2, Ts, tk):
    """Store the flux through pipe end e; returns the mass flow into the node."""
    W, pi_, pf = m.W, m.ports_i, m.ports_f
    fc, s = pi_[e, PI_FACE], pi_[e, PI_SIGN]
    q = pf[e, PF_SHARE]  # 1, unless several volumes share the pipe end
    keep = 0.0 if q >= 1.0 else 1.0
    fm = rs * v * q
    W[W_F, fc] = keep * W[W_F, fc] + s * fm
    W[W_F + 1, fc] = keep * W[W_F + 1, fc] + fm * v + ps * q
    W[W_F + 2, fc] = keep * W[W_F + 2, fc] + s * fm * h0
    W[W_F + 3, fc] = keep * W[W_F + 3, fc] + s * fm * z1
    W[W_F + 4, fc] = keep * W[W_F + 4, fc] + s * fm * z2
    W[W_F + 5, fc] = keep * W[W_F + 5, fc] + s * fm * tk
    W[W_PS, fc] = keep * W[W_PS, fc] + ps * q
    md = -fm * pf[e, PF_A]
    pf[e, PF_MDOT], pf[e, PF_V], pf[e, PF_PS], pf[e, PF_T] = md, v, ps, Ts
    return md


@nb.njit(**INLINE)
def ports_answer(m, e0, e1, pbar, T0, R0, cp0):
    """Pipe ends at a junction answer to its pressure p with mdot_in = num - den p."""
    W, pi_, pf = m.W, m.ports_i, m.ports_f
    num = den = 0.0
    for e in range(e0, e1):
        i, s = pi_[e, PI_CELL], pi_[e, PI_SIGN]
        row = W_R if s > 0 else W_L
        rb, vb, pb, cb = W[row, i], s * W[row + 1, i], W[row + 2, i], W[W_C, i]
        Zc = rb * cb
        kk = 0.5 + 0.5 * pb / (rb * cb * cb)
        ps = pbar + pf[e, PF_JUMP]
        W2 = Zc * Zc * max(1.0 + kk * (ps / pb - 1.0), 0.1)
        Wv = sqrt(W2)
        v = vb + (ps - pb) / Wv
        if v > 0.0:
            rho = ps / (R0 * max(T0 - 0.5 * v * v / cp0, 0.5 * T0))
        else:
            rho = 1.0 / (1.0 / rb - (ps - pb) / W2)
        a = pf[e, PF_A] * rho
        num += a * ((pb - pf[e, PF_JUMP]) / Wv - vb)
        den += a / Wv
    return num, den


@nb.njit(**INLINE)
def necks_answer(m, n, skip):
    """The same for the necks of node n: they answer with mdot = alpha + beta (pa - pb)."""
    nf = m.nodes_f
    num = den = 0.0
    for j in range(m.nodes_i[n, NI_K0], m.nodes_i[n, NI_K0] + m.nodes_i[n, NI_NK]):
        k = m.nk_list[j]
        if k == skip:
            continue
        al, be = m.necks_f[k, KF_ALPHA], m.necks_f[k, KF_BETA]
        if m.necks_i[k, K_A] == n:
            num -= al - be * nf[m.necks_i[k, K_B], NF_PBAR]
        else:
            num += al + be * nf[m.necks_i[k, K_A], NF_PBAR]
        den += be
    return num, den


@nb.njit(**INLINE)
def storage(m, n, dt):
    """Mass admittance of the gas stored in a junction with volume."""
    nf = m.nodes_f
    if nf[n, NF_V] <= 0.0:
        return 0.0
    g0 = nf[n, NF_CP] / (nf[n, NF_CP] - nf[n, NF_R])
    return nf[n, NF_V] / (g0 * nf[n, NF_R] * nf[n, NF_T] * 0.55 * dt)


@nb.njit(**INLINE)
def one_side(m, k, n, dt):
    """Pressure junction n would have without neck k, and how much it rises per kg/s fed in."""
    nf, ni = m.nodes_f, m.nodes_i
    num, den = ports_answer(m, ni[n, NI_P0], ni[n, NI_P0] + ni[n, NI_NP], nf[n, NF_PBAR], nf[n, NF_T], nf[n, NF_R], nf[n, NF_CP])
    a, b = necks_answer(m, n, k)
    c = storage(m, n, dt)
    den += b + c
    return (num + a + c * nf[n, NF_P]) / den, 1.0 / den


@nb.njit(**INLINE)
def neck_between_junctions(m, k, dt):
    """Both ends of the neck react at once. Solve for its flow, then freeze it, so that the two
    junctions see the same number and no mass is lost."""
    pa, ya = one_side(m, k, m.necks_i[k, K_A], dt)
    pb, yb = one_side(m, k, m.necks_i[k, K_B], dt)
    al, be = m.necks_f[k, KF_ALPHA], m.necks_f[k, KF_BETA]
    m.necks_f[k, KF_ALPHA] = (al + be * (pa - pb)) / (1.0 + be * (ya + yb))
    m.necks_f[k, KF_BETA] = 0.0


@nb.njit(**INLINE)
def junction(m, n, dt):
    """Join any number of pipe ends (and necks) at one point.

    One static pressure is found such that everything flowing in flows out again; the outflow
    carries the mixed enthalpy and composition of the inflow. No mass is stored, so a junction of
    equal pipes is acoustically invisible. If the node was given a real volume, its compressibility
    is included and its contents are stored.
    """
    W, TH, nf, pi_, pf = m.W, m.TH, m.nodes_f, m.ports_i, m.ports_f
    e0 = m.nodes_i[n, NI_P0]
    e1 = e0 + m.nodes_i[n, NI_NP]
    k0 = m.nodes_i[n, NI_K0]
    k1 = k0 + m.nodes_i[n, NI_NK]
    pn = nf[n, NF_P]
    stored = nf[n, NF_V] > 0.0
    T0, R0, cp0 = nf[n, NF_T], nf[n, NF_R], nf[n, NF_CP]
    g0 = cp0 / (cp0 - R0)
    Y0 = storage(m, n, dt)
    num0, den0 = necks_answer(m, n, -1)
    num0, den0 = num0 + Y0 * pn, den0 + Y0
    for e in range(e0, e1):
        pf[e, PF_JUMP] = pf[e, PF_DELTA] + pf[e, PF_NOISE]
    pbar = nf[n, NF_PBAR]
    for _ in range(12):
        num, den = ports_answer(m, e0, e1, pbar, T0, R0, cp0)
        new = max((num0 + num) / (den0 + den), 0.02 * pn)
        done = abs(new - pbar) < 1e-7 * pn  # the outflow is rescaled below, so mass closes exactly
        pbar = new
        if done:
            break
    nf[n, NF_PBAR] = pbar

    # everything that flows in
    mi = hi = z1i = z2i = ki = 0.0
    mo = 0.0
    for e in range(e0, e1):
        i, s = pi_[e, PI_CELL], pi_[e, PI_SIGN]
        row = W_R if s > 0 else W_L
        rb, vb, pb, cb = W[row, i], s * W[row + 1, i], W[row + 2, i], W[W_C, i]
        Zc = rb * cb
        kk = 0.5 + 0.5 * pb / (rb * cb * cb)
        ps = pbar + pf[e, PF_JUMP]
        W2 = Zc * Zc * max(1.0 + kk * (ps / pb - 1.0), 0.1)
        v = vb + (ps - pb) / sqrt(W2)
        if v <= 0.0:
            y1, y2 = W[row + 3, i], W[row + 4, i]
            rs = 1.0 / (1.0 / rb - (ps - pb) / W2)
            if -vb >= cb and (ps <= pb or sqrt(W2) / rb < -vb):
                v, ps, rs = vb, pb, rb  # supersonic arrival
            Ts = ps / (rs * (TH[0, 12] + y1 * TH[1, 12] + y2 * TH[2, 12]))
            h0 = enthalpy(TH, Ts, y1, y2) + 0.5 * v * v
            tk = m.S[TKE, i] / m.S[RHO, i]
            md = put_flux(m, e, v, ps, rs, h0, y1, y2, Ts, tk)
            mi += md
            ki += md * tk
            hi += md * h0
            z1i += md * y1
            z2i += md * y2
        else:
            vs = sqrt(2.0 * g0 * R0 * T0 / (g0 + 1.0))
            if v > vs:  # the branch chokes
                v = vs
                ps = pb + wave_jump(v - vb, Zc, pb, kk)
            rs = ps / (R0 * (T0 - 0.5 * v * v / cp0))
            pf[e, PF_V], pf[e, PF_PS], pf[e, PF_MDOT], pf[e, PF_T] = v, ps, -rs * v * pf[e, PF_A], T0
            mo += rs * v * pf[e, PF_A]
    nout = 0.0  # neck flow leaving
    for j in range(k0, k1):
        k = m.nk_list[j]
        a, b = m.necks_i[k, K_A], m.necks_i[k, K_B]
        x = m.necks_f[k, KF_ALPHA] + m.necks_f[k, KF_BETA] * (nf[a, NF_PBAR] - nf[b, NF_PBAR])
        x = x if a == n else -x  # positive: leaving this junction
        other = b if a == n else a
        if x < 0.0:
            h0 = enthalpy(TH, nf[other, NF_T], nf[other, NF_Y1], nf[other, NF_Y2]) + m.necks_f[k, KF_DH]
            mi -= x
            w = min(x / (max(m.necks_f[k, KF_RHO], 0.05) * max(m.necks_f[k, KF_AEFF], 1e-8)), 400.0)
            ki -= x * JET_K * w * w
            hi -= x * h0
            z1i -= x * nf[other, NF_Y1]
            z2i -= x * nf[other, NF_Y2]
        else:
            nout += x
    if not stored and nout > 0.0 and (mo <= 1e-12 or mi < nout):
        # A neck is the only way on, or wants more than arrives (pipes choke): it can only pass on what comes in.
        s = mi / nout
        for j in range(k0, k1):
            k = m.nk_list[j]
            a, b = m.necks_i[k, K_A], m.necks_i[k, K_B]
            flow = m.necks_f[k, KF_BETA] * (nf[a, NF_PBAR] - nf[b, NF_PBAR])
            x = m.necks_f[k, KF_ALPHA] + flow
            if (x if a == n else -x) > 0.0:
                m.necks_f[k, KF_ALPHA] = s * x - flow
        nout = mi
    if m.nodes_i[n, NI_FUEL] >= 0:
        j = m.nodes_i[n, NI_FUEL]
        x = inject(m, j, mi - z1i - z2i, z2i, dt)
        mi += x
        z2i += x
        hi += x * m.inj_f[j, JF_HV]
    nf[n, NF_K] = ki / mi if mi > 1e-12 else 0.0
    if stored:
        add_flow(nf, n, mi, hi, z1i, z2i)
        h0, z1, z2, f = enthalpy(TH, T0, nf[n, NF_Y1], nf[n, NF_Y2]), nf[n, NF_Y1], nf[n, NF_Y2], 1.0
    elif mi > 1e-12:
        h0, z1, z2 = hi / mi, z1i / mi, z2i / mi
        f = max(mi - nout, 0.0) / mo if mo > 1e-12 else 1.0  # closes the balance to round-off
        T0 = temperature_h(TH, h0, z1, z2, T0)
        R0, cv, _ = gas(TH, T0, z1, z2)
        nf[n, NF_T], nf[n, NF_R], nf[n, NF_CP], nf[n, NF_Y1], nf[n, NF_Y2] = T0, R0, cv + R0, z1, z2
        nf[n, NF_P] = pbar
    else:
        h0, z1, z2, f = enthalpy(TH, T0, nf[n, NF_Y1], nf[n, NF_Y2]), nf[n, NF_Y1], nf[n, NF_Y2], 1.0
        nf[n, NF_P] = pbar
    for e in range(e0, e1):
        if pf[e, PF_MDOT] < 0.0 or (pf[e, PF_V] > 0.0):
            v, ps = pf[e, PF_V], pf[e, PF_PS]
            md = put_flux(m, e, v, ps, -pf[e, PF_MDOT] / (v * pf[e, PF_A]) * f, h0, z1, z2, T0, nf[n, NF_K])
            if stored:
                add_flow(nf, n, md, md * h0, md * z1, md * z2)

    # momentum carried across: jets keep their direction (ejector effect, Borda-Carnot recovery)
    out = 1e-12
    slow = 0.0
    for e in range(e0, e1):
        out += max(-pf[e, PF_MDOT], 0.0)
        slow += max(-pf[e, PF_MDOT], 0.0) * pf[e, PF_V]
    slow /= out
    for e in range(e0, e1):  # what a stream loses by slowing down becomes turbulence in the next step
        if pf[e, PF_MDOT] > 0.0 and mi > 1e-12:
            w = max(-pf[e, PF_V] - slow, 0.0)
            nf[n, NF_K] += pf[e, PF_MDOT] / mi * JET_K * w * w
    for e in range(e0, e1):
        tgt = 0.0
        if pf[e, PF_MDOT] < 0.0 and (e1 - e0 > 1 or k1 == k0):  # a neck that feeds one pipe blows straight into it
            mo = -pf[e, PF_MDOT]
            arr = 0.0
            for q in range(e0, e1):
                if pf[q, PF_MDOT] > 0.0:
                    c = -(pf[e, PF_NX] * pf[q, PF_NX] + pf[e, PF_NY] * pf[q, PF_NY]
                          + pf[e, PF_NZ] * pf[q, PF_NZ])
                    arr += pf[q, PF_MDOT] * -pf[q, PF_V] * max(c, 0.0)
            tgt = (arr * mo / out - mo * pf[e, PF_V]) / pf[e, PF_A]
        pf[e, PF_DELTA] += 0.2 * (tgt - pf[e, PF_DELTA])


@nb.njit(**INLINE)
def share_ends(m):
    """Pipe ends that face several volumes at once are split in proportion to the open areas."""
    pi_, pf = m.ports_i, m.ports_f
    np_ = pi_.shape[0]
    for e in range(np_):
        g = pi_[e, PI_GROUP]
        if g < 0:
            continue
        tot, first = 0.0, True
        for k in range(np_):
            if pi_[k, PI_GROUP] == g:
                tot += m.valves_f[pi_[k, PI_VALVE], VF_NOW]
                first = first and k >= e
        own = m.valves_f[pi_[e, PI_VALVE], VF_NOW]
        pf[e, PF_SHARE] = own / tot * 0.999999 if tot > 1e-9 else (0.999999 if first else 0.0)
        for v in range(7):
            m.W[W_F + v, pi_[e, PI_FACE]] = 0.0  # fluxes are summed up (W_PS follows the fluxes)


@nb.njit(**INLINE)
def fed(m, n):
    """Are all junctions that push gas into junction n through a neck already worked out?"""
    for j in range(m.nodes_i[n, NI_K0], m.nodes_i[n, NI_K0] + m.nodes_i[n, NI_NK]):
        k = m.nk_list[j]
        first = m.necks_i[k, K_A] == n
        o = m.necks_i[k, K_B] if first else m.necks_i[k, K_A]
        if m.nodes_f[o, NF_DONE] == 0.0 and (m.necks_f[k, KF_ALPHA] < 0.0) == first and m.necks_f[k, KF_ALPHA] != 0.0:
            return False
    return True


@nb.njit(**FAST)
def couple(m, dt):
    """Fluxes at all pipe ends and through all necks; accumulates the balances of all nodes."""
    W, TH = m.W, m.TH
    ni, nf, pi_, pf = m.nodes_i, m.nodes_f, m.ports_i, m.ports_f
    if m.amb[8] > 0.0:
        share_ends(m)
    for n in range(ni.shape[0]):
        nf[n, NF_DM] = nf[n, NF_DE] = nf[n, NF_DM1] = nf[n, NF_DM2] = 0.0
        if ni[n, NI_KIND] == N_VOLUME:
            nf[n, NF_PBAR] = max(nf[n, NF_P] + 0.5 * dt * nf[n, NF_PDOT], 0.2 * nf[n, NF_P])
        elif ni[n, NI_KIND] == N_ATMOSPHERE:
            nf[n, NF_PBAR] = nf[n, NF_P]
    for k in range(m.necks_i.shape[0]):
        neck_begin(m, k, dt)
        a, b = m.necks_i[k, K_A], m.necks_i[k, K_B]
        if ni[a, NI_KIND] == N_JUNCTION and ni[b, NI_KIND] == N_JUNCTION:
            neck_between_junctions(m, k, dt)
    # junctions that feed others through a neck come first: what they can deliver is what the others get
    left = 0
    for n in range(ni.shape[0]):
        nf[n, NF_DONE] = 0.0 if ni[n, NI_KIND] == N_JUNCTION else 1.0
        left += ni[n, NI_KIND] == N_JUNCTION
    while left > 0:
        before = left
        for n in range(ni.shape[0]):
            if nf[n, NF_DONE] == 0.0 and fed(m, n):
                junction(m, n, dt)
                nf[n, NF_DONE] = 1.0
                left -= 1
        if left == before:  # a ring of necks: begin somewhere
            for n in range(ni.shape[0]):
                if nf[n, NF_DONE] == 0.0:
                    junction(m, n, dt)
                    nf[n, NF_DONE] = 1.0
                    left -= 1
                    break

    for e in range(pi_.shape[0]):
        i, s, n = pi_[e, PI_CELL], pi_[e, PI_SIGN], pi_[e, PI_NODE]
        if ni[n, NI_KIND] == N_JUNCTION:
            continue
        row = W_R if s > 0 else W_L
        rb, vb, pb, cb = W[row, i], s * W[row + 1, i], W[row + 2, i], W[W_C, i]
        y1, y2 = W[row + 3, i], W[row + 4, i]
        Rb = TH[0, 12] + y1 * TH[1, 12] + y2 * TH[2, 12]
        kind = ni[n, NI_KIND]
        A = pf[e, PF_A]
        T0, R0, cp0, y10, y20 = (nf[n, NF_T], nf[n, NF_R], nf[n, NF_CP], nf[n, NF_Y1], nf[n, NF_Y2])
        valve = pi_[e, PI_VALVE]
        if kind == N_WALL or (valve >= 0 and m.valves_f[valve, VF_NOW] < 1e-5 * A * max(pf[e, PF_SHARE], 1e-6)):
            # closed: nothing passes, the wave is reflected
            v, ps, rs = port_solve(pb, 300.0, 287.0, 1000.0, 0.0, 0.0, 0.0, rb, vb, pb, cb, Rb, 1000.0)
            if valve >= 0:
                m.valves_f[valve, VF_DP] = (pb - nf[n, NF_PBAR]) if m.valves_f[valve, VF_GAIN] >= 0 else (nf[n, NF_PBAR] - pb)
            put_flux(m, e, 0.0, ps, rs, 0.0, 0.0, 0.0, T0, 0.0)
            continue
        s_ = 0.0
        if pf[e, PF_STRAT] > 0.0:
            # scavenging: a share s_ of the outflow is pure, hot burned gas that the fresh charge
            # pushes ahead of itself, for as long as the cylinder still holds some; the rest is
            # the average of what is in the cylinder
            s_ = pf[e, PF_STRAT] * min(y10 / 0.15, 1.0)
            # the fresh gas that stays behind cannot end up colder than 300 K
            Tburn = max(min(nf[n, NF_TBURN], (T0 - (1.0 - y10) * 300.0) / max(y10, 1e-3)), T0)
            hout = (1.0 - s_) * enthalpy(TH, T0, y10, y20) + s_ * enthalpy(TH, Tburn, 1.0, 0.0)
            y10, y20 = y10 + s_ * (1.0 - y10), (1.0 - s_) * y20
            T0 = (1.0 - s_) * T0 + s_ * Tburn
            R0 = TH[0, 12] + y10 * TH[1, 12] + y20 * TH[2, 12]
            cp0 = gas(TH, T0, y10, y20)[1] + R0
        Z0A = 0.0
        p0 = nf[n, NF_PBAR]
        q = pi_[e, PI_RAD]
        w = pi_[e, PI_LAT]
        if w >= 0:  # a chamber resolved in three dimensions: the pressure right here, and how it reacts
            p0 += m.win_f[w, GF_P] + 0.5 * dt * m.win_f[w, GF_R]
            Z0A = 0.5 * dt * cp0 / (cp0 - R0) * nf[n, NF_P] * m.win_f[w, GF_IV] * A
        if q >= 0:
            rad_begin(m.rad, q, dt)
            Z0A = m.rad[q, R_Z0] * A
            p0 += m.rad[q, R_H]
        a = 1.0
        if valve >= 0:
            m.valves_f[valve, VF_DP] = (pb - p0) if m.valves_f[valve, VF_GAIN] >= 0 else (p0 - pb)
            q_ = pf[e, PF_SHARE]
            a = min(m.valves_f[valve, VF_NOW] / (A * q_), 1.0) if q_ > 0.0 else 0.0
        Tb = pb / (rb * Rb)
        cvb = gas(TH, Tb, y1, y2)[1]
        v, ps, rs = port_solve(p0, T0, R0, cp0, a, pf[e, PF_KIN], Z0A, rb, vb, pb, cb, Rb, cvb + Rb)
        if q >= 0:
            rad_end(m.rad, q, dt, -v * A)
        ps += pf[e, PF_NOISE]
        if v > 0.0:
            z1, z2, Ts = y10, y20, T0
            h0 = hout if s_ > 0.0 else enthalpy(TH, T0, z1, z2)
            tk = 0.005 * v * v
            if valve >= 0 and a > 1e-5:  # the jet behind a valve breaks up into turbulence
                w_ = min(v / a, 700.0) - v
                tk += JET_K * w_ * w_
        else:
            z1, z2, Ts = y1, y2, ps / (rs * Rb)
            h0 = enthalpy(TH, Ts, y1, y2) + 0.5 * v * v
            tk = m.S[TKE, i] / m.S[RHO, i]
        mdot = put_flux(m, e, v, ps, rs, h0, z1, z2, Ts, tk)
        add_flow(nf, n, mdot, mdot * h0, mdot * z1, mdot * z2)
        if pi_[e, PI_LAT] >= 0:
            m.win_f[pi_[e, PI_LAT], GF_Q] += mdot
        j = pi_[e, PI_FUEL]
        if j >= 0 and mdot > 0.0:
            f = inject(m, j, mdot * (1.0 - z1 - z2), mdot * z2, dt)
            add_flow(nf, n, f, f * m.inj_f[j, JF_HV], 0.0, f)

    for k in range(m.necks_i.shape[0]):
        ki, kf = m.necks_i, m.necks_f
        if kf[k, KF_AEFF] < 1e-10:
            kf[k, KF_Q] = 0.0
            continue
        a, b = ki[k, K_A], ki[k, K_B]
        x = kf[k, KF_ALPHA] + kf[k, KF_BETA] * (nf[a, NF_PBAR] - nf[b, NF_PBAR])
        st = kf[k, KF_KAPPA]
        if ki[k, K_KIND] == NK_BLOWER or ki[k, K_KIND] == NK_SPEAKER:
            kf[k, KF_MDOT] = x  # prescribed, not accelerated
        else:
            th = 0.5 + 0.5 * st / (1.0 + st)  # midpoint rule, sliding to backward Euler when stiff
            kf[k, KF_MDOT] += (x - kf[k, KF_MDOT]) / th
        u = a if x > 0.0 else b
        h0 = enthalpy(TH, nf[u, NF_T], nf[u, NF_Y1], nf[u, NF_Y2])
        z1, z2 = nf[u, NF_Y1], nf[u, NF_Y2]
        h1 = h0 + kf[k, KF_DH]  # a machine adds or takes work on the way
        add_flow(nf, a, -x, -x * (h0 if x > 0.0 else h1), -x * z1, -x * z2)
        add_flow(nf, b, x, x * (h1 if x > 0.0 else h0), x * z1, x * z2)
        kf[k, KF_Q] = x * nf[u, NF_R] * nf[u, NF_T] / nf[u, NF_PBAR]
        kf[k, KF_PR] = nf[b, NF_PBAR] / nf[a, NF_PBAR]
        if ki[k, K_RAD] >= 0:
            rad_end(m.rad, ki[k, K_RAD], dt, kf[k, KF_Q] * ki[k, K_OPEN])


@nb.njit(**INLINE)
def junction_speed(m, n):
    """Mean speed at which gas leaves a junction."""
    x = y = 0.0
    for e in range(m.nodes_i[n, NI_P0], m.nodes_i[n, NI_P0] + m.nodes_i[n, NI_NP]):
        if m.ports_f[e, PF_MDOT] < 0.0:
            x -= m.ports_f[e, PF_MDOT]
            y -= m.ports_f[e, PF_MDOT] * m.ports_f[e, PF_V]
    return y / x if x > 1e-12 else 0.0


@nb.njit(**INLINE)
def drag_noise(f, k, j, ut, share, rho, c, z, D, gap, fdt):
    """Random pressure step (Pa) across a constriction, from the turbulence of its jet.

    The jet (speed ut, `share` of the duct's area) breaks up against walls and pushes on them: a
    dipole. At low Mach numbers its strength is 0.08 % of the dynamic pressure per third octave, up to
    a Strouhal number of 2.5 (Nelson & Morfey 1981, Oldham & Ukpoho 1990; the plane-wave part). Fast
    jets add 1e-4 M^3 of their kinetic power around 0.2 ut / gap (IEC 60534-8-3).
    f[k, j:j+4] holds the filters: three first-order ones make the flat spectrum, one the fast jet's.
    """
    x = np.random.standard_normal()
    q = 0.5 * rho * ut * ut
    fc = 2.5 * ut / max((1.0 - share) * 0.5 * D, 2e-3) + 1.0
    amp = 7.9e-4 * (1.0 - share) * q * sqrt(1.0 / (0.463 * fdt)) * PINK
    y = 0.0
    for i in range(3):
        g = 1.0 - exp(-2.0 * pi * min(fc * fdt, 2.0))
        f[k, j + i] += g * (x - f[k, j + i])
        y += amp / sqrt(fc) * f[k, j + i]
        fc *= 0.125
    mach = ut / c
    fc = 0.4 * ut / max(gap, 1e-4) + 1.0
    g = 1.0 - exp(-2.0 * pi * min(fc * fdt, 5.0))
    f[k, j + 3] += g * (x - f[k, j + 3])
    p2 = 1.0e-4 * mach * mach * mach * q * ut * share * z * min(0.318 / (fdt * fc), 1.0)
    return y + 2.0 * sqrt(p2 * (2.0 - g) / g) * f[k, j + 3]


@nb.njit(**FAST)
def flow_noise(m, fdt):
    """Turbulence noise of valves, throttles, sudden widenings and bends. m.amb[3] scales it."""
    pf, pi_, nf, kf, ki = m.ports_f, m.ports_i, m.nodes_f, m.necks_f, m.necks_i
    for e in range(pi_.shape[0]):
        k, n, i = pi_[e, PI_VALVE], pi_[e, PI_NODE], pi_[e, PI_CELL]
        A, v = pf[e, PF_A], pf[e, PF_V]
        z = m.S[RHO, i] * m.W[W_C, i]
        pf[e, PF_NOISE] = 0.0
        out = v > 0.0  # node -> pipe
        T = nf[n, NF_T] if out else m.S[TEM, i]
        c = sqrt(1.33 * nf[n, NF_R] * T)
        if k >= 0:
            a = min(m.valves_f[k, VF_NOW] / A, 1.0)
            if a < 1e-3 or a > 0.98:
                continue
            rho = max(nf[n, NF_P], pf[e, PF_PS]) / (nf[n, NF_R] * T) * 0.8
            ut = min(abs(pf[e, PF_MDOT]) / (rho * a * A), c)
            D = sqrt(4.0 * A / pi)
            pf[e, PF_NOISE] = 0.5 * m.amb[3] * drag_noise(pf, e, PF_NS, ut, a, rho, c, z, D, 0.25 * a * D, fdt)
        elif not out:
            loss = pf[e, PF_BEND]  # a bend acts like a constriction with the same pressure loss
            if m.nodes_i[n, NI_KIND] == N_JUNCTION:
                w = max(-v - junction_speed(m, n), 0.0) / max(-v, 1e-3)
                loss += w * w
            if loss > 1e-3 and -v > 1.0:
                s = 1.0 / (1.0 + sqrt(loss))
                ut = min(-v / s, c)
                D = sqrt(4.0 * A / pi)
                pf[e, PF_NOISE] = m.amb[3] * drag_noise(pf, e, PF_NS, ut, s, m.S[RHO, i], c, z, D, sqrt(s) * D, fdt)
    for k in range(ki.shape[0]):
        kf[k, KF_NOISE] = 0.0
        kind = ki[k, K_KIND]
        if (kind != NK_PLAIN and kind != NK_TURBINE) or ki[k, K_RAD] >= 0 or kf[k, KF_AEFF] < 1e-9:
            continue
        u = ki[k, K_A] if kf[k, KF_MDOT] > 0.0 else ki[k, K_B]
        T = nf[u, NF_T]
        c = sqrt(1.33 * nf[u, NF_R] * T)
        rho = max(kf[k, KF_RHO], 1e-3)
        area = kf[k, KF_AEFF]
        full = max(area, kf[k, KF_DUCT])
        ut = min(abs(kf[k, KF_MDOT]) / (0.8 * rho * area), c)
        kf[k, KF_NOISE] = m.amb[3] * drag_noise(kf, k, KF_NS, ut, area / full, rho, c, rho * c, sqrt(4.0 * full / pi), sqrt(area), fdt)


@nb.njit(**INLINE)
def node_state(m, n):
    """Pressure and temperature of a finite volume from its mass and energy."""
    nf = m.nodes_f
    ma = nf[n, NF_M]
    y1, y2 = nf[n, NF_M1] / ma, nf[n, NF_M2] / ma
    T = temperature(m.TH, nf[n, NF_E] / ma, y1, y2, nf[n, NF_T])
    R, cv, _ = gas(m.TH, T, y1, y2)
    nf[n, NF_Y1], nf[n, NF_Y2], nf[n, NF_T], nf[n, NF_R], nf[n, NF_CP] = y1, y2, T, R, cv + R
    nf[n, NF_P] = ma * R * T / nf[n, NF_V]


@nb.njit(**INLINE)
def inflow(m, n):
    """Air and fuel vapour streaming into a node, kg/s."""
    nf, air, fuel = m.nodes_f, 0.0, 0.0
    for e in range(m.nodes_i[n, NI_P0], m.nodes_i[n, NI_P0] + m.nodes_i[n, NI_NP]):
        md = m.ports_f[e, PF_MDOT]
        if md > 0.0:
            i = m.ports_i[e, PI_CELL]
            y1, y2 = m.W[W_Y1, i], m.W[W_Y2, i]
            air += md * (1.0 - y1 - y2)
            fuel += md * y2
    for j in range(m.nodes_i[n, NI_K0], m.nodes_i[n, NI_K0] + m.nodes_i[n, NI_NK]):
        k = m.nk_list[j]
        first = m.necks_i[k, K_A] == n
        x = -m.necks_f[k, KF_MDOT] if first else m.necks_f[k, KF_MDOT]
        if x > 0.0:
            o = m.necks_i[k, K_B] if first else m.necks_i[k, K_A]
            air += x * (1.0 - nf[o, NF_Y1] - nf[o, NF_Y2])
            fuel += x * nf[o, NF_Y2]
    return air, fuel


@nb.njit(**FAST)
def volumes(m, dt):
    """Mass, energy and species balances of plain volumes and junctions."""
    ni, nf = m.nodes_i, m.nodes_f
    for n in range(ni.shape[0]):
        kind = ni[n, NI_KIND]
        if (kind != N_VOLUME and kind != N_JUNCTION) or ni[n, NI_CYL] >= 0 or nf[n, NF_V] <= 0.0:
            continue
        p_old = nf[n, NF_P]
        q = nf[n, NF_HA] * (nf[n, NF_TW] - nf[n, NF_T])
        j = ni[n, NI_FUEL]
        if j >= 0 and kind == N_VOLUME:
            air, fuel = inflow(m, n)
            f = inject(m, j, air, fuel, dt)
            add_flow(nf, n, f, f * m.inj_f[j, JF_HV], 0.0, f)
        nf[n, NF_M] = max(nf[n, NF_M] + dt * nf[n, NF_DM], 1e-3 * nf[n, NF_M])
        nf[n, NF_E] += dt * (nf[n, NF_DE] + q) - nf[n, NF_PBAR] * nf[n, NF_DV]
        nf[n, NF_V] += nf[n, NF_DV]
        nf[n, NF_DV] = 0.0  # pistons add up their share again in the next step
        nf[n, NF_M1] = min(max(nf[n, NF_M1] + dt * nf[n, NF_DM1], 0.0), nf[n, NF_M])
        nf[n, NF_M2] = min(max(nf[n, NF_M2] + dt * nf[n, NF_DM2], 0.0), nf[n, NF_M])
        node_state(m, n)
        nf[n, NF_PDOT] = (nf[n, NF_P] - p_old) / dt


@nb.njit(**FAST)
def jets(m, dt, frame, ns):
    """Air-jet drive for flutes and organ pipes (Verge 1994, Fabre & Hirschberg 2000,
    Auvray et al. 2014). The jet is bent by the sound field at the slit, the bend grows while it
    drifts to the edge at 0.4 Uj, and the flow switching in and out of the pipe drives the window.
    """
    ki, kf, hist = m.necks_i, m.necks_f, m.hist
    L = hist.shape[1]
    for k in range(ki.shape[0]):
        if ki[k, K_KIND] != NK_JET:
            continue
        Wd, h, y0, b, vc = kf[k, KF_P1], kf[k, KF_P2], kf[k, KF_P3], 0.4 * kf[k, KF_P2], kf[k, KF_P4]
        Wd *= max(m.ctrl_f[ki[k, K_CTRL] + 1], 0.2)  # lips closer to (or further from) the edge
        a = ki[k, K_A]
        rho = m.nodes_f[a, NF_P] / (m.nodes_f[a, NF_R] * m.nodes_f[a, NF_T])
        blow = max(m.ctrl_f[ki[k, K_CTRL]] * kf[k, KF_P5], 0.0)
        Uj = sqrt(2.0 * blow / rho)
        v_ac = kf[k, KF_Q] / kf[k, KF_AREA]
        hist[k, frame % L] = v_ac
        if Uj < 1.0:
            kf[k, KF_DP] = 0.0
            kf[k, KF_S1] = 0.0
            continue
        # The jet spreads on its way, so waves shorter than about its own width stop growing: a
        # two-pole roll-off at 0.35 Uj/W. Its delay is taken out of the convection time.
        wc = 2.0 * pi * 0.35 * Uj / Wd
        tau = (Wd / (vc * Uj) - 2.0 / wc) / dt
        tau = min(max(tau, 1.0), L - 2.0)
        i = max(min(int(tau), L - 2), 1)
        f = tau - i
        vd = hist[k, (frame - i) % L] * (1.0 - f) + hist[k, (frame - i - 1) % L] * f
        q = 1.0 - exp(-wc * dt)
        kf[k, KF_P7] += q * (vd - kf[k, KF_P7])
        kf[k, KF_P8] += q * (kf[k, KF_P7] - kf[k, KF_P8])
        vd = kf[k, KF_P8]
        # breath turbulence: low-pass noise on the jet position
        kf[k, KF_S3] += (2.0 * np.random.random() - 1.0 - kf[k, KF_S3]) * min(1.0, dt * 6.0 * Uj / Wd)
        eta = h / Uj * vd * exp(0.3 * Wd / h) + kf[k, KF_P6] * h * kf[k, KF_S3]
        g = np.tanh((eta - y0) / b)
        flux = Uj * b * g
        # force the pressure source to be the rate of change of the switching jet flow
        kf[k, KF_DP] = rho * (4.0 / pi) * sqrt(2.0 * h * Wd) / Wd * (flux - kf[k, KF_S1]) / dt
        kf[k, KF_S1] = flux
        if kf[k, KF_S2] == 0.0:  # first frame after silence: no artificial kick
            kf[k, KF_DP] = 0.0
            kf[k, KF_S2] = 1.0


@nb.njit(**FAST)
def perforates(m, dt):
    """Hole flow between two pipes along their length (perforated muffler tubes).

    The gas plugs in the holes are so light that they equalise the pressures of the two cells many
    times per step. The velocity is therefore solved implicitly, including the pressure change it
    causes in both cells, which is stable for any porosity.
    """
    S, W, G, TH, pi_, pf = m.S, m.W, m.G, m.TH, m.perf_i, m.perf_f
    P = W[W_P]
    for j in range(pi_.shape[0]):  # pressures after the flux update
        for i in (pi_[j, HI_A], pi_[j, HI_B]):
            P[i] = S[TEM, i] * (S[RHO, i] * TH[0, 12] + S[SP1, i] * TH[1, 12] + S[SP2, i] * TH[2, 12])
    for j in range(pi_.shape[0]):
        a, b = pi_[j, HI_A], pi_[j, HI_B]
        A = pf[j, HF_AREA]
        v = pf[j, HF_V]
        rho = 0.5 * (S[RHO, a] + S[RHO, b])
        res = pf[j, HF_RES] + pf[j, HF_GRAZE] * rho * (abs(W[W_U, a]) + abs(W[W_U, b]))
        h = dt / (rho * pf[j, HF_LEN])
        va, vb = dt * G[G_IV, a], dt * G[G_IV, b]
        ka = S[RHO, a] * W[W_C, a] ** 2 * A * va  # pressure lost in a per unit hole velocity
        kb = S[RHO, b] * W[W_C, b] ** 2 * A * vb
        # rho L dv/dt = dp - 0.5 rho v|v|/Cd^2 - R v, with dp taken at the end of the step
        kq = 0.5 * rho / (pf[j, HF_CD] ** 2)
        c1 = 1.0 + h * (res + ka + kb)
        rhs = v + h * (P[a] - P[b])
        x = 2.0 * abs(rhs) / (c1 + sqrt(c1 * c1 + 4.0 * h * kq * abs(rhs)))
        # never move more than a tenth of either cell in one step
        x = min(x, 0.1 / (A * max(va, vb)))
        v = x if rhs > 0.0 else -x
        pf[j, HF_V] = v
        P[a] -= ka * v
        P[b] += kb * v
        u = a if v > 0.0 else b
        ru = S[RHO, u]
        mdot = ru * v * A
        # total enthalpy, axial momentum and species leave with the gas; radial jets arrive with none
        H = S[ENE, u] / ru + (S[TEM, u] * (S[RHO, u] * TH[0, 12] + S[SP1, u] * TH[1, 12] + S[SP2, u] * TH[2, 12])) / ru
        um = S[MOM, u] / ru
        y1, y2 = S[SP1, u] / ru, S[SP2, u] / ru
        S[RHO, a] -= va * mdot
        S[RHO, b] += vb * mdot
        S[ENE, a] -= va * mdot * H
        S[ENE, b] += vb * mdot * H
        S[SP1, a] -= va * mdot * y1
        S[SP1, b] += vb * mdot * y1
        S[SP2, a] -= va * mdot * y2
        S[SP2, b] += vb * mdot * y2
        S[TKE, a] -= va * mdot * S[TKE, u] / ru
        S[TKE, b] += vb * mdot * S[TKE, u] / ru
        if v > 0.0:
            S[MOM, a] -= va * mdot * um
        else:
            S[MOM, b] += vb * mdot * um
