"""Compiled kernels: compressors, turbines, blowers, loudspeakers and injectors.

A machine sits in a neck between two nodes. It adds a pressure step (compressor), a resistance
(turbine) or prescribes the flow (blower, loudspeaker), exchanges work with the gas and turns a shaft.
"""
from math import exp, log, pi, sin, sqrt

import numba as nb
import numpy as np

from .._jit import FAST, INLINE
from .layout import *  # noqa: F401,F403


HOUSING = 400.0  # K, metal of a blower at work


@nb.njit(**FAST)
def orifice_mdot(cda, pu, Tu, R, cp, pd):
    """Quasi-steady compressible nozzle flow from stagnation (pu, Tu) to static pressure pd."""
    if pd >= pu or cda <= 0.0:
        return 0.0
    g1 = R / cp  # (gamma - 1)/gamma
    g = 1.0 / (1.0 - g1)
    zc = 2.0 / (g + 1.0)
    z = exp(g1 * log(pd / pu))
    pr = pd / pu
    if z < zc:
        z = zc
        pr = exp(log(zc) / g1)
    return cda * pu * pr / (R * Tu * z) * sqrt(2.0 * cp * Tu * (1.0 - z))


@nb.njit(**FAST)
def map_at(maps, q, n, mc):
    """Compressor map: pressure ratio, efficiency and slope of the ratio at speed n (share of the
    largest) and corrected flow mc. The flow axis of each speed line is scaled with its choking flow."""
    s = min(max(n, 0.0), 1.0) * (MAP_NS - 1)
    i = min(int(s), MAP_NS - 2)
    f = s - i
    ch = max((1.0 - f) * maps[q, 2, i, 0] + f * maps[q, 2, i + 1, 0], 1e-9)
    x = (mc / ch - MAP_LO) / (MAP_HI - MAP_LO) * (MAP_NM - 1)
    j = max(min(int(x), MAP_NM - 2), 0)
    g = x - j  # outside the map its last slope continues
    a = (1.0 - f) * maps[q, 0, i, j] + f * maps[q, 0, i + 1, j]
    b = (1.0 - f) * maps[q, 0, i, j + 1] + f * maps[q, 0, i + 1, j + 1]
    g_ = min(max(g, 0.0), 1.0)
    eta = ((1.0 - f) * ((1.0 - g_) * maps[q, 1, i, j] + g_ * maps[q, 1, i, j + 1])
           + f * ((1.0 - g_) * maps[q, 1, i + 1, j] + g_ * maps[q, 1, i + 1, j + 1]))
    slope = (b - a) * (MAP_NM - 1) / ((MAP_HI - MAP_LO) * ch)
    return max(a + (b - a) * g, 0.05), max(eta, 0.02), slope, mc / ch


@nb.njit(**FAST)
def compressor(m, k, t, dt):
    """Pressure step and slope of a compressor at its present flow; also its torque."""
    nf, kf, tf, x = m.nodes_f, m.necks_f, m.turbo_f, m.crank
    a = m.necks_i[k, K_A]
    r = m.turbo_i[t, TI_ROT]
    om = abs(x[r, X_OMEGA] * tf[t, TF_RATIO]) if r >= 0 else 0.0
    pa, Ta, R, cp = nf[a, NF_PBAR], nf[a, NF_T], nf[a, NF_R], nf[a, NF_CP]
    th = sqrt(Ta / tf[t, TF_TREF])
    fl = th * tf[t, TF_PREF] / pa  # mass flow -> corrected flow
    md = kf[k, KF_MDOT]
    pr, eta, sl, load = map_at(m.maps, m.turbo_i[t, TI_MAP], om / th / tf[t, TF_NMAX], md * fl)
    u2 = om * tf[t, TF_R]
    work = cp * Ta * (exp(R / cp * log(pr)) - 1.0) / eta if pr > 1.0 else 0.0
    work = min(max(work, 0.1 * u2 * u2), 1.0 * u2 * u2)  # Euler: a wheel can add at most about u2^2
    kf[k, KF_DH] = work
    tq = abs(md) * work / max(om, 20.0) / tf[t, TF_MECH]
    if r >= 0:
        x[r, X_TEXT] -= tq * tf[t, TF_RATIO]
    tf[t, TF_PR], tf[t, TF_EFF], tf[t, TF_MC], tf[t, TF_SPEED], tf[t, TF_TORQUE] = pr, eta, md * fl, om, -tq
    tf[t, TF_SURGE] = load
    if tf[t, TF_WHINE] > 0.0:
        ph = tf[t, TF_PHASE] + om * dt / (2.0 * pi)
        tf[t, TF_PHASE] = ph - np.floor(ph)
    awake = min(om / (0.01 * tf[t, TF_NMAX]), 1.0)  # a wheel at rest pushes nothing
    return (pr - 1.0) * pa * (awake if pr > 1.0 else 1.0), sl * pa * fl


