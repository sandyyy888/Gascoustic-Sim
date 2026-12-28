"""Compiled kernels, part 3: combustion chambers and the crankshaft.

A chamber is an open thermodynamic system: dU = -p dV + sum(m h) - heat to the walls. Burning
moves mass from "fuel + air" to "burned"; because energies include formation enthalpy the pressure
rise needs no separate heat-release term. Angles are degrees after firing top dead centre.
"""
from math import cos, exp, log, pi, sin, sqrt

import numba as nb
import numpy as np

from .._jit import FAST, INLINE
from .flow import gas
from .layout import *  # noqa: F401,F403

DEG = pi / 180.0


@nb.njit(**INLINE)
def chamber_volume(cf, c, kind, ang):
    """Volume at a chamber angle (degrees)."""
    if kind == C_PISTON:
        r, L, off = cf[c, CF_R], cf[c, CF_L], cf[c, CF_OFF]
        a = ang * DEG
        s = r * sin(a) - off
        x = r + L - r * cos(a) - sqrt(L * L - s * s)
        return cf[c, CF_VC] + cf[c, CF_AP] * x
    # rotary: the chamber volume is exactly sinusoidal in 2/3 of the eccentric-shaft angle
    return cf[c, CF_VC] + 0.5 * cf[c, CF_VDISP] * (1.0 - cos(ang * DEG * (2.0 / 3.0)))


@nb.njit(**FAST)
def chamber_state(m, c, n):
    """Temperature and pressure from energy, with dissociation of burned gas and molecular
    covolume (Noble-Abel), both of which matter at combustion conditions."""
    nf, D = m.nodes_f, m.DIS
    ma = nf[n, NF_M]
    y1 = nf[n, NF_M1] / ma
    y2 = nf[n, NF_M2] / ma
    e = nf[n, NF_E] / ma
    T, p, V = nf[n, NF_T], nf[n, NF_P], nf[n, NF_V]
    free = max(V - ma * m.cyl_f[c, CF_COVOL], 0.3 * V)
    R = cv = 0.0
    for _ in range(8):
        R, cv, et = gas(m.TH, T, y1, y2)
        if T > 1200.0 and y1 > 0.01:
            s = min((T - 1200.0) / 25.0, D.shape[1] - 1.001)
            q = min(max((log(p) - 9.903487552536127) / 0.75, 0.0), D.shape[2] - 1.001)
            i, j = max(min(int(s), D.shape[1] - 2), 0), max(min(int(q), D.shape[2] - 2), 0)
            f, g = s - i, q - j
            d0 = (1 - g) * D[0, i, j] + g * D[0, i, j + 1]
            d1 = (1 - g) * D[0, i + 1, j] + g * D[0, i + 1, j + 1]
            r0 = (1 - g) * D[1, i, j] + g * D[1, i, j + 1]
            r1 = (1 - g) * D[1, i + 1, j] + g * D[1, i + 1, j + 1]
            et += y1 * ((1 - f) * d0 + f * d1)
            R += y1 * ((1 - f) * r0 + f * r1)
            cv += y1 * (d1 - d0) / 25.0
        dT = (e - et) / cv
        T = min(max(T + dT, 0.5 * T), 2.0 * T)
        p = ma * R * T / free
        if abs(dT) < 1e-6 * T:
            break
    T = max(T, 60.0)
    nf[n, NF_Y1], nf[n, NF_Y2], nf[n, NF_T], nf[n, NF_R], nf[n, NF_CP] = y1, y2, T, R, cv + R
    nf[n, NF_P] = ma * R * T / free


@nb.njit(**INLINE)
def flame_ball(r, h, Rb):
    """Volume and area of a spherical flame front, clipped by piston and liner."""
    z1 = min(sqrt(max(r * r - Rb * Rb, 0.0)), h)
    zt = min(h, r)
    vol = pi * (Rb * Rb * z1 + r * r * (zt - z1) - (zt ** 3 - z1 ** 3) / 3.0)
    return vol, 2.0 * pi * r * (zt - z1)


