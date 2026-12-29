"""Compiled kernels, part 4: one complete time step, and the frame loop called from Python."""
from math import ceil, pi, sin, sqrt

import numba as nb
import numpy as np

from . import flow
from .cylinder import DEG, chambers, heat_coefficient, knock_integral
from .._jit import FAST, INLINE, STRICT
from .lattice import lattice
from .layout import *  # noqa: F401,F403
from .nodes import couple, flow_noise, jets, perforates, volumes
from .openings import openings
from .shafts import shafts

COEFF_EVERY = 48  # frames between updates of the slowly varying wall coefficients
NEAR = 0.98  # largest Courant number of a step; the scheme is stable up to 1, and steps beyond it are repeated
PIPE_NOISE = 0.08  # about 160 eddies of 0.07 D share a cross-section; their pushes add up as 1/sqrt(160)


@nb.njit(**FAST)
def ghosts(m):
    """Ghost cells: mirror images behind rigid walls, smooth extrapolation everywhere else."""
    S, W = m.S, m.W
    for e in range(m.ports_i.shape[0]):
        i, s = m.ports_i[e, PI_CELL], m.ports_i[e, PI_SIGN]
        ip = m.ports_i[e, PI_PIPE]
        n = m.pipe_i[ip, 1] - m.pipe_i[ip, 0]
        wall = m.nodes_i[m.ports_i[e, PI_NODE], NI_KIND] == N_WALL
        if wall:
            for k in range(NG):
                g, q = i - s * (k + 1), i + s * min(k, n - 1)
                S[RHO, g] = S[RHO, q]
                W[W_U, g] = -W[W_U, q]
                W[W_P, g], W[W_C, g] = W[W_P, q], W[W_C, q]
                W[W_Y1, g], W[W_Y2, g] = W[W_Y1, q], W[W_Y2, q]
            continue
        a = i
        b = i + s if n > 1 else a
        c = i + 2 * s if n > 2 else b
        r0, u0, p0 = S[RHO, a], W[W_U, a], W[W_P, a]
        dr, du, dp = r0 - S[RHO, b], u0 - W[W_U, b], p0 - W[W_P, b]
        d1, d2 = W[W_Y1, a] - W[W_Y1, b], W[W_Y2, a] - W[W_Y2, b]
        if abs(dp) > 0.1 * p0 or abs(dr) > 0.1 * r0 or abs(du) > 0.1 * W[W_C, a]:
            # strong gradients: keep only the slope both neighbours agree on
            e1, e2, e3 = S[RHO, b] - S[RHO, c], W[W_U, b] - W[W_U, c], W[W_P, b] - W[W_P, c]
            dr = (min(abs(dr), abs(e1)) if dr > 0 else -min(abs(dr), abs(e1))) if dr * e1 > 0 else 0.0
            du = (min(abs(du), abs(e2)) if du > 0 else -min(abs(du), abs(e2))) if du * e2 > 0 else 0.0
            dp = (min(abs(dp), abs(e3)) if dp > 0 else -min(abs(dp), abs(e3))) if dp * e3 > 0 else 0.0
            dr = min(max(dr, -0.2 * r0), 0.2 * r0)
            dp = min(max(dp, -0.2 * p0), 0.2 * p0)
        for k in range(NG):
            g = i - s * (k + 1)
            S[RHO, g] = r0 + (k + 1) * dr
            W[W_U, g] = u0 + (k + 1) * du
            W[W_P, g] = p0 + (k + 1) * dp
            W[W_C, g] = W[W_C, a]
            W[W_Y1, g] = min(max(W[W_Y1, a] + (k + 1) * d1, 0.0), 1.0)
            W[W_Y2, g] = min(max(W[W_Y2, a] + (k + 1) * d2, 0.0), 1.0)


