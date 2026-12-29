"""Compiled kernels: everything that opens and closes (valves, cams, throttles, reeds, wastegates)."""
from math import exp, sqrt

import numba as nb
import numpy as np

from .._jit import FAST, INLINE
from .layout import *  # noqa: F401,F403


@nb.njit(**INLINE)
def tab_lookup(tabs, k, x):
    """Linear interpolation in table k, x in [0, 1]."""
    n = tabs.shape[1] - 1
    s = min(max(x, 0.0), 1.0) * n
    i = max(min(int(s), n - 1), 0)  # clamped as an integer, so even a NaN cannot leave the table
    f = s - i
    return tabs[k, i] * (1.0 - f) + tabs[k, i + 1] * f


@nb.njit(**INLINE)
def cam_valve(m, k, a, per, dt):
    """Poppet valve on a cam: one mass, held between valve train and spring.

    The cam pushes through a stiff valve train that can only push. If the spring is too weak for the
    speed, the valve loses contact (float), and it bounces when it hits its seat too fast. Pressure in
    the cylinder helps to keep it shut, pressure in the port pushes it open.
    """
    vi, vf = m.valves_i, m.valves_f
    a -= per * np.floor(a / per + 0.5)  # angle from the point of largest lift
    top, stretch = vf[k, VF_LMAX], 1.0
    if vi[k, VI_CTRL2] >= 0:  # second, taller cam
        tall = min(max(m.ctrl_f[vi[k, VI_CTRL2]], 0.0), 1.0)
        top *= 1.0 + (vf[k, VF_SCALE2] - 1.0) * tall
        stretch = max(1.0 + tall * vf[k, VF_EXTRA] / vf[k, VF_XMAX], 0.2)
    s = top * tab_lookup(m.tabs, vi[k, VI_TAB], a / (stretch * per) + 0.5) - vf[k, VF_LASH]
    x, v = vf[k, VF_X], vf[k, VF_XDOT]
    if vi[k, VI_DYN] == 0:  # follows the cam exactly
        new = max(s, 0.0)
        v = (new - x) / dt
        x = new
    else:
        mass, kc, ks = vf[k, VF_MASS], vf[k, VF_KC], vf[k, VF_KS]
        s0 = vf[k, VF_REST]
        vs = (s - s0) / dt
        cc = 0.3 * sqrt(kc * mass)
        n = min(int(sqrt((kc + ks) / mass) * dt / 0.3) + 1, 64)
        h = dt / n
        push = vf[k, VF_HEAD] * vf[k, VF_DP] * max(1.0 - x / (0.282 * sqrt(vf[k, VF_HEAD])), 0.0)
        for j in range(n):
            d = s0 + (s - s0) * (j + 1) / n - x  # how far the valve train is squeezed
            f = max(kc * d + cc * (vs - v), 0.0) if d > 0.0 else 0.0
            v += h * (f + push - vf[k, VF_F0] - ks * x) / mass
            shut = x <= 0.0  # resting on its seat already: that is no impact
            x += h * v
            if x <= 0.0:
                x = 0.0
                if v < 0.0:
                    if shut:
                        v = 0.0
                    elif v < -0.02:
                        vf[k, VF_HIT] += 1.25 * mass * -v
                        vf[k, VF_VSEAT] = -v
                    v = -0.25 * v if v < -0.05 else 0.0
        vf[k, VF_REST] = s
    vf[k, VF_X], vf[k, VF_XDOT] = x, v
    vf[k, VF_NOW] = vf[k, VF_MIN] + vf[k, VF_AREA] * tab_lookup(m.tabs, vi[k, VI_TAB2], x / vf[k, VF_WIDTH])


@nb.njit(**INLINE)
def relief_valve(m, k, dt):
    """Wastegate, blow-off valve or check valve: opens by the pressure it watches."""
    vi, vf, nf = m.valves_i, m.valves_f, m.nodes_f
    mode, ref = vi[k, VI_SIDE], vi[k, VI_REF]
    amb = m.amb[0]
    if mode == WATCH_INLET:
        p = vf[k, VF_PSIDE] - amb
    elif mode == WATCH_DROP:
        p = vf[k, VF_PSIDE] - vf[k, VF_CSIDE]
    else:
        q = nf[ref, NF_P] if ref >= 0 else m.W[W_P, -2 - ref]
        p = q - amb if mode == WATCH_SENSE else amb - q
    if vi[k, VI_CTRL] >= 0:  # boost control valve: bleeds off part of the control pressure
        p *= 1.0 - min(max(m.ctrl_f[vi[k, VI_CTRL]], 0.0), 0.98)
    u = min(max((p - vf[k, VF_P0]) / max(vf[k, VF_P1] - vf[k, VF_P0], 1.0), 0.0), 1.0)
    vf[k, VF_X] += (u - vf[k, VF_X]) * (1.0 - exp(-dt / max(vf[k, VF_TAU], 1e-6)))
    vf[k, VF_NOW] = vf[k, VF_MIN] + vf[k, VF_AREA] * vf[k, VF_X]