@nb.njit(**FAST)
def laminar_speed(T, p, phi, resid):
    """Metghalchi & Keck (1982) correlation for gasoline, with residual-gas dilution."""
    s0 = 0.305 - 0.549 * (phi - 1.21) ** 2
    if s0 <= 0.0:
        return 0.0
    al = 2.18 - 0.8 * (phi - 1.0)
    be = -0.16 + 0.22 * (phi - 1.0)
    dil = 1.0 - 2.06 * exp(0.77 * log(max(resid, 1e-6)))
    return s0 * exp(al * log(T / 298.0) + be * log(p / 101325.0)) * max(dil, 0.0)


@nb.njit(**FAST)
def heat_coefficient(m, c, n):
    """Woschni (1967) in-cylinder heat transfer coefficient."""
    cf, nf = m.cyl_f, m.nodes_f
    sp = max(abs(m.crank[X_OMEGA]) * m.crank[X_STROKE] / pi, 0.1)
    a = cf[c, CF_ANG]
    if m.cyl_i[c, CI_KIND] == C_ROTARY:
        sp *= 1.5
    closed = a < cf[c, CF_EVO] or a > cf[c, CF_IVC]
    w = (2.28 if closed else 6.18) * sp
    if m.cyl_i[c, CI_FIRED] and closed and cf[c, CF_PIVC] > 0.0:
        pm = cf[c, CF_PIVC] * exp(1.3 * log(cf[c, CF_VIVC] / nf[n, NF_V]))
        w += (3.24e-3 * cf[c, CF_VDISP] * cf[c, CF_TIVC] / (cf[c, CF_PIVC] * cf[c, CF_VIVC])
              * max(nf[n, NF_P] - pm, 0.0))
    p, T = nf[n, NF_P] * 1e-3, nf[n, NF_T]
    cf[c, CF_HCOEF] = cf[c, CF_HMULT] * 3.26 * exp(-0.2 * log(cf[c, CF_BORE]) + 0.8 * log(p)
                                                    - 0.55 * log(T) + 0.8 * log(w))


@nb.njit(**FAST)
def ignite(m, c, n, s_ang):
    """Spark event: decide whether this cycle fires and set its initial conditions."""
    cf, ci, nf, cr = m.cyl_f, m.cyl_i, m.nodes_f, m.crank
    y1, y2 = nf[n, NF_Y1], nf[n, NF_Y2]
    air = max(1.0 - y1 - y2, 1e-6)
    phi = y2 * m.amb[4] / air
    ok = m.ctrl_f[U_IGN] > 0.5 and cr[X_CUT] < 0.5 and ci[c, CI_COMB] != B_NONE
    ok = ok and 0.5 < phi < 2.0 and y1 < 0.45
    cf[c, CF_XB] = 0.0
    if not ok:
        ci[c, CI_FIRED] = 0
        return
    ci[c, CI_FIRED] = 1
    cf[c, CF_MF0] = nf[n, NF_M2]
    cov = cf[c, CF_COV]
    cf[c, CF_RAND1] = max(1.0 + cov * np.random.standard_normal(), 0.4)
    cf[c, CF_RAND2] = max(1.0 + 1.5 * cov * np.random.standard_normal(), 0.4)
    cf[c, CF_THIGN] = s_ang
    cf[c, CF_TIGN] = nf[n, NF_T]
    cf[c, CF_PIGN] = nf[n, NF_P]
    cf[c, CF_CA50] = 1e3
    # flame kernel: a 1.5 mm ball
    rho = nf[n, NF_P] / (nf[n, NF_R] * nf[n, NF_T])
    cf[c, CF_RHOIGN] = rho
    cf[c, CF_FRE] = 1.5e-3
    cf[c, CF_FME] = cf[c, CF_FMB] = rho * (2.0 / 3.0) * pi * 1.5e-3 ** 3 * 0.25