@nb.njit(**FAST)
def floors(m):
    """Repair cells that have run into the validity limits of the model, and count them."""
    S, G, W = m.S, m.G, m.W
    bad = 0
    mach = 0.0
    tmax = 0.0
    for i in range(S.shape[1]):
        if G[G_IV, i] <= 0.0:
            continue
        if S[RHO, i] < 1e-5:
            f = 1e-5 / max(S[RHO, i], 1e-12)
            for v in (RHO, MOM, ENE, SP1, SP2, TKE):
                S[v, i] *= f
            bad += 1
        if S[TEM, i] <= 60.5:  # reset the energy to match the floor temperature
            ri = 1.0 / S[RHO, i]
            u = S[MOM, i] * ri
            _, _, e = flow.gas(m.TH, 61.0, S[SP1, i] * ri, S[SP2, i] * ri)
            S[ENE, i] = S[RHO, i] * (e + 0.5 * u * u)
            S[TEM, i] = 61.0
            bad += 1
        S[SP1, i] = min(max(S[SP1, i], 0.0), S[RHO, i])
        S[SP2, i] = min(max(S[SP2, i], 0.0), S[RHO, i])
        S[TKE, i] = min(max(S[TKE, i], 0.0), S[RHO, i] * 1e5)
        mach = max(mach, abs(W[W_U, i]) / W[W_C, i])
        tmax = max(tmax, S[TEM, i])
    m.diag[D_FLOOR] += bad
    m.diag[D_MAXMACH] = max(mach, m.diag[D_MAXMACH] * 0.9999)
    m.diag[D_MAXT] = tmax


@nb.njit(**FAST)
def advance(m, dt, mixing, nsc, turbulent):
    """One time step of the whole network.

    Returns the fastest wave rate found by the Riemann solvers. If dt turns out to violate the
    stability limit nothing has been changed yet: the caller repeats with a smaller step.
    """
    S, W, G, TH = m.S, m.W, m.G, m.TH
    n = S.shape[1]
    flow.k_prims(n, S, W, TH)
    if flow.k_coldest(n, S, G[G_IV]) > 60.5:
        m.diag[D_COLD] = 0.0
    else:  # an end that sucks far too hard takes more heat than there is; a dip in a violent shock heals by itself
        m.diag[D_COLD] += 1.0
        if m.diag[D_COLD] >= 3.0:
            floors(m)
            flow.k_prims(n, S, W, TH)
    ghosts(m)
    flow.k_flatten(n, W)
    fl = W[W_FLAT]
    flow.k_edges(n, S[RHO], fl, W[W_EDGE], W[W_EDGE + 1])
    flow.k_edges(n, W[W_U], fl, W[W_EDGE + 2], W[W_EDGE + 3])
    flow.k_edges(n, W[W_P], fl, W[W_EDGE + 4], W[W_EDGE + 5])
    flow.k_trace(n, dt, S, W, G)
    for k in range(nsc):  # composition: only the gases actually present are transported
        flow.k_edges(n, W[W_Y1 + k], fl, W[W_EDGE + 6 + 2 * k], W[W_EDGE + 7 + 2 * k])
        flow.k_trace_scalar(n, dt, W[W_U], G[G_IDX], W[W_Y1 + k], W[W_EDGE + 6 + 2 * k],
                            W[W_EDGE + 7 + 2 * k], W[W_L + 3 + k], W[W_R + 3 + k])
    rate = flow.k_hllc(n, W, G, TH)
    if dt * rate > 1.0:
        return rate
    if mixing:
        flow.k_mixing(n, S, W, G, TH)
    if turbulent:
        flow.k_turbulent_flux(n, S, W)
        if m.amb[10] > 0.0:
            flow.k_stress(n, dt, S, W, G, m.rnd, m.amb[10] * PIPE_NOISE)

    for c in range(m.cyl_i.shape[0]):
        r = m.cyl_i[c, CI_ROT]
        da = m.crank[r, X_OMEGA] * dt / DEG * abs(m.cyl_f[c, CF_RATIO]) if r >= 0 else 0.0
        m.cyl_f[c, CF_ANG] = m.cyl_f[c, CF_THPREV] + 0.5 * da
    openings(m, dt)
    couple(m, dt)

    flow.k_update(n, dt, S, W, G)
    for k in range(nsc):
        flow.k_update_scalar(n, dt, S[SP1 + k], W[W_F + 3 + k], G)
    if turbulent:
        flow.k_update_scalar(n, dt, S[TKE], W[W_F + 5], G)
        flow.k_turbulent_source(n, dt, S, G)
    flow.k_friction_heat(n, dt, S, W, G, TH)
    a, g, h = m.modes[0], m.modes[1], m.modes[2]
    nm = m.modes.shape[1]
    for j in range(0, nm, 2):
        flow.k_memory_u(n, dt, S[MOM], S[RHO], m.Z[j], m.Z[j + 1], G[G_VR], a[j], g[j], a[j + 1], g[j + 1])
        flow.k_memory_t(n, dt, S[ENE], W[W_RCP], S[TEM], m.Z[nm + j], m.Z[nm + j + 1], G[G_KR],
                        a[j], h[j], a[j + 1], h[j + 1])
    if m.perf_i.shape[0] > 0:
        perforates(m, dt)
    if m.cyl_i.shape[0] > 0:
        chambers(m, dt)
    volumes(m, dt)
    if m.cham_i.shape[0] > 0:
        lattice(m, dt)
    shafts(m, dt)
    return rate