@nb.njit(**FAST)
def openings(m, dt):
    """Current effective area of every valve, throttle, hole and reed."""
    vi, vf = m.valves_i, m.valves_f
    for k in range(vi.shape[0]):
        kind = vi[k, VI_KIND]
        if kind == V_CONST:
            vf[k, VF_NOW] = vf[k, VF_AREA]
        elif kind == V_TABLE or kind == V_CAM:
            c = vi[k, VI_CYL]
            ph = vf[k, VF_PHASE]
            if vi[k, VI_CTRL] >= 0:
                ph += m.ctrl_f[vi[k, VI_CTRL]]  # live cam phasing
            if c >= 0:
                per, ang = m.cyl_f[c, CF_PERIOD], m.cyl_f[c, CF_ANG]
            else:  # driven by a shaft
                r = max(vi[k, VI_ROT], 0)
                per = 360.0 / vf[k, VF_RATIO]
                ang = m.crank[r, X_REVS] * 360.0 + 0.5 * m.crank[r, X_OMEGA] * dt * 57.29577951308232  # counts on, so any ratio works
            if kind == V_CAM:
                cam_valve(m, k, ang - ph - vf[k, VF_CAM], per, dt)
                continue
            a = (ang - ph) / per
            a -= np.floor(a)
            y = tab_lookup(m.tabs, vi[k, VI_TAB], a)
            if vi[k, VI_TAB2] >= 0:  # power valve: blends towards the lowered port
                w = min(max(m.ctrl_f[vi[k, VI_CTRL2]], 0.0), 1.0)
                y = w * y + (1.0 - w) * tab_lookup(m.tabs, vi[k, VI_TAB2], a)
            vf[k, VF_NOW] = vf[k, VF_MIN] + vf[k, VF_AREA] * y
        elif kind == V_CONTROL:
            u = m.ctrl_f[vi[k, VI_CTRL]]
            if vi[k, VI_CTRL] == U_THROTTLE:
                u = max(u, m.ctrl_f[U_SPARE])  # idle air control
            if vf[k, VF_TAU] > 0.0:  # a slow actuator
                vf[k, VF_X] += (u - vf[k, VF_X]) * (1.0 - exp(-dt / vf[k, VF_TAU]))
                u = vf[k, VF_X]
            vf[k, VF_NOW] = vf[k, VF_MIN] + vf[k, VF_AREA] * tab_lookup(m.tabs, vi[k, VI_TAB], u)
        elif kind == V_RELIEF:
            relief_valve(m, k, dt)
        else:  # reed, lip or petal: one mass-spring-damper pushed by the pressure difference
            om = vf[k, VF_OMEGA]
            stiff = 1.0
            if vi[k, VI_CTRL] >= 0:  # lip tension: raises the resonance and the stiffness together
                q = max(m.ctrl_f[vi[k, VI_CTRL]], 0.05)
                om *= q
                stiff = q * q
            x, v = vf[k, VF_X], vf[k, VF_XDOT]
            nsub = max(1, int(om * dt * 4.0) + 1)
            h = dt / nsub
            tgt = vf[k, VF_REST] + vf[k, VF_GAIN] / stiff * vf[k, VF_DP]
            for _ in range(nsub):
                v += h * (om * om * (tgt - x) - 2.0 * vf[k, VF_DAMP] * om * v)
                x += h * v
                if x < 0.0:
                    x, v = 0.0, 0.0
                elif x > vf[k, VF_XMAX]:
                    x, v = vf[k, VF_XMAX], -0.2 * v
            vf[k, VF_X], vf[k, VF_XDOT] = x, v
            vf[k, VF_NOW] = vf[k, VF_MIN] + vf[k, VF_WIDTH] * x