@nb.njit(**FAST)
def burn(m, c, n, s_ang, dt):
    """Mass of fuel burned during this step, kg."""
    cf, ci, nf = m.cyl_f, m.cyl_i, m.nodes_f
    if not ci[c, CI_FIRED]:
        return 0.0
    afr = m.amb[4]
    ma = nf[n, NF_M]
    fuel = nf[n, NF_M2]
    air = max(ma - nf[n, NF_M1] - fuel, 0.0)
    kind = ci[c, CI_COMB]
    if kind == B_WIEBE or kind == B_DIESEL:
        x = 0.0
        if kind == B_WIEBE:
            z = (s_ang - cf[c, CF_THIGN] - cf[c, CF_DELAY] * cf[c, CF_RAND2]) / (cf[c, CF_DUR] * cf[c, CF_RAND1])
            if z > 0.0:
                x = 1.0 - exp(-5.0 * exp((cf[c, CF_WM] + 1.0) * log(z)))
            total = cf[c, CF_MF0]
        else:  # premixed spike followed by mixing-controlled burning
            z = s_ang - cf[c, CF_THIGN] - cf[c, CF_DELAY]
            total = cf[c, CF_INJ]
            if z > 0.0:
                pre = min(0.6, 0.06 * cf[c, CF_DELAY])
                x = (pre * (1.0 - exp(-5.0 * (z / 8.0) ** 3))
                     + (1.0 - pre) * (1.0 - exp(-5.0 * (z / cf[c, CF_DUR]) ** 1.6)))
        dm = max(cf[c, CF_ETA] * total * x - cf[c, CF_XB], 0.0)
    else:
        # turbulent entrainment flame (Blizard & Keck 1974; Tabaczynski 1977): eddies engulf fresh
        # mixture at the turbulence speed u', then burn out at the laminar flame speed
        me, mb = cf[c, CF_FME], cf[c, CF_FMB]
        mu = ma - mb
        if mu <= 1e-3 * ma:
            return 0.0
        p = nf[n, NF_P]
        Tu = cf[c, CF_TIGN] * exp(0.25 * log(max(p / cf[c, CF_PIGN], 0.05)))
        y1u = min(cf[c, CF_RES], 0.6)
        y2u = cf[c, CF_MF0] / ma
        phi = y2u * afr / max(1.0 - y1u - y2u, 1e-9)
        # expansion ratio of the flame from the flame temperature rise (dissociation included)
        sigma = 1.0 + 1950.0 * min(phi, 1.0) * (1.0 - y1u) / Tu
        V = nf[n, NF_V]
        rho = (ma + mb * (sigma - 1.0)) / V  # unburned density, exact for the two zones together
        h = max(V / (0.25 * pi * cf[c, CF_BORE] ** 2), 1e-3)
        # an off-centre plug is a central plug in a chamber `travel` times wider, cut to a sector
        tr2 = cf[c, CF_TRAVEL] ** 2
        Rb = 0.5 * cf[c, CF_BORE] * cf[c, CF_TRAVEL]
        vt = (mb * sigma + me - mb) / rho * tr2
        r, rmax = cf[c, CF_FRE], sqrt(Rb * Rb + h * h)
        for _ in range(2):
            vol, area = flame_ball(r, h, Rb)
            r = min(max(r + (vt - vol) / max(area, 1e-7), 0.7 * r, 1.5e-3), 1.3 * r, rmax)
        cf[c, CF_FRE] = r
        area = flame_ball(r, h, Rb)[1] / tr2
        sl = laminar_speed(Tu, p, phi, y1u)
        if sl <= 0.0:
            return 0.0
        sp = max(abs(m.crank[X_OMEGA]) * m.crank[X_STROKE] / pi, 0.1)
        # u' at TDC is 0.5 x mean piston speed without organised flow, up to ~1.0 with strong tumble
        # (Heywood ch. 8); 0.8 suits a modern four-valve head. Amplified by rapid distortion.
        up = 0.8 * cf[c, CF_TURB] * cf[c, CF_RAND1] * sp * exp(0.333 * log(max(rho / cf[c, CF_RHOIGN], 0.3)))
        li = 0.7 * min(h, 0.02) + 1e-3  # integral length scale follows the chamber height
        nu = 1.5e-5 * exp(1.7 * log(Tu / 300.0)) * 101325.0 / p
        micro = li * sqrt(15.0 / max(up * li / nu, 15.0))  # Taylor microscale
        grow = 1.0 - exp(-r / (0.5 * li) * cf[c, CF_RAND2])  # small kernels feel only small eddies
        me = min(me + dt * rho * area * (up * grow + sl), ma)
        dmb = min(dt * (rho * area * sl + (me - mb) * sl / micro), me - mb)
        cf[c, CF_FME], cf[c, CF_FMB] = me, mb + dmb
        dm = cf[c, CF_ETA] * cf[c, CF_MF0] * dmb / ma
    dm = min(dm, fuel, air / afr)
    cf[c, CF_XB] += dm
    return max(dm, 0.0)