@nb.njit(**INLINE)
def tap(m, array, row, col):
    """One number out of the machinery, for sensors and signal probes."""
    if array == A_NODE:
        return m.nodes_f[row, col]
    if array == A_VALVE:
        return m.valves_f[row, col]
    if array == A_NECK:
        return m.necks_f[row, col]
    if array == A_CYL:
        return m.cyl_f[row, col]
    if array == A_ROT:
        return m.crank[row, col]
    if array == A_TURBO:
        return m.turbo_f[row, col]
    if array == A_PORT:
        return m.ports_f[row, col]
    if array == A_LOAD:
        return m.loads_f[row, col]
    if array == A_CLUTCH:
        return m.links_f[row, col]
    return m.ctrl[row]


@nb.njit(**FAST)
def record(m, f, probe_out):
    """Sample every probe (linear interpolation between cell centres)."""
    S, nf = m.S, m.nodes_f
    for k in range(m.probes_i.shape[0]):
        i = m.probes_i[k, 1]
        if m.probes_i[k, 0] == P_TAP:
            probe_out[k, f, 0] = tap(m, m.probes_i[k, 2], i, m.probes_i[k, 3])
        elif m.probes_i[k, 0] == P_PIPE:
            w = m.probes_f[k, 0]
            j = i + 1
            r0, r1 = 1.0 / S[RHO, i], 1.0 / S[RHO, j]
            p = 0.0
            # pressure from the updated conserved state, not from the start-of-step primitives
            for q, wt, ri in ((i, 1.0 - w, r0), (j, w, r1)):
                y1, y2, u = S[SP1, q] * ri, S[SP2, q] * ri, S[MOM, q] * ri
                R, cv, e = flow.gas(m.TH, S[TEM, q], y1, y2)
                T = S[TEM, q] + (S[ENE, q] * ri - 0.5 * u * u - e) / cv
                p += wt * S[RHO, q] * R * T
                probe_out[k, f, 1] = T if q == i else (1.0 - w) * probe_out[k, f, 1] + w * T
            probe_out[k, f, 0] = p
            probe_out[k, f, 2] = (1.0 - w) * S[RHO, i] + w * S[RHO, j]
            probe_out[k, f, 3] = (1.0 - w) * S[MOM, i] * r0 + w * S[MOM, j] * r1
            probe_out[k, f, 4] = (1.0 - w) * S[SP1, i] * r0 + w * S[SP1, j] * r1
            probe_out[k, f, 5] = (1.0 - w) * S[SP2, i] * r0 + w * S[SP2, j] * r1
            probe_out[k, f, 6] = (1.0 - w) * S[TKE, i] * r0 + w * S[TKE, j] * r1
        else:
            probe_out[k, f, 0] = nf[i, NF_P]
            probe_out[k, f, 1] = nf[i, NF_T]
            volume = m.nodes_i[i, NI_KIND] == N_VOLUME and nf[i, NF_V] > 0  # true density, covolume included
            probe_out[k, f, 2] = nf[i, NF_M] / nf[i, NF_V] if volume else nf[i, NF_P] / (nf[i, NF_R] * nf[i, NF_T])
            probe_out[k, f, 3] = 0.0
            probe_out[k, f, 4] = nf[i, NF_Y1]
            probe_out[k, f, 5] = nf[i, NF_Y2]
            probe_out[k, f, 6] = nf[i, NF_K]


