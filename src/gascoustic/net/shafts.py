"""Compiled kernels: rotation. Shafts with inertia, what drives them, brakes them and joins them."""
from math import exp, log, pi

import numba as nb

from .._jit import FAST, INLINE
from .layout import *  # noqa: F401,F403

DEG = pi / 180.0
START_RPM = 350.0  # the starter motor lets go here


@nb.njit(**INLINE)
def loads(m, dt):
    """Propellers, pumps, electric motors and the road."""
    x, li, lf = m.crank, m.loads_i, m.loads_f
    for k in range(li.shape[0]):
        r, kind = li[k, LI_ROT], li[k, LI_KIND]
        om = x[r, X_OMEGA] * lf[k, LF_RATIO]
        soft = min(max(om / 3.0, -1.0), 1.0)  # brakes work against the motion, whichever way it goes, and fade at standstill
        if kind == L_POWER:
            t = -lf[k, LF_T] * exp(lf[k, LF_EXP] * log(max(abs(om) / lf[k, LF_REF], 1e-4))) * soft
        elif kind == L_MOTOR:
            u = m.ctrl_f[li[k, LI_CTRL]] if li[k, LI_CTRL] >= 0 else 0.0
            t = min(max(u, -1.0), 1.0) * min(lf[k, LF_T], lf[k, LF_P] / max(abs(om), 1.0))
            t = t if t > 0.0 else t * soft  # negative: it brakes
        else:  # air drag, rolling, slope and wheel brake, seen from the wheel
            v = om * lf[k, LF_WHEEL]
            slope = m.ctrl_f[li[k, LI_CTRL2]] if li[k, LI_CTRL2] >= 0 else 0.0
            brake = m.ctrl_f[li[k, LI_CTRL]] if li[k, LI_CTRL] >= 0 else 0.0
            t = -(0.5 * m.amb[2] * lf[k, LF_DRAG] * v * abs(v) + (lf[k, LF_ROLL] + brake * lf[k, LF_BRAKE]) * soft
                  + slope * lf[k, LF_BRAKE]) * lf[k, LF_WHEEL]
        lf[k, LF_NOW] = t
        x[r, X_TEXT] += t * lf[k, LF_RATIO]


@nb.njit(**INLINE)
def clutches(m, dt):
    """Friction couplings: they pass torque up to their capacity and slip beyond it."""
    x, qi, qf = m.crank, m.links_i, m.links_f
    for k in range(qi.shape[0]):
        a, b = qi[k, QI_A], qi[k, QI_B]
        ratio = m.ctrl_f[qi[k, QI_CRATIO]] if qi[k, QI_CRATIO] >= 0 else qf[k, QF_RATIO]
        cap = qf[k, QF_T] * (min(max(m.ctrl_f[qi[k, QI_CTRL]], 0.0), 1.0) if qi[k, QI_CTRL] >= 0 else 1.0)
        slip = x[a, X_OMEGA] - ratio * x[b, X_OMEGA]
        ia = 0.0 if x[a, X_MODE] == MODE_DYNO else 1.0 / x[a, X_INERTIA]
        ib = 0.0 if x[b, X_MODE] == MODE_DYNO else 1.0 / x[b, X_INERTIA]
        j = 1.0 / max(ia + ratio * ratio * ib, 1e-12)
        # what keeps both sides together against the torques on them, plus a tenth of the slip per step
        hold = (x[a, X_TGAS] + x[a, X_TEXT] - x[a, X_TFRIC]) * ia - ratio * (x[b, X_TGAS] + x[b, X_TEXT] - x[b, X_TFRIC]) * ib
        t = min(max(j * (hold + 0.1 * slip / dt), -cap), cap) if abs(ratio) > 1e-6 else 0.0
        qf[k, QF_NOW], qf[k, QF_SLIP] = t, slip
        x[a, X_TEXT] -= t
        x[b, X_TEXT] += t * ratio * (qf[k, QF_EFF] if t > 0.0 else 1.0 / qf[k, QF_EFF])