@nb.njit(**FAST)
def chambers(m, dt, da):
    """Advance every chamber by one step (da = crank degrees). Returns indicated torque."""
    cf, ci, nf, cr = m.cyl_f, m.cyl_i, m.nodes_f, m.crank
    afr = m.amb[4]
    pcase = m.amb[0]
    rad = da * DEG
    torque = 0.0
    for c in range(ci.shape[0]):
        n = ci[c, CI_NODE]
        per = cf[c, CF_PERIOD]
        a0 = cf[c, CF_THPREV]
        a1 = a0 + da
        wrap = a1 >= per
        kind = ci[c, CI_KIND]
        V0 = nf[n, NF_V]
        V1 = chamber_volume(cf, c, kind, a1)
        p_old = nf[n, NF_P]
        # predicted mid-step pressure already includes the piston motion through PDOT
        pbar = nf[n, NF_PBAR]
        T = nf[n, NF_T]
        liner = pi * cf[c, CF_BORE] * max(V0 - cf[c, CF_VC], 0.0) / cf[c, CF_AP]
        q = cf[c, CF_HCOEF] * (cf[c, CF_AHEAD] * (T - cf[c, CF_THEAD]) + cf[c, CF_APIST] * (T - cf[c, CF_TPIST])
                               + liner * (T - cf[c, CF_TLINER]))
        dE = dt * (nf[n, NF_DE] - q) - pbar * (V1 - V0)
        dm = dt * nf[n, NF_DM]
        d1, d2 = dt * nf[n, NF_DM1], dt * nf[n, NF_DM2]
        s1 = a1 - per if a1 > 0.5 * per else a1  # signed angle around firing TDC
        s0 = s1 - da

        # port injection: each kilogram of fresh air drawn in brings its share of fuel vapour
        lam = max(m.ctrl_f[U_LAMBDA], 0.3)
        fuel_on = m.ctrl_f[U_FUEL] > 0.5
        mode = ci[c, CI_FUEL]
        f = 0.0
        if mode == F_PORT and fuel_on:
            for e in range(m.nodes_i[n, NI_P0], m.nodes_i[n, NI_P0] + m.nodes_i[n, NI_NP]):
                if m.ports_f[e, PF_FUEL] > 0.5 and m.ports_f[e, PF_MDOT] > 0.0:
                    i = m.ports_i[e, PI_CELL]
                    yb, yf = m.W[W_Y1, i], m.W[W_Y2, i]
                    f += m.ports_f[e, PF_MDOT] * max(max(1.0 - yb - yf, 0.0) / (afr * lam) - yf, 0.0) * dt
        elif mode == F_PREMIXED and ci[c, CI_CASE] >= 0:
            # two-strokes burn what they trap but drink what flows through the transfer ports
            for e in range(m.nodes_i[n, NI_P0], m.nodes_i[n, NI_P0] + m.nodes_i[n, NI_NP]):
                if m.ports_f[e, PF_STRAT] == 0.0:
                    x = m.ports_f[e, PF_MDOT]
                    cf[c, CF_FUELACC] += dt * x * (m.W[W_Y2, m.ports_i[e, PI_CELL]] if x > 0.0 else nf[n, NF_Y2])
        elif mode == F_DIRECT and cf[c, CF_IVC] < a1 < cf[c, CF_IVC] + 40.0 and fuel_on:
            f = cf[c, CF_MAIR] / (afr * lam) * da / 40.0
        if f > 0.0:
            dm += f
            d2 += f
            dE += f * cf[c, CF_HVAP]  # vapour enthalpy minus the charge-cooling share

        nf[n, NF_M] = max(nf[n, NF_M] + dm, 1e-9)
        nf[n, NF_M1] = min(max(nf[n, NF_M1] + d1, 0.0), nf[n, NF_M])
        nf[n, NF_M2] = min(max(nf[n, NF_M2] + d2, 0.0), nf[n, NF_M] - nf[n, NF_M1])
        nf[n, NF_E] += dE
        nf[n, NF_V] = V1

        # intake closing: remember the trapped charge
        if a0 < cf[c, CF_IVC] <= a1:
            mass = nf[n, NF_M]
            cf[c, CF_TIVC], cf[c, CF_PIVC], cf[c, CF_VIVC] = nf[n, NF_T], nf[n, NF_P], V1
            cf[c, CF_RES] = nf[n, NF_M1] / mass
            cf[c, CF_MAIR] = mass - nf[n, NF_M1] - nf[n, NF_M2]
            cf[c, CF_VE] = cf[c, CF_MAIR] / (m.amb[2] * cf[c, CF_VDISP])
            if ci[c, CI_COMB] != B_DIESEL and ci[c, CI_CASE] < 0:  # a diesel's quantity is set at injection
                cf[c, CF_FUELCYC] = nf[n, NF_M2] if mode != F_DIRECT else cf[c, CF_MAIR] / (afr * lam)
            cf[c, CF_KNOCK] = 0.0

        if ci[c, CI_COMB] == B_DIESEL:
            soi = -m.ctrl_f[U_SPARK]
            if s0 < soi <= s1:  # injection: fuel quantity follows the pedal
                if fuel_on and cr[X_CUT] < 0.5:
                    air = max(nf[n, NF_M] - nf[n, NF_M1], 0.0)
                    cf[c, CF_INJ] = air / (afr * lam) * min(max(m.ctrl_f[U_THROTTLE], m.ctrl_f[U_SPARE]), 1.0)
                    # Assanis et al. (2003) ignition delay
                    tau = 2.4e-3 * exp(-1.02 * log(nf[n, NF_P] * 1e-5) + 2100.0 / nf[n, NF_T])
                    cf[c, CF_DELAY] = min(max(tau * cr[X_OMEGA] / DEG, 1.0), 40.0)
                    cf[c, CF_FUELCYC] = cf[c, CF_INJ]
                    cf[c, CF_THIGN] = soi
                    cf[c, CF_XB] = 0.0
                    ci[c, CI_FIRED] = 1
                    cf[c, CF_CA50] = 1e3
                    cf[c, CF_INJDONE] = 0.0
                else:
                    cf[c, CF_INJ] = 0.0
                    ci[c, CI_FIRED] = 0
            if ci[c, CI_FIRED] and cf[c, CF_INJDONE] < cf[c, CF_INJ] and s1 < 120.0:
                f = min(cf[c, CF_INJ] * da / 25.0, cf[c, CF_INJ] - cf[c, CF_INJDONE])
                cf[c, CF_INJDONE] += f
                nf[n, NF_M] += f
                nf[n, NF_M2] += f
                nf[n, NF_E] += f * cf[c, CF_HVAP]
        elif ci[c, CI_COMB] != B_NONE:
            adv = m.ctrl_f[U_SPARK] + cf[c, CF_SPARK]
            if s0 < -adv <= s1 and nf[n, NF_V] < 0.6 * (cf[c, CF_VC] + cf[c, CF_VDISP]):
                nf[n, NF_Y1], nf[n, NF_Y2] = nf[n, NF_M1] / nf[n, NF_M], nf[n, NF_M2] / nf[n, NF_M]
                ignite(m, c, n, s1)

        dmf = burn(m, c, n, s1, dt)
        if dmf > 0.0:
            nf[n, NF_M2] -= dmf
            nf[n, NF_M1] += dmf * (1.0 + afr)
            tot = cf[c, CF_INJ] if ci[c, CI_COMB] == B_DIESEL else cf[c, CF_MF0]
            if cf[c, CF_CA50] > 900.0 and cf[c, CF_XB] >= 0.5 * tot:
                cf[c, CF_CA50] = s1
        if ci[c, CI_FIRED] and s1 > cf[c, CF_EVO]:
            ci[c, CI_FIRED] = 0  # the opening exhaust valve blows the flame out

        chamber_state(m, c, n)
        p = nf[n, NF_P]
        # the burned gas expands on its own while fresh charge flows in underneath
        nf[n, NF_TBURN] = (nf[n, NF_TBURN] * exp(nf[n, NF_R] / nf[n, NF_CP] * log(p / p_old)) if cf[c, CF_EVO] < a1 < cf[c, CF_IVC]
                           else nf[n, NF_T])
        nf[n, NF_PDOT] = (p - p_old) / dt
        pback = pcase
        if ci[c, CI_CASE] >= 0:  # crankcase under the piston (two-strokes)
            k = ci[c, CI_CASE]
            nf[k, NF_DV] = -(V1 - V0)
            pback = nf[k, NF_PBAR]
        work = (pbar - pback) * (V1 - V0)
        if da > 1e-4:
            torque += work / rad
        else:  # crank (almost) standing still
            torque += (pbar - pback) * (chamber_volume(cf, c, kind, a0 + 0.01) - V0) / (0.01 * DEG)
        cf[c, CF_WORK] += work
        cf[c, CF_QWACC] += q * dt
        cf[c, CF_PMAXACC] = max(cf[c, CF_PMAXACC], p)
        cf[c, CF_TMAXACC] = max(cf[c, CF_TMAXACC], nf[n, NF_T])
        cf[c, CF_THPREV] = a1 - per if wrap else a1
        cf[c, CF_ANG] = cf[c, CF_THPREV] + 0.5 * da
        if a0 < cf[c, CF_EVO] <= a1:  # publish the results of the finished cycle
            cf[c, CF_IMEP] = cf[c, CF_WORK] / cf[c, CF_VDISP]
            cf[c, CF_WORK] = 0.0
            cf[c, CF_PMAX], cf[c, CF_PMAXACC] = cf[c, CF_PMAXACC], 0.0
            cf[c, CF_TMAX], cf[c, CF_TMAXACC] = cf[c, CF_TMAXACC], 0.0
            cf[c, CF_QW], cf[c, CF_QWACC] = cf[c, CF_QWACC], 0.0
            cf[c, CF_CA50OUT] = cf[c, CF_CA50]
            cf[c, CF_KNOCKOUT] = cf[c, CF_KNOCK]
            cf[c, CF_TEXH] = nf[n, NF_T]
            if ci[c, CI_CASE] >= 0:
                cf[c, CF_FUELCYC], cf[c, CF_FUELACC] = cf[c, CF_FUELACC], 0.0
            ci[c, CI_CYCLES] += 1
            if cf[c, CF_CA50SET] > 0.0 and cf[c, CF_CA50] < 900.0:
                # self-tuning ignition: steer combustion phasing to the requested CA50
                cf[c, CF_SPARK] = min(max(cf[c, CF_SPARK] + 0.35 * (cf[c, CF_CA50] - cf[c, CF_CA50SET]), 0.0), 50.0)
    return torque