@nb.njit(**FAST)
def excitation(m, f, fdt, out):
    """What shakes the engine's structure in this frame: forces and impacts, all in newton."""
    cf, vf = m.cyl_f, m.valves_f
    a = b = c = d = 0.0
    for k in range(cf.shape[0]):
        a += (m.nodes_f[m.cyl_i[k, CI_NODE], NF_P] - m.amb[0]) * cf[k, CF_AP]
        b += cf[k, CF_POSC] * cf[k, CF_AP]
        d += cf[k, CF_SLAP]
        cf[k, CF_SLAP] = 0.0
    for k in range(vf.shape[0]):
        c += vf[k, VF_HIT]
        vf[k, VF_HIT] = 0.0
    out[M_GAS, f], out[M_KNOCK, f], out[M_VALVE, f], out[M_SLAP, f] = a, b, c / fdt, d / fdt
    tone = 0.0  # wheels and lobes sing at their passing frequency (sound pressure at 1 m)
    for t in range(m.turbo_f.shape[0]):
        tf = m.turbo_f
        if tf[t, TF_WHINE] > 0.0:
            n = tf[t, TF_SPEED] / max(tf[t, TF_NMAX], 1.0)  # sound power about as speed to the fifth
            tone += tf[t, TF_WHINE] * n * n * sqrt(n) * sin(2.0 * pi * tf[t, TF_PHASE] * tf[t, TF_BLADES])
    out[M_TONE, f] = tone


@nb.njit(**FAST)
def snapshot(m, cells, nodes):
    """Store p, T, u, y1, k of every cell and p, T, y1, V of every node (for the view of the machine)."""
    S, nf = m.S, m.nodes_f
    for i in range(S.shape[1]):
        ri = 1.0 / S[RHO, i]
        y1, y2 = S[SP1, i] * ri, S[SP2, i] * ri
        R = m.TH[0, 12] + y1 * m.TH[1, 12] + y2 * m.TH[2, 12]
        cells[0, i] = S[RHO, i] * R * S[TEM, i]
        cells[1, i] = S[TEM, i]
        cells[2, i] = S[MOM, i] * ri
        cells[3, i] = y1
        cells[4, i] = S[TKE, i] * ri
    for n in range(nf.shape[0]):
        nodes[0, n], nodes[1, n], nodes[2, n], nodes[3, n] = nf[n, NF_P], nf[n, NF_T], nf[n, NF_Y1], nf[n, NF_V]


@nb.njit(**STRICT)
def healthy(m):
    s = 0.0
    e = m.S[ENE]
    for i in range(e.shape[0]):
        s += abs(e[i])
    for i in range(m.nodes_f.shape[0]):
        s += abs(m.nodes_f[i, NF_P]) + abs(m.nodes_f[i, NF_T])
    for r in range(m.crank.shape[0]):
        s += abs(m.crank[r, X_OMEGA])
    return s < 1e300


@nb.njit(**FAST)
def seed_random(seed):
    np.random.seed(seed)


