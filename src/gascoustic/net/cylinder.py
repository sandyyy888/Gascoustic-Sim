"""Compiled kernels, part 3: combustion chambers, their turbulence and flame.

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
KERNEL = 1.0e-3  # radius of the flame kernel left by the spark, m
C_BETA, C_EPS = 1.5, 5.5  # mean flow -> turbulence and its decay; give u' = 0.5 mean piston speeds at top
# dead centre without tumble (Hill & Zhang 1994) and 0.8 to 1.0 with strong tumble
FLAME = 1.6  # speed at which a fully grown flame swallows fresh gas, over u'. Correlations scatter from 1 to 2
# (Guelder 1984; Keck 1982); this value makes the main burn last 18 to 25 degrees, as usual at full load


@nb.njit(**INLINE)
def crank_slider(r, L, off, ang):
    """Distance of the piston from its top position."""
    a = ang * DEG
    s = r * sin(a) - off
    return r + L - r * cos(a) - sqrt(L * L - s * s)


@nb.njit(**INLINE)
def chamber_volume(cf, c, kind, ang):
    """Volume at a chamber angle (degrees)."""
    if kind == C_PISTON:
        return cf[c, CF_VC] + cf[c, CF_AP] * crank_slider(cf[c, CF_R], cf[c, CF_L], cf[c, CF_OFF], ang)
    if kind == C_OPPOSED:
        return (cf[c, CF_VC] + cf[c, CF_AP] * crank_slider(cf[c, CF_R], cf[c, CF_L], 0.0, ang)
                + cf[c, CF_AP2] * crank_slider(cf[c, CF_R2], cf[c, CF_L2], 0.0, cf[c, CF_TH2]))
    # rotary: the chamber volume is exactly sinusoidal in 2/3 of the eccentric-shaft angle
    return cf[c, CF_VC] + 0.5 * cf[c, CF_VDISP] * (1.0 - cos(ang * DEG * (2.0 / 3.0)))


@nb.njit(**INLINE)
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
    """Woschni (1967) in-cylinder heat transfer coefficient; pressure ringing during knock tears
    at the boundary layer and raises it."""
    cf, nf, x = m.cyl_f, m.nodes_f, m.crank
    r = m.cyl_i[c, CI_ROT]
    if r >= 0:
        cf[c, CF_SPM] = max(abs(x[r, X_OMEGA] * cf[c, CF_RATIO]) * 2.0 * cf[c, CF_R] / pi, 0.1)
    sp = cf[c, CF_SPM]
    a = cf[c, CF_ANG]
    if m.cyl_i[c, CI_KIND] == C_ROTARY:
        sp *= 3.0
    elif m.cyl_i[c, CI_KIND] == C_OPPOSED:
        sp *= 2.0
    closed = a < cf[c, CF_EVO] or a > cf[c, CF_IVC]
    w = (2.28 if closed else 6.18) * sp
    if m.cyl_i[c, CI_FIRED] and closed and cf[c, CF_PIVC] > 0.0:
        pm = cf[c, CF_PIVC] * exp(1.3 * log(cf[c, CF_VIVC] / nf[n, NF_V]))
        w += (3.24e-3 * cf[c, CF_VDISP] * cf[c, CF_TIVC] / (cf[c, CF_PIVC] * cf[c, CF_VIVC])
              * max(nf[n, NF_P] - pm, 0.0))
    p, T = nf[n, NF_P] * 1e-3, nf[n, NF_T]
    ring = 1.0
    if cf[c, CF_POSC] != 0.0 or cf[c, CF_VOSC] != 0.0:
        ring += min(sqrt(cf[c, CF_POSC] ** 2 + (cf[c, CF_VOSC] / 4e4) ** 2) / 4e5, 2.5)
    cf[c, CF_HCOEF] = ring * cf[c, CF_HMULT] * 3.26 * exp(-0.2 * log(cf[c, CF_BORE]) + 0.8 * log(p)
                                                           - 0.55 * log(T) + 0.8 * log(w))


@nb.njit(**INLINE)
def stir(m, c, n, dt, V0, V1):
    """Turbulence in the chamber: the K-k model (Borgnakke; Poulos & Heywood 1983).

    Jets through the valves bring kinetic energy. Most of it is mean motion that decays into
    turbulence; a share `tumble` rolls as one large vortex that keeps its energy while the chamber
    is tall and breaks up when the piston flattens it, just when the flame needs it.
    """
    cf, nf, ni = m.cyl_f, m.nodes_f, m.nodes_i
    ma = nf[n, NF_M]
    e_in, m_in = 0.0, 0.0
    for e in range(ni[n, NI_P0], ni[n, NI_P0] + ni[n, NI_NP]):
        md = m.ports_f[e, PF_MDOT]
        if md > 0.0:
            v = m.ports_i[e, PI_VALVE]
            a = m.valves_f[v, VF_NOW] if v >= 0 else m.ports_f[e, PF_A]
            w = md / (nf[n, NF_P] / (nf[n, NF_R] * m.ports_f[e, PF_T]) * max(a, 1e-7))
            w = min(w, 400.0)
            e_in += md * 0.5 * w * w
            m_in += md
    for j in range(ni[n, NI_K0], ni[n, NI_K0] + ni[n, NI_NK]):
        k = m.nk_list[j]
        x = m.necks_f[k, KF_MDOT] * (1.0 if m.necks_i[k, K_B] == n else -1.0)
        if x > 0.0:
            w = min(x / (max(m.necks_f[k, KF_RHO], 0.05) * max(m.necks_f[k, KF_AEFF], 1e-8)), 400.0)
            e_in += x * 0.5 * w * w
            m_in += x
    B = cf[c, CF_BORE]
    h = max(V1 / (0.25 * pi * B * B), 1e-3)
    L = min(h, 0.5 * B)  # size of the largest eddies
    KM, KR, KT = cf[c, CF_KM], cf[c, CF_TUMB], cf[c, CF_KT]
    s = cf[c, CF_TSHARE]
    up = sqrt(max(KT, 0.0) * (2.0 / 3.0))
    # decay of the mean motion into turbulence, per kg
    q = 0.3307 * C_BETA * sqrt(max(KT, 1e-6)) / L
    tall = min(max((h / B - 0.30) / 0.55, 0.0), 1.0)
    q_tumble = q * (0.12 + 1.6 * (1.0 - tall))
    squeeze = -(V1 - V0) / max(V1, 1e-9)  # relative density rise during this step
    g = dt / ma
    p_m = KM * (1.0 - exp(-q * dt))
    p_t = KR * (1.0 - exp(-q_tumble * dt))
    eps = C_EPS * up * up * up / L
    KM += g * ((1.0 - s) * e_in - m_in * KM) - p_m
    KR += g * (s * e_in - m_in * KR) - p_t + KR * squeeze * (0.5 if tall > 0.0 else 0.0)
    KT += p_m + p_t - g * m_in * KT + (2.0 / 3.0) * KT * squeeze
    KT /= 1.0 + dt * eps / max(KT, 1e-9)
    cf[c, CF_KM], cf[c, CF_TUMB], cf[c, CF_KT] = max(KM, 0.0), max(KR, 0.0), max(KT, 1e-4)
    cf[c, CF_UP] = sqrt(cf[c, CF_KT] * (2.0 / 3.0)) * cf[c, CF_TURB]


@nb.njit(**INLINE)
def ignite(m, c, n, s_ang):
    """Spark event: decide whether this cycle fires and set its initial conditions."""
    cf, ci, nf = m.cyl_f, m.cyl_i, m.nodes_f
    r = max(ci[c, CI_ROT], 0)
    y1, y2 = nf[n, NF_Y1], nf[n, NF_Y2]
    air = max(1.0 - y1 - y2, 1e-6)
    phi = y2 * m.amb[4] / air
    ok = m.ctrl_f[U_IGN] > 0.5 and m.crank[r, X_CUT] < 0.5 and ci[c, CI_COMB] != B_NONE and ci[c, CI_PLUGS] > 0
    ok = ok and 0.5 < phi < 2.0 and y1 < 0.45
    cf[c, CF_XB] = 0.0
    if not ok:
        ci[c, CI_FIRED] = 0
        return
    ci[c, CI_FIRED] = 1
    ci[c, CI_KNOCKED] = 0
    cf[c, CF_MF0] = nf[n, NF_M2]
    cov = cf[c, CF_COV]
    cf[c, CF_RAND1] = max(1.0 + cov * np.random.standard_normal(), 0.4)
    cf[c, CF_RAND2] = max(1.0 + 1.5 * cov * np.random.standard_normal(), 0.4)
    cf[c, CF_THIGN] = s_ang
    cf[c, CF_TIGN] = nf[n, NF_T]
    cf[c, CF_PIGN] = nf[n, NF_P]
    cf[c, CF_CA50] = cf[c, CF_CA10] = cf[c, CF_CA90] = 1e3
    cf[c, CF_UPIGN] = cf[c, CF_UP]
    rho = nf[n, NF_P] / (nf[n, NF_R] * nf[n, NF_T])
    cf[c, CF_RHOIGN] = rho
    cf[c, CF_FRE] = KERNEL
    cf[c, CF_FME] = cf[c, CF_FMB] = ci[c, CI_PLUGS] * rho * (2.0 / 3.0) * pi * KERNEL ** 3 * 0.25


@nb.njit(**INLINE)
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
        else:
            # Watson et al. (1980): fuel that mixed during the delay burns at once and hammers, the
            # rest as fast as it finds air
            z = s_ang - cf[c, CF_THIGN] - cf[c, CF_DELAY]
            total = cf[c, CF_INJ]
            if z > 0.0:
                pre = cf[c, CF_PREMIX]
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
        Tu = cf[c, CF_TIGN] * exp(0.237 * log(max(p / cf[c, CF_PIGN], 0.05)))
        y1u = min(cf[c, CF_RES], 0.6)
        y2u = cf[c, CF_MF0] / ma
        phi = y2u * afr / max(1.0 - y1u - y2u, 1e-9)
        # expansion ratio of the flame from the flame temperature rise (dissociation included)
        sigma = 1.0 + 1950.0 * min(phi, 1.0) * (1.0 - y1u) / Tu
        V = nf[n, NF_V]
        rho = (ma + mb * (sigma - 1.0)) / V  # unburned density, exact for the two zones together
        h = max(V / (0.25 * pi * cf[c, CF_BORE] ** 2), 1e-3)
        # An off-centre plug is a central plug in a chamber `travel` times wider, cut to a sector;
        # several plugs share the chamber between them.
        plugs = max(ci[c, CI_PLUGS], 1)
        tr2 = cf[c, CF_TRAVEL] ** 2
        Rb = 0.5 * cf[c, CF_BORE] * cf[c, CF_TRAVEL] / sqrt(plugs)
        vt = (mb * sigma + me - mb) / rho * tr2 / plugs
        r, rmax = cf[c, CF_FRE], sqrt(Rb * Rb + h * h)
        for _ in range(2):
            vol, area = flame_ball(r, h, Rb)
            r = min(max(r + (vt - vol) / max(area, 1e-7), 0.7 * r, KERNEL), 1.3 * r, rmax)
        cf[c, CF_FRE] = r
        area = flame_ball(r, h, Rb)[1] / tr2 * plugs
        sl = laminar_speed(Tu, p, phi, y1u)
        if sl <= 0.0:
            return 0.0
        # turbulence of the unburned gas: from the chamber model, squeezed by the growing flame
        up = cf[c, CF_UP] * cf[c, CF_RAND1] * exp(0.333 * log(max(rho * V / ma, 1.0)))
        li = min(max(0.25 * h, 1.2e-3), 0.012)  # eddies near top dead centre: about a quarter of the height
        nu = 1.5e-5 * exp(1.7 * log(Tu / 300.0)) * 101325.0 / p
        micro = li * sqrt(15.0 / max(up * li / nu, 15.0))  # Taylor microscale
        z = r / li * cf[c, CF_RAND2]
        grow = 1.0 - 1.0 / sqrt(1.0 + z * z)  # small kernels feel only small eddies
        me = min(me + dt * rho * area * (FLAME * up * grow + sl), ma)
        # the wrinkled front consumes faster than a smooth one while eddies stretch it
        dmb = min(dt * (rho * area * sl + (me - mb) * sl / micro), me - mb)
        cf[c, CF_FME], cf[c, CF_FMB] = me, mb + dmb
        dm = cf[c, CF_ETA] * cf[c, CF_MF0] * dmb / ma
        if ci[c, CI_KNOCKED]:  # the rest goes off by itself, everywhere at once
            left = max(cf[c, CF_ETA] * cf[c, CF_MF0] - cf[c, CF_XB], 0.0)
            dk = left * min(dt / 1.2e-4, 1.0)
            cf[c, CF_FMB] = min(cf[c, CF_FMB] + dk / max(cf[c, CF_MF0] * cf[c, CF_ETA], 1e-12) * ma, ma)
            cf[c, CF_FME] = max(cf[c, CF_FME], cf[c, CF_FMB])
            # half of this sudden pressure rise sloshes across the bore as sound
            cf[c, CF_VOSC] += (0.5 * dk * m.amb[9] * 0.3 / V) * 2.0 * pi * cf[c, CF_KNOCKC]
            dm += dk
    dm = min(dm, fuel, air / afr)
    cf[c, CF_XB] += dm
    return max(dm, 0.0)


@nb.njit(**FAST)
def chambers(m, dt):
    """Advance every chamber by one step; adds its torque to its shaft(s)."""
    cf, ci, nf, cr = m.cyl_f, m.cyl_i, m.nodes_f, m.crank
    afr = m.amb[4]
    pcase = m.amb[0]
    for c in range(ci.shape[0]):
        n = ci[c, CI_NODE]
        rot = ci[c, CI_ROT]
        da = cr[rot, X_OMEGA] * dt / DEG * abs(cf[c, CF_RATIO]) if rot >= 0 else 0.0
        per = cf[c, CF_PERIOD]
        a0 = cf[c, CF_THPREV]
        a1 = a0 + da
        wrap = a1 >= per
        kind = ci[c, CI_KIND]
        V0 = nf[n, NF_V]
        xa0 = V0
        if kind == C_OPPOSED:
            xa0 = cf[c, CF_AP] * crank_slider(cf[c, CF_R], cf[c, CF_L], 0.0, a0)
            r2 = ci[c, CI_ROT2]
            if r2 >= 0:
                t2 = cf[c, CF_TH2] + cr[r2, X_OMEGA] * dt / DEG * abs(cf[c, CF_RATIO2])
                cf[c, CF_TH2] = t2 - 2160.0 if t2 >= 2160.0 else t2
        V1 = chamber_volume(cf, c, kind, a1)
        p_old = nf[n, NF_P]
        # predicted mid-step pressure already includes the piston motion through PDOT
        pbar = nf[n, NF_PBAR]
        T = nf[n, NF_T]
        liner = pi * cf[c, CF_BORE] * max(V0 - cf[c, CF_VC], 0.0) / cf[c, CF_AP]
        hc = cf[c, CF_HCOEF]
        q1 = hc * cf[c, CF_AHEAD] * (T - cf[c, CF_THEAD])
        q2 = hc * cf[c, CF_APIST] * (T - cf[c, CF_TPIST])
        q3 = hc * liner * (T - cf[c, CF_TLINER])
        q = q1 + q2 + q3
        cf[c, CF_QNOW] = q
        cf[c, CF_QHEAD] += q1 * dt
        cf[c, CF_QPIST] += q2 * dt
        cf[c, CF_QLIN] += q3 * dt
        stir(m, c, n, dt, V0, V1)
        dE = dt * (nf[n, NF_DE] - q) - pbar * (V1 - V0)
        dm = dt * nf[n, NF_DM]
        d1, d2 = dt * nf[n, NF_DM1], dt * nf[n, NF_DM2]
        s1 = a1 - per if a1 > 0.5 * per else a1  # signed angle around firing TDC
        s0 = s1 - da

        lam = max(cf[c, CF_LAMBDA] * m.ctrl_f[U_LAMBDA], 0.3)
        r_ = max(rot, 0)
        fuel_on = m.ctrl_f[U_FUEL] > 0.5 and cr[r_, X_FUELCUT] < 0.5
        mode = ci[c, CI_FUEL]
        f = 0.0
        if mode == F_DIRECT and fuel_on and ci[c, CI_COMB] != B_DIESEL:
            # into the cylinder: metered to the air of the last cycle, trimmed after the intake closes
            soi = cf[c, CF_SOI]
            if a0 <= soi < a1:
                cf[c, CF_INJDONE] = 0.0
                cf[c, CF_INJ] = max(cf[c, CF_MAIR] / (afr * lam) - nf[n, NF_M2], 0.0)  # unburned fuel still in there counts
            if soi <= a1 < soi + cf[c, CF_DOI]:
                f = min(cf[c, CF_INJ] * da / cf[c, CF_DOI], max(cf[c, CF_INJ] - cf[c, CF_INJDONE], 0.0))
            elif cf[c, CF_IVC] < a1 < cf[c, CF_IVC] + 40.0 and a1 > soi:
                f = max(cf[c, CF_MAIR] / (afr * lam) - nf[n, NF_M2], 0.0) * min(da / 10.0, 1.0)
            cf[c, CF_INJDONE] += f
        elif mode == F_PREMIXED and ci[c, CI_CASE] >= 0:
            # two-strokes burn what they trap but drink what flows through the transfer ports
            for e in range(m.nodes_i[n, NI_P0], m.nodes_i[n, NI_P0] + m.nodes_i[n, NI_NP]):
                if m.ports_f[e, PF_STRAT] == 0.0:
                    x = m.ports_f[e, PF_MDOT]
                    cf[c, CF_FUELACC] += dt * x * (m.W[W_Y2, m.ports_i[e, PI_CELL]] if x > 0.0 else nf[n, NF_Y2])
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
                cf[c, CF_FUELCYC] = nf[n, NF_M2] if mode != F_DIRECT else max(cf[c, CF_MAIR] / (afr * lam), nf[n, NF_M2])
            cf[c, CF_KNOCK] = cf[c, CF_BURNED] = 0.0

        part = 1.0
        if ci[c, CI_COMB] == B_DIESEL:
            soi = -(m.ctrl_f[U_SPARK] + cf[c, CF_SPARK])
            if s0 < soi <= s1:  # injection: fuel quantity follows the pedal
                if fuel_on and cr[r_, X_CUT] < 0.5 and mode == F_DIRECT:
                    air = max(nf[n, NF_M] - nf[n, NF_M1], 0.0)
                    pedal = min(max(m.ctrl_f[U_THROTTLE], m.ctrl_f[U_SPARE]), 1.0)
                    cf[c, CF_INJ] = air / (afr * lam) * pedal
                    # Assanis et al. (2003) ignition delay; a pilot injection has warmed the charge
                    tau = 2.4e-3 * exp(-1.02 * log(nf[n, NF_P] * 1e-5) + 2100.0 / nf[n, NF_T]) * (1.0 - 0.7 * min(cf[c, CF_PILOT] * 5.0, 1.0))
                    w = cr[r_, X_OMEGA] / DEG * abs(cf[c, CF_RATIO])
                    cf[c, CF_DELAY] = min(max(tau * w, 1.0), 40.0)
                    phi = max(pedal / lam, 0.02)
                    ms = max(cf[c, CF_DELAY] / max(w, 1.0) * 1e3, 0.05)
                    cf[c, CF_PREMIX] = min(max(1.0 - 0.926 * exp(0.37 * log(phi) - 0.26 * log(ms)), 0.02), 0.8)
                    cf[c, CF_FUELCYC] = cf[c, CF_INJ]
                    cf[c, CF_THIGN] = soi
                    cf[c, CF_XB] = 0.0
                    ci[c, CI_FIRED] = 1
                    cf[c, CF_CA50] = cf[c, CF_CA10] = cf[c, CF_CA90] = 1e3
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
                ignite(m, c, n, -adv)
                part = min(max((s1 + adv) / max(da, 1e-9), 0.0), 1.0)  # the spark falls within this step

        dmf = burn(m, c, n, s1, dt * part)
        if dmf > 0.0:
            nf[n, NF_M2] -= dmf
            nf[n, NF_M1] += dmf * (1.0 + afr)
            tot = cf[c, CF_INJ] if ci[c, CI_COMB] == B_DIESEL else cf[c, CF_MF0]
            tot *= cf[c, CF_ETA]
            cf[c, CF_BURNED] = cf[c, CF_XB] / max(tot, 1e-12)
            if cf[c, CF_CA10] > 900.0 and cf[c, CF_XB] >= 0.1 * tot:
                cf[c, CF_CA10] = s1 - da * min((cf[c, CF_XB] - 0.1 * tot) / dmf, 1.0)
            if cf[c, CF_CA50] > 900.0 and cf[c, CF_XB] >= 0.5 * tot:
                cf[c, CF_CA50] = s1 - da * min((cf[c, CF_XB] - 0.5 * tot) / dmf, 1.0)
            if cf[c, CF_CA90] > 900.0 and cf[c, CF_XB] >= 0.9 * tot:
                cf[c, CF_CA90] = s1 - da * min((cf[c, CF_XB] - 0.9 * tot) / dmf, 1.0)
        if ci[c, CI_FIRED] and s1 > cf[c, CF_EVO]:
            ci[c, CI_FIRED] = 0  # the opening exhaust valve blows the flame out

        chamber_state(m, c, n)
        p = nf[n, NF_P]
        # the burned gas expands on its own while fresh charge flows in underneath
        nf[n, NF_TBURN] = (nf[n, NF_TBURN] * exp(nf[n, NF_R] / nf[n, NF_CP] * log(p / p_old)) if cf[c, CF_EVO] < a1 < cf[c, CF_IVC]
                           else nf[n, NF_T])
        nf[n, NF_PDOT] = (p - p_old) / dt
        nf[n, NF_K] = cf[c, CF_KT]
        if cf[c, CF_VOSC] != 0.0 or cf[c, CF_POSC] != 0.0:  # knock: the gas rings across the bore
            w = 2.0 * pi * cf[c, CF_KNOCKC]
            z = 0.03
            cs, sn, dc = cos(w * dt), sin(w * dt), exp(-z * w * dt)
            x, v = cf[c, CF_POSC], cf[c, CF_VOSC]
            cf[c, CF_POSC] = dc * (x * cs + v / w * sn)
            cf[c, CF_VOSC] = dc * (v * cs - x * w * sn)
            if abs(x) + abs(v) / w < 10.0:
                cf[c, CF_POSC] = cf[c, CF_VOSC] = 0.0

        pback = pcase
        if ci[c, CI_CASE] >= 0:  # crankcase under the piston (two-strokes)
            k = ci[c, CI_CASE]
            nf[k, NF_DV] -= V1 - V0
            pback = nf[k, NF_PBAR]
        work = (pbar - pback) * (V1 - V0)
        if rot >= 0:
            if da > 1e-4:
                rad = da * DEG
                if kind == C_OPPOSED and ci[c, CI_ROT2] >= 0:
                    wa = (pbar - pback) * (cf[c, CF_AP] * crank_slider(cf[c, CF_R], cf[c, CF_L], 0.0, a1) - xa0)
                    cr[rot, X_TGAS] += wa / rad * abs(cf[c, CF_RATIO])
                    r2 = ci[c, CI_ROT2]
                    cr[r2, X_TGAS] += (work - wa) / max(cr[r2, X_OMEGA] * dt, 1e-9)
                else:
                    cr[rot, X_TGAS] += work / rad * abs(cf[c, CF_RATIO])
            else:  # crank (almost) standing still
                cr[rot, X_TGAS] += ((pbar - pback) * (chamber_volume(cf, c, kind, a0 + 0.01) - V0) / (0.01 * DEG)
                                    * abs(cf[c, CF_RATIO]))
        if kind == C_PISTON:  # the rod pushes the piston against the liner; when the side changes it slaps
            sn = (cf[c, CF_R] * sin(a1 * DEG) - cf[c, CF_OFF]) / cf[c, CF_L]
            w = cr[rot, X_OMEGA] * cf[c, CF_RATIO] if rot >= 0 else 0.0
            acc = cf[c, CF_R] * w * w * (cos(a1 * DEG) + cf[c, CF_R] / cf[c, CF_L] * cos(2.0 * a1 * DEG))
            side = ((p - pback) * cf[c, CF_AP] - cf[c, CF_MREC] * acc) * sn / sqrt(1.0 - sn * sn)
            old = cf[c, CF_SIDE]
            if side * old < 0.0 and dt > 0.0:
                gap = 4.0e-5 * cf[c, CF_BORE] / 0.086
                cf[c, CF_SLAP] += cf[c, CF_MREC] * 1.651 * exp(log(abs(side - old) / dt * gap * gap / max(cf[c, CF_MREC], 1e-3)) / 3.0)
            cf[c, CF_SIDE] = side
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
            if cf[c, CF_TCOOL] > 0.0 and rot >= 0:  # walls settle where the heat flows on to coolant and oil as fast as it arrives
                time = max(per * DEG / max(cr[rot, X_OMEGA] * abs(cf[c, CF_RATIO]), 1.0), 1e-4)
                g = min(time / 0.4, 0.5)  # a real engine takes a minute; here it goes faster so that you need not wait
                cf[c, CF_THEAD] += g * (cf[c, CF_TCOOL] + cf[c, CF_RHEAD] * cf[c, CF_QHEAD] / time - cf[c, CF_THEAD])
                cf[c, CF_TPIST] += g * (cf[c, CF_TCOOL] + cf[c, CF_RPIST] * cf[c, CF_QPIST] / time - cf[c, CF_TPIST])
                cf[c, CF_TLINER] += g * (cf[c, CF_TCOOL] + cf[c, CF_RLIN] * cf[c, CF_QLIN] / time - cf[c, CF_TLINER])
            cf[c, CF_QHEAD] = cf[c, CF_QPIST] = cf[c, CF_QLIN] = 0.0
            cf[c, CF_CA50OUT], cf[c, CF_CA10O], cf[c, CF_CA90O] = cf[c, CF_CA50], cf[c, CF_CA10], cf[c, CF_CA90]
            cf[c, CF_KNOCKOUT] = cf[c, CF_KNOCK]
            cf[c, CF_TEXH] = nf[n, NF_T]
            if ci[c, CI_CASE] >= 0:
                cf[c, CF_FUELCYC], cf[c, CF_FUELACC] = cf[c, CF_FUELACC], 0.0
            ci[c, CI_CYCLES] += 1
            if cf[c, CF_KSTEP] > 0.0:  # knock control: back off at once, come back slowly
                if ci[c, CI_KNOCKED]:
                    cf[c, CF_RETARD] = min(cf[c, CF_RETARD] + cf[c, CF_KSTEP], 25.0)
                else:
                    cf[c, CF_RETARD] = max(cf[c, CF_RETARD] - 0.08 * cf[c, CF_KSTEP], 0.0)
            elif cf[c, CF_KSTEP] == -1.0:  # the same without the hammering, for smooth results: ride on the limit
                cf[c, CF_RETARD] = min(max(cf[c, CF_RETARD] + 6.0 * (cf[c, CF_KNOCK] - 0.97), 0.0), 25.0)
            if cf[c, CF_CA50SET] > -900.0 and cf[c, CF_CA50] < 900.0:
                # self-tuning ignition: steer combustion phasing to the requested CA50
                want = cf[c, CF_CA50SET] + cf[c, CF_RETARD]
                cf[c, CF_SPARK] = min(max(cf[c, CF_SPARK] + 0.35 * (cf[c, CF_CA50] - want), -25.0), 55.0)


@nb.njit(**FAST)
def knock_integral(m, dt):
    """Livengood-Wu autoignition integral with the Douaud-Eyzat delay. At 1 the end gas explodes."""
    cf, ci, nf = m.cyl_f, m.cyl_i, m.nodes_f
    for c in range(ci.shape[0]):
        if ci[c, CI_COMB] == B_DIESEL or ci[c, CI_COMB] == B_NONE or not ci[c, CI_FIRED] or ci[c, CI_KNOCKED]:
            continue
        if cf[c, CF_XB] > 0.9 * cf[c, CF_MF0] * cf[c, CF_ETA]:
            continue  # nothing left that could knock
        n = ci[c, CI_NODE]
        p = nf[n, NF_P]
        Tu = cf[c, CF_TIGN] * exp(0.237 * log(max(p / cf[c, CF_PIGN], 0.05)))
        tau = 17.68e-3 * (cf[c, CF_OCT] / 100.0) ** 3.402 * exp(-1.7 * log(p / 101325.0) + 3800.0 / Tu)
        cf[c, CF_KNOCK] += dt / tau
        if cf[c, CF_KNOCK] >= 1.0 and ci[c, CI_COMB] == B_FLAME and cf[c, CF_KSTEP] >= 0.0:  # below 0: only the index
            ci[c, CI_KNOCKED] = 1