@nb.njit(**FAST)
def shafts(m, dt):
    """Speed of every shaft: held by a dynamometer, or free with inertia, friction and load."""
    x, u = m.crank, m.ctrl_f
    for r in range(x.shape[0]):  # what turbos and blowers take or give, without the loads that use the engine's work
        x[r, X_TEXTAVG] += (x[r, X_TEXT] - x[r, X_TEXTAVG]) * min(dt / 0.02, 1.0)
    if m.loads_i.shape[0] > 0:
        loads(m, dt)
    if m.links_i.shape[0] > 0:
        clutches(m, dt)
    for r in range(x.shape[0]):
        om = x[r, X_OMEGA]
        rpm = om * 30.0 / pi
        ext, gas = x[r, X_TEXT], x[r, X_TGAS]
        tf = 0.0
        if x[r, X_ENGINE] > 0.5:
            sp = abs(om) * x[r, X_STROKE] / pi
            pk, n = 0.0, 0
            for c in range(m.cyl_f.shape[0]):
                if m.cyl_i[c, CI_ROT] == r:
                    pk += m.cyl_f[c, CF_PMAX]
                    n += 1
            # Chen & Flynn (1965) friction mean effective pressure, plus belt-driven accessories
            fmep = x[r, X_FA] + x[r, X_FB] * pk / max(n, 1) + x[r, X_FC] * sp + x[r, X_FD] * sp * sp
            tf = fmep * x[r, X_VDISP] / (2.0 * pi * x[r, X_NREV]) + x[r, X_ACC] * abs(rpm) / 6000.0
        x[r, X_TFRIC] = tf
        x[r, X_TAVG] += (gas + ext - tf - x[r, X_TAVG]) * min(dt * max(om, 20.0) / (4.0 * pi * max(x[r, X_NREV], 1.0)), 1.0)
        x[r, X_POWER] = x[r, X_TAVG] * om
        if r == 0 and u[U_LIMIT] > 0.0:  # limiter with hysteresis
            on = 1.0 if rpm > u[U_LIMIT] else 0.0 if rpm < u[U_LIMIT] - 120.0 else -1.0
            if on >= 0.0:
                x[0, X_CUT], x[0, X_FUELCUT] = (0.0, on) if x[0, X_LIMFUEL] > 0.5 else (on, 0.0)
        if x[r, X_MODE] == MODE_DYNO:
            slot = int(x[r, X_SRPM])
            new = om + (u[slot] * pi / 30.0 - om) * min(dt / 0.02, 1.0)
            x[r, X_TLOAD] = gas + ext - tf
            if r == 0:
                u[U_SPARE] = 0.0
        else:
            load = start = 0.0
            if r == 0:
                load = u[U_LOAD] * (rpm / 1000.0) ** 2 if x[r, X_LOADSPD] > 0.5 else u[U_LOAD]
            if x[r, X_ENGINE] > 0.5 and u[U_STARTER] > 0.5 and rpm < START_RPM:
                start = 7.0e5 * x[r, X_VDISP] / (2.0 * pi) * (1.0 - rpm / START_RPM) + tf
            net = gas + ext + start - (tf + load) * min(max(om, 0.0) / 3.0, 1.0)
            x[r, X_TLOAD], x[r, X_TNET] = load, net
            new = om + dt * net / x[r, X_INERTIA]
            if x[r, X_ENGINE] > 0.5:
                new = max(new, 0.0)
            if r == 0:
                if u[U_IDLE] > 0.0:  # idle air: a slow integrator, and a quick part that looks half a second ahead
                    fall = (x[r, X_TAVG] - load) / x[r, X_INERTIA] * 30.0 / pi
                    err = (u[U_IDLE] - rpm) / u[U_IDLE]
                    soon = min(max(err - 0.5 * fall / u[U_IDLE], -1.0), 1.0)
                    if err < 0.0 and fall < 0.0:  # still coasting down: keep what the last idle needed
                        err = 0.0
                    m.ctrl[U_SPARE] = min(max(m.ctrl[U_SPARE] + dt * 0.06 * min(max(err, -1.0), 1.0), 0.0), 0.3)
                    u[U_SPARE] = min(max(m.ctrl[U_SPARE] + 0.1 * soon, 0.6 * m.ctrl[U_SPARE]), 0.4)
                else:
                    u[U_SPARE] = 0.0
        x[r, X_OMEGA] = new
        da = om * dt / DEG
        x[r, X_REVS] += da / 360.0
        a = x[r, X_ANGLE] + da
        x[r, X_ANGLE] = a - REV_WRAP if a >= REV_WRAP else a + REV_WRAP if a < 0.0 else a
        x[r, X_TSHOW] = gas
        x[r, X_TGAS] = x[r, X_TEXT] = 0.0