@nb.njit(**FAST)
def run(m, nframes, fdt, cfl, mixing, nsc, turbulent, probe_out, src_out, crank_out, mech_out, snap_every, snap_cells,
        snap_nodes, snap_valves, snap_shafts):
    """Advance by nframes output samples of length fdt, sub-stepping as stability demands."""
    S, G = m.S, m.G
    n = S.shape[1]
    nsrc = src_out.shape[0]
    has_jet = False
    for k in range(m.necks_i.shape[0]):
        has_jet |= m.necks_i[k, K_KIND] == NK_JET
    steps = 0
    near = max(cfl, NEAR) if cfl > 0.85 else cfl  # a smaller number was asked for on purpose
    for f in range(nframes):
        frame = int(m.diag[D_FRAME])
        for k in range(NU):  # controls glide to their targets in about 5 ms
            if k != U_SPARE:
                m.ctrl_f[k] += (m.ctrl[k] - m.ctrl_f[k]) * min(fdt / m.ctrl_tau[k], 1.0)
        if frame % COEFF_EVERY == 0:
            flow.k_coefficients(n, S, G, m.TH, 1.0 if frame == 0 else min(COEFF_EVERY * fdt / 0.008, 1.0))
        for c in range(m.cyl_i.shape[0]):
            heat_coefficient(m, c, m.cyl_i[c, CI_NODE])
        for q in range(nsrc):
            for j in range(SRC_CH):
                src_out[q, f, j] = 0.0
        left = fdt
        rate = m.diag[D_RATE]
        nsub = 0
        while left > 1e-9 * fdt and nsub < 2000:
            # whole steps per sample: a sample that needs a trace more than one step gets one longer step, not two
            dt = left / max(1.0, ceil(left * rate / near - 1e-9))
            rate = advance(m, dt, mixing, nsc, turbulent)
            if dt * rate > 1.0:  # rejected
                rate *= 1.1
                continue
            left -= dt
            nsub += 1
            wt = dt / fdt
            for e in range(m.ports_i.shape[0]):
                q = m.ports_i[e, PI_SRC]
                if q >= 0:
                    v = -m.ports_f[e, PF_V]
                    src_out[q, f, 0] += wt * v * m.ports_f[e, PF_A]
                    src_out[q, f, 1] += wt * v
                    src_out[q, f, 2] += wt * abs(m.ports_f[e, PF_MDOT]) / (m.ports_f[e, PF_A] * max(abs(v), 1e-6))
                    src_out[q, f, 3] += wt * m.ports_f[e, PF_T]
            for k in range(m.necks_i.shape[0]):
                q = m.necks_i[k, K_SRC]
                if q >= 0:
                    v = m.necks_f[k, KF_Q] * m.necks_i[k, K_OPEN]
                    src_out[q, f, 0] += wt * v
                    src_out[q, f, 1] += wt * v / max(m.necks_f[k, KF_AREA], 1e-9)
                    src_out[q, f, 2] += wt * m.necks_f[k, KF_RHO]
                    src_out[q, f, 3] += wt * 300.0
        m.diag[D_RATE] = rate
        if not healthy(m):
            return -1
        steps += nsub
        if has_jet:
            jets(m, fdt, frame, nsub)
        if m.amb[3] > 0.0:
            flow_noise(m, fdt)
        if len(m.react) > 0 and frame % 4 == 0:
            flow.k_react(m.react, 4.0 * fdt, S, m.amb[4], m.amb[6], m.amb[7])
        if m.cyl_i.shape[0] > 0:
            knock_integral(m, fdt)
        crank_out[f, 0] = m.crank[0, X_ANGLE]
        crank_out[f, 1] = m.crank[0, X_OMEGA] * 30.0 / pi
        crank_out[f, 2] = m.crank[0, X_TSHOW]
        excitation(m, f, fdt, mech_out)
        if frame % 8 == 0:
            floors(m)
        record(m, f, probe_out)
        if snap_every > 0 and f % snap_every == 0 and f // snap_every < snap_cells.shape[0]:
            q = f // snap_every
            snapshot(m, snap_cells[q], snap_nodes[q])
            for k in range(m.valves_f.shape[0]):
                snap_valves[q, k] = m.valves_f[k, VF_NOW]
            for k in range(m.crank.shape[0]):
                snap_shafts[q, k] = m.crank[k, X_ANGLE]
        m.diag[D_TIME] += fdt
        m.diag[D_FRAME] += 1.0
    m.diag[D_NSUB] = steps / max(nframes, 1)
    return steps