@nb.njit(**FAST)
def knock_integral(m, dt):
    """Livengood-Wu autoignition integral with the Douglas-Eyzat delay (reported, not applied)."""
    cf, ci, nf = m.cyl_f, m.cyl_i, m.nodes_f
    for c in range(ci.shape[0]):
        if ci[c, CI_COMB] == B_DIESEL or not ci[c, CI_FIRED] or cf[c, CF_CA50] < 900.0:
            continue
        n = ci[c, CI_NODE]
        p = nf[n, NF_P]
        Tu = cf[c, CF_TIGN] * exp(0.25 * log(max(p / cf[c, CF_PIGN], 0.05)))
        tau = 17.68e-3 * (m.amb[5] / 100.0) ** 3.402 * exp(-1.7 * log(p / 101325.0) + 3800.0 / Tu)
        cf[c, CF_KNOCK] += dt / tau


@nb.njit(**FAST)
def crankshaft(m, dt, torque):
    """Crank speed: held by a dyno, or free with inertia, friction, load, starter and limiter."""
    x, u = m.crank, m.ctrl_f
    om = x[X_OMEGA]
    x[X_TGAS] = torque
    sp = abs(om) * x[X_STROKE] / pi
    pk = 0.0
    for c in range(m.cyl_f.shape[0]):
        pk += m.cyl_f[c, CF_PMAX]
    pk /= max(m.cyl_f.shape[0], 1)
    # Chen & Flynn (1965) friction mean effective pressure
    fmep = x[X_FA] + x[X_FB] * pk + x[X_FC] * sp + x[X_FD] * sp * sp
    tf = fmep * x[X_VDISP] / (2.0 * pi * x[X_NREV])
    x[X_TFRIC] = tf
    x[X_TAVG] += (torque - tf - x[X_TAVG]) * min(dt * max(om, 20.0) / (4.0 * pi * x[X_NREV]), 1.0)
    rpm = om * 30.0 / pi
    if u[U_LIMIT] > 0.0:  # ignition-cut limiter with hysteresis
        if rpm > u[U_LIMIT]:
            x[X_CUT] = 1.0
        elif rpm < u[U_LIMIT] - 120.0:
            x[X_CUT] = 0.0
    if x[X_MODE] == MODE_DYNO:
        tgt = u[U_RPM] * pi / 30.0
        x[X_OMEGA] += (tgt - om) * min(dt / 0.02, 1.0)
        x[X_TLOAD] = torque - tf
        u[U_SPARE] = 0.0
        return
    load = u[U_LOAD] * (rpm / 1000.0) ** 2 if x[X_LOADSPD] > 0.5 else u[U_LOAD]
    start = 0.0
    if u[U_STARTER] > 0.5 and rpm < 350.0:
        start = 7.0e5 * x[X_VDISP] / (2.0 * pi) * (1.0 - rpm / 350.0) + tf
    net = torque + start - (tf + load) * min(max(om, 0.0) / 3.0, 1.0)
    x[X_TLOAD], x[X_TNET] = load, net
    x[X_OMEGA] = max(om + dt * net / x[X_INERTIA], 0.0)
    if u[U_IDLE] > 0.0:  # idle air control, a slow integrator with a proportional part
        err = (u[U_IDLE] - rpm) / u[U_IDLE]
        x[X_TNET] = net
        m.ctrl[U_SPARE] = min(max(m.ctrl[U_SPARE] + dt * 0.12 * err, 0.0), 0.3)
        u[U_SPARE] = min(max(m.ctrl[U_SPARE] + 0.15 * err, 0.0), 0.4)
    else:
        u[U_SPARE] = 0.0