@nb.njit(**FAST)
def turbine(m, k, t, pu, pd, Tu, R, cp):
    """Resistance of a turbine (dp = kap mdot^2) and the work it takes out of the gas.

    Flow: two nozzles in a row (housing and wheel), which choke later than one. Efficiency: parabola
    over the ratio of wheel speed to jet speed with its peak at 0.7, as for every radial turbine.
    """
    kf, tf, ti, x = m.necks_f, m.turbo_f, m.turbo_i, m.crank
    r = ti[t, TI_ROT]
    om = abs(x[r, X_OMEGA] * tf[t, TF_RATIO]) if r >= 0 else 0.0
    area = tf[t, TF_AREA]
    if ti[t, TI_CTRL] >= 0:
        area *= 0.3 + 0.7 * min(max(m.ctrl_f[ti[t, TI_CTRL]], 0.0), 1.0)
    er = pu / max(pd, 1.0)
    eta = tf[t, TF_ETA]
    if ti[t, TI_MAP] >= 0:  # measured map over the pressure ratio
        s = min(max((er - 1.0) / tf[t, TF_NMAX], 0.0), 1.0) * (MAP_NM - 1)
        j = min(int(s), MAP_NM - 2)
        g = s - j
        q = m.maps[ti[t, TI_MAP], 0]
        flow = ((1.0 - g) * q[0, j] + g * q[0, j + 1]) * pu / tf[t, TF_PREF] * sqrt(tf[t, TF_TREF] / Tu)
        eta = (1.0 - g) * q[1, j] + g * q[1, j + 1]
        flow = max(flow, 1e-9)
    else:
        flow = max(orifice_mdot(0.9 * area, pu, Tu, R, cp, sqrt(pu * pd)), 1e-9)
    kap = max(pu - pd, 1.0) / (flow * flow) if pu - pd > 1.0 else 0.6 * R * Tu / (pd * area * area)
    c0 = sqrt(max(2.0 * cp * Tu * (1.0 - exp(-R / cp * log(max(er, 1.0)))), 1.0))
    z = om * tf[t, TF_R] / (0.7 * c0)
    eff = eta * (2.0 - min(z, 2.4)) * z  # beyond twice the best speed the wheel drives the gas
    md = max(kf[k, KF_MDOT], 0.0)
    kf[k, KF_DH] = -eff * 0.5 * c0 * c0 if md > 0.0 else 0.0
    tq = md * c0 * tf[t, TF_R] * eta * (2.0 - min(z, 2.4)) / 1.4 * tf[t, TF_MECH]
    if r >= 0:
        x[r, X_TEXT] += tq * tf[t, TF_RATIO]
    tf[t, TF_PR], tf[t, TF_EFF], tf[t, TF_MC], tf[t, TF_SPEED], tf[t, TF_TORQUE] = er, eff, md * sqrt(Tu / tf[t, TF_TREF]) * tf[t, TF_PREF] / pu, om, tq
    return kap


@nb.njit(**FAST)
def blower(m, k, t, dt):
    """Displacement blower: a volume per turn, minus what leaks back through the gaps."""
    nf, kf, tf, x = m.nodes_f, m.necks_f, m.turbo_f, m.crank
    a, b = m.necks_i[k, K_A], m.necks_i[k, K_B]
    r = m.turbo_i[t, TI_ROT]
    om = abs(x[r, X_OMEGA] * tf[t, TF_RATIO]) if r >= 0 else 0.0
    n = om / (2.0 * pi)
    pa, pb, Ta, R, cp = nf[a, NF_PBAR], nf[b, NF_PBAR], nf[a, NF_T], nf[a, NF_R], nf[a, NF_CP]
    rho = pa / (R * Ta)
    dp = pb - pa
    ph = tf[t, TF_PHASE] + n * dt
    tf[t, TF_PHASE] = ph - np.floor(ph)
    # each lobe opens to compressed air that rushes back into its pocket: one pulse per lobe
    miss = max(pb / pa - tf[t, TF_PINT], 0.0) / max(pb / pa, 1.0)
    s = 2.0 * tf[t, TF_LOBES] * tf[t, TF_PHASE]
    s -= np.floor(s)
    ripple = 1.0 + tf[t, TF_PULS] * miss * (1.0 - 6.0 * exp(-6.0 * s) + 0.0149)  # zero mean over a pulse
    leak = tf[t, TF_LEAK] * sqrt(rho)
    root = sqrt(abs(dp) + 50.0)
    leak *= 1.0 + 30.0 * max(pb / pa - 3.0, 0.0)  # rotors bend and gaps open when somebody closes the outlet
    back = leak * dp / root
    slope = leak * (abs(dp) * 0.5 + 50.0) / (root * root * root)  # d(back)/d(dp)
    md = rho * tf[t, TF_VD] * n * ripple - back
    kf[k, KF_BETA] = slope
    kf[k, KF_ALPHA] = md + slope * dp
    kf[k, KF_KAPPA] = 0.0
    kf[k, KF_AEFF], kf[k, KF_RHO] = kf[k, KF_AREA], rho
    g1 = R / cp
    pi_ = tf[t, TF_PINT]
    work = pa * tf[t, TF_VD] * ((exp(g1 * log(pi_)) - 1.0) / g1) + (pb - pi_ * pa) * tf[t, TF_VD] * exp((g1 - 1.0) * log(pi_))
    # Work per kg, given to whatever comes out. Gas that lingers takes on the temperature of the housing.
    full = rho * tf[t, TF_VD] * n + 1e-6
    dh = max(work, 0.0) * n / max(md, 0.3 * full) if md > 0.0 else 0.0
    hot = cp * ((Ta if md > 0.0 else nf[b, NF_T]) - HOUSING) + dh
    kf[k, KF_DH] = dh - max(hot, 0.0) * (1.0 - exp(-0.05 * full / max(abs(md), 1e-3 * full)))
    tq = max(work, 0.0) / (2.0 * pi) / tf[t, TF_MECH]
    if r >= 0:
        x[r, X_TEXT] -= tq * tf[t, TF_RATIO]
    tf[t, TF_PR], tf[t, TF_EFF], tf[t, TF_MC], tf[t, TF_SPEED], tf[t, TF_TORQUE] = pb / pa, 1.0 - back / max(rho * tf[t, TF_VD] * n, 1e-9), md, om, -tq


@nb.njit(**FAST)
def speaker(m, k, dt):
    """Loudspeaker: a prescribed volume flow. P1 sound, P2 frequency, P3 end of the sweep, P4 its
    duration, P5 volume flow."""
    kf, nf = m.necks_f, m.nodes_f
    a = m.necks_i[k, K_A]
    kind, f0, f1, per, q = kf[k, KF_P1], kf[k, KF_P2], kf[k, KF_P3], max(kf[k, KF_P4], 1e-3), kf[k, KF_P5]
    s = kf[k, KF_S2] + dt / per  # position in the sweep
    kf[k, KF_S2] = s - np.floor(s)
    if kind == 0.0:
        f0 *= exp(log(max(f1, 1.0) / f0) * kf[k, KF_S2])
    ph = kf[k, KF_S1] + f0 * dt
    kf[k, KF_S1] = ph - np.floor(ph)
    if kind == 2.0:
        kf[k, KF_S3] += (np.random.standard_normal() * 0.35 - kf[k, KF_S3]) * min(2.0 * pi * f0 * dt, 1.0)
        y = kf[k, KF_S3]
    elif kind == 3.0:
        z = (kf[k, KF_S1] - 0.5) * 40.0
        y = exp(-z * z)
    else:
        y = sin(2.0 * pi * kf[k, KF_S1])
    rho = nf[a, NF_P] / (nf[a, NF_R] * nf[a, NF_T])
    kf[k, KF_ALPHA], kf[k, KF_BETA], kf[k, KF_KAPPA] = rho * q * y, 0.0, 0.0
    kf[k, KF_AEFF], kf[k, KF_RHO] = kf[k, KF_AREA], rho


@nb.njit(**INLINE)
def inject(m, j, air, fuel, dt):
    """Fuel vapour (kg/s) an injector adds to a stream of `air` that already carries `fuel`.

    Part of a port injector's spray wets the wall and evaporates later, which is why engines run lean
    for a moment when the throttle opens (Aquino 1981). The film only gives off vapour while air
    passes, about a third of the time, hence the shortened time constant."""
    jf = m.inj_f
    lam = jf[j, JF_LAMBDA] * m.ctrl_f[U_LAMBDA]
    if m.inj_i[j, JI_CTRL] >= 0:
        lam *= max(m.ctrl_f[m.inj_i[j, JI_CTRL]], 0.2)
    if jf[j, JF_FLOWREF] > 0.0:  # carburettor: the idle circuit enriches small flows
        lam *= 1.0 - jf[j, JF_RICH] * exp(-3.0 * air / jf[j, JF_FLOWREF])
    on = 1.0 if m.ctrl_f[U_FUEL] > 0.5 and m.crank[0, X_FUELCUT] < 0.5 else 0.0
    f = on * max(max(air, 0.0) / (m.amb[4] * max(lam, 0.3)) - max(fuel, 0.0), 0.0)
    wet = jf[j, JF_FILM] * f
    dry = jf[j, JF_MASS] / (0.33 * max(jf[j, JF_TAU], 1e-3)) if air > 0.0 else 0.0
    jf[j, JF_MASS] = max(jf[j, JF_MASS] + dt * (wet - dry), 0.0)
    jf[j, JF_USED] += dt * f
    return f - wet + dry
