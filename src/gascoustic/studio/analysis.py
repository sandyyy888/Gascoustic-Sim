"""What happens inside the cylinder: work, burn rate, where the energy goes, exhaust gas.

    run = simulate(raw, {}, {"rpm": 3000})
    a = analyse_cylinder(run.session)          # p-V diagram, heat release, energy balance, exhaust gas
    a["burn"]["ca50"], a["balance"]["coolant"], a["gas"]["NO_ppm"]

The burn-rate analysis works on any pressure trace, simulated or measured (`burn_analysis`). It solves
the energy balance of the closed cylinder with real gas properties, dissociation and Woschni's wall
heat transfer; no assumption about gamma is needed.

Exhaust gas is an estimate, not a simulation of the chemistry: CO, H2, O2 and CO2 are the equilibrium
that freezes at about 1700 K during expansion; NO follows the extended Zeldovich mechanism in burned
gas that stays layered in the order in which it burned (Lavoie, Heywood & Keck 1970). Expect the right
trends and a factor of about 1.5 in NO. Unburned hydrocarbons are a rough crevice estimate. In a diesel
NO, CO and soot form in thin zones around the spray that this model does not know; they are left out.
"""
from __future__ import annotations

import math

import numpy as np

from ..gas.thermo import SPECIES, DissociationTable, equilibrium
from ..units import ConfigError
from .evaluate import Cycle, chamber, chambers, record_cycle, shaft

DEG = math.pi / 180


# --- the indicator diagram ----------------------------------------------------------------------------------
def indicator(cyc: Cycle, name, step=0.5) -> dict:
    """Pressure, volume, temperature and composition of a cylinder on a regular crank grid, 0 = firing
    top dead centre, averaged over the recorded cycles."""
    c = chamber(cyc.session, name)
    P, n = c["period"], cyc.node(name)
    a = cyc.angle - c["phase"]
    grid = np.arange(-P / 2, P / 2, step)
    first, last = math.ceil((a[0] + P / 2) / P), math.floor((a[-1] - P / 2) / P)
    if last < first:  # exactly one cycle was recorded: join its two ends
        k = math.floor((a[0] + P / 2) / P)
        a, n = np.concatenate([a, a + P]), {q: np.concatenate([v, v]) for q, v in n.items()}
        first = last = k + 1
    out = {"theta": grid, "period": P}
    for q, v in n.items():
        out[q] = np.mean([np.interp(grid + k * P, a, v) for k in range(first, last + 1)], 0)
    return out


def work_of(ind, vdisp) -> dict:
    """Indicated mean effective pressures in Pa: whole cycle, power strokes, gas exchange."""
    th, p, V = ind["theta"], ind["p"], ind["V"]
    dW = 0.5 * (p + np.roll(p, -1)) * (np.roll(V, -1) - V)
    power = (th >= -180) & (th < 180) if ind["period"] == 720 else np.ones(len(th), bool)
    return {"net": float(dW.sum() / vdisp), "gross": float(dW[power].sum() / vdisp), "pumping": float(dW[~power].sum() / vdisp)}


# --- burn rate from a pressure trace ---------------------------------------------------------------------------
class Gas:
    """Energy and gas constant of the cylinder charge, with dissociation of the burned part."""

    def __init__(self, fluid):
        self.f, self.r = fluid, fluid.reaction
        if self.r is None:
            raise ConfigError("this gas has no fuel in it")
        self.d = DissociationTable(self.r.products)

    def extra(self, T, p):
        """(energy, gas constant) that dissociation adds to a kilogram of burned gas."""
        d, D = self.d, self.d.table
        s = np.clip((np.asarray(T, float) - d.T0) / d.DT, 0, d.NT - 1.001)
        q = np.clip((np.log(np.asarray(p, float)) - d.LP0) / d.DLP, 0, d.NP - 1.001)
        i, j = s.astype(int), q.astype(int)
        f, g = s - i, q - j
        z = (1 - f) * ((1 - g) * D[:, i, j] + g * D[:, i, j + 1]) + f * ((1 - g) * D[:, i + 1, j] + g * D[:, i + 1, j + 1])
        return z[0], z[1]

    def state(self, p, V, m, y1, y2, covolume=0.0):
        """Temperature and energy per kg from pressure, volume and mass."""
        R = self.f.R(y1, y2)
        T = p * (V - m * covolume) / (m * R)
        for _ in range(6):
            T = p * (V - m * covolume) / (m * (R + y1 * self.extra(T, p)[1]))
        T = np.clip(T, 200.0, 5000.0)
        return T, self.f.e(T, y1, y2) + y1 * self.extra(T, p)[0]


def wall_heat(theta, p, V, T, rpm, geo, ref) -> np.ndarray:
    """Heat flow to the walls in W (Woschni 1967). ref: index of a point before ignition."""
    sp = rpm / 30 * geo["stroke"]
    motored = p[ref] * (V[ref] / V) ** 1.3
    w = 2.28 * sp + 3.24e-3 * geo["vdisp"] * T[ref] / (p[ref] * V[ref]) * np.maximum(p - motored, 0.0)
    h = geo.get("heat_factor", 1.0) * 3.26 * geo["bore"] ** -0.2 * (p / 1e3) ** 0.8 * T**-0.55 * w**0.8
    liner = 4 * np.maximum(V - geo["vc"], 0.0) / geo["bore"]
    return h * (geo["head_area"] * (T - geo["head"]) + geo["piston_area"] * (T - geo["piston"]) + liner * (T - geo["liner"]))


def burn_analysis(theta, p, V, m, burned, fuel, gas: Gas, rpm, geo, start=-150.0, stop=130.0, direct=False, covolume=0.0) -> dict:
    """Burned fuel against crank angle from a pressure trace of the closed cylinder.

    m: trapped mass in kg, burned/fuel: mass fractions of residual gas and fuel vapour at the start.
    direct: the fuel is injected during the cycle; `fuel` is then the injected mass over the trapped mass."""
    g = (theta >= start) & (theta <= stop)
    th, p, V = theta[g], p[g], V[g]
    dt = np.gradient(th) / (6 * rpm)
    afr, m1, mf = gas.r.afr, m * burned, m * fuel
    most = min(mf, (m - m1 - (0 if direct else mf)) / afr)  # no more fuel can burn than there is air for
    hf = 0.0
    if direct:
        hf = float(gas.f.h(330.0, 0.0, 1.0)) - gas.r.h_vap

    def energy(mb):  # charge after burning mb kg of fuel
        mass = m + (mb if direct else 0.0)
        y1 = (m1 + mb * (1 + afr)) / mass
        y2 = np.zeros_like(mb) if direct else (mf - mb) / mass
        T, e = gas.state(p, V, mass, y1, y2, covolume)
        return T, mass * e - mb * hf * direct

    mb = np.zeros(len(th))
    T, U = energy(mb)
    ref = int(np.argmin(np.abs(th + 100)))
    work = np.concatenate([[0], np.cumsum(0.5 * (p[1:] + p[:-1]) * np.diff(V))])
    for _ in range(4):
        q = wall_heat(th, p, V, T, rpm, geo, ref) * dt
        want = U[0] - work - np.concatenate([[0], np.cumsum(0.5 * (q[1:] + q[:-1]))])
        for _ in range(8):  # Newton: energies include formation enthalpy, so burning lowers the energy at given p and V
            _, a = energy(mb)
            h = max(1e-3 * mf, 1e-12)
            _, b = energy(mb + h)
            mb = np.clip(mb - (a - want) * h / np.where(np.abs(b - a) > 1e-12, b - a, -1.0), -0.2 * mf, 1.3 * mf)
        T, _ = energy(mb)
    x = mb / most
    smooth = np.convolve(np.pad(x, 4, "edge"), np.hanning(11)[1:-1] / np.hanning(11).sum(), "valid")
    rate = np.gradient(smooth, th) * most * gas.r.lhv
    q = wall_heat(th, p, V, T, rpm, geo, ref)
    out = {"theta": th, "p": p, "V": V, "T": T, "burned": smooth, "rate": rate, "wall": q, "fuel": mf, "burnable": most, "total": float(np.median(smooth[-max(len(th) // 20, 3):]))}
    top = max(out["total"], 1e-6)
    first = max(int(np.argmax(smooth > 0.5 * top)), 1)
    rise = np.maximum.accumulate(np.where(np.arange(len(x)) < first - int(60 / max(th[1] - th[0], 1e-6)), 0.0, smooth))
    for k in (2, 10, 50, 90):
        out[f"ca{k}"] = float(np.interp(k / 100 * top, rise + 1e-12 * np.arange(len(rise)), th)) if top > 0.05 else math.nan
    lv, lp = np.log(V), np.log(p)
    for key, a, b in (("n_compression", -100, max(min(out["ca2"], 0) - 25, -90) if top > 0.05 else -30), ("n_expansion", (out["ca90"] if top > 0.05 else 20) + 15, stop - 8)):
        s = (th > a) & (th < b)
        out[key] = float(-np.polyfit(lv[s], lp[s], 1)[0]) if s.sum() > 4 else math.nan
    return out


# --- exhaust gas ----------------------------------------------------------------------------------------------
def _atoms(fluid, y1, y2) -> dict:
    """Moles of each element in a kilogram of charge."""
    out = {}
    for y, c in zip((1 - y1 - y2, y1, y2), fluid.components):
        for k, v in c.atoms().items():
            out[k] = out.get(k, 0.0) + y / c.M * v
    return out


def exhaust_gas(gas: Gas, burn, m, burned, fuel, rpm, vc, ibp, covolume=0.0, layers=14, direct=False) -> dict:
    """Composition of the gas that leaves the cylinder (see the notes at the top of this file)."""
    th, p, T = burn["theta"], burn["p"], burn["T"]
    mf, mass = m * fuel, m * (1 + (fuel if direct else 0.0))
    y1, y2 = burned * m / mass, mf / mass
    atoms = _atoms(gas.f, y1, y2)
    end = int(np.argmax(th >= min(100.0, th[-1])))
    names, X = equilibrium(atoms, 1700.0, max(float(p[end]), 1e5))
    ex = dict(zip(names, X))
    M = sum(ex[s] * SPECIES[s]["M"] for s in names)
    # burned gas in layers, each at its own temperature: what burns first is compressed by what burns later
    xb = np.maximum.accumulate(np.clip(burn["burned"] / max(burn["total"], 1e-9), 0, 1))
    Yb1, Yb2 = min((burned * m + min(mf, burn["burnable"]) * (1 + gas.r.afr)) / mass, 1.0), max(mf - burn["burnable"], 0.0) / mass
    i0 = max(int(np.argmax(xb > 0.01)) - 1, 0)
    Tu0, gu = T[i0], 1.3
    Tu = Tu0 * (p / p[i0]) ** ((gu - 1) / gu)
    hu = gas.f.h(Tu, y1, y2)
    Tgrid = np.arange(1200.0, 3600.0, 20.0)

    def flame(h, pressure):  # temperature at which burned gas has the enthalpy of the fresh charge
        de, dr = gas.extra(Tgrid, pressure)
        return float(np.interp(h, gas.f.h(Tgrid, Yb1, Yb2) + Yb1 * (de + dr * Tgrid), Tgrid))

    no_end, weight, T_mean = [], [], np.zeros(len(th))
    gb = 1.25
    edges = (np.arange(layers) + 0.5) / layers
    born = [min(int(np.argmax(xb >= e)), len(th) - 2) for e in edges]
    TT = np.zeros((layers, len(th)))
    for n, k in enumerate(born):
        TT[n, k:] = flame(hu[k], p[k]) * (p[k:] / p[k]) ** ((gb - 1) / gb)
    # all layers together must fill the cylinder: shift them to the mean burned temperature from the volume
    V, R = burn["V"], gas.f.R(Yb1, Yb2)
    mb = xb * mass
    Vb = V - mass * covolume - (mass - mb) * gas.f.R(y1, y2) * Tu / p
    full = xb > 0.6
    Tb = np.where(full, p * np.maximum(Vb, 0.0) / (np.maximum(mb, 1e-12) * (R + Yb1 * gas.extra(np.clip(T, 1200, 3500), p)[1])), 0.0)
    here = np.array([[k <= j for j in range(len(th))] for k in born])
    T_mean = (TT * here).sum(0) / np.maximum(here.sum(0), 1)
    f = np.interp(th, th[full], np.clip(Tb[full] / np.maximum(T_mean[full], 1.0), 0.7, 1.05)) if full.any() else np.ones(len(th))
    TT = TT * f
    stepper = np.arange(born[0], len(th))
    ap = p[stepper]
    sp, XE = equilibrium(atoms, np.clip(TT[:, stepper], 900.0, 3600.0), np.broadcast_to(ap, (layers, len(stepper))))
    ix = {s: sp.index(s) for s in sp}
    conc = ap / (8.314462618 * np.clip(TT[:, stepper], 900.0, 3600.0)) * 1e-6  # mol per cm3
    e = {s: XE[..., ix[s]] * conc for s in ("O", "N2", "OH", "O2", "N", "NO", "H") if s in ix}
    Tz = np.clip(TT[:, stepper], 900.0, 3600.0)
    if "N2" in e:
        R1 = 7.6e13 * np.exp(-38000 / Tz) * e["O"] * e["N2"]  # Heywood, table 11.1 (mol, cm3, s)
        R2 = 6.4e9 * Tz * np.exp(-3150 / Tz) * e["N"] * e["O2"]
        R3 = 4.1e13 * e["N"] * e["OH"] if "OH" in e else 0 * R2
        dts = np.gradient(th)[stepper] / (6 * rpm)
        for n, k in enumerate(born):
            a, x = 0.0, 0.0  # share of the local equilibrium, mole fraction
            for j in range(k - stepper[0], len(stepper)):
                if Tz[n, j] < 1500:
                    break
                eq = XE[n, j, ix["NO"]]
                a = x / max(eq, 1e-30)
                source = 2 * R1[n, j] / conc[n, j] / (1 + a * R1[n, j] / max(R2[n, j] + R3[n, j], 1e-300))
                # d x/dt = source (1 - a^2), solved exactly for one step
                s = source * dts[j] / max(eq, 1e-30)
                a = (a + math.tanh(min(s, 50.0))) / (1 + a * math.tanh(min(s, 50.0)))
                x = a * eq
            no_end.append(x)
            weight.append(1.0)
    no = float(np.average(no_end, weights=weight)) if no_end else 0.0
    # unburned: charge pressed into the crevices (1.5 % of the clearance volume at wall temperature), a third of it escapes
    hc_fuel = 0.015 * vc * float(p.max()) / (gas.f.R(y1, y2) * 400.0) / mass / 3 * mf
    dry = 1 - ex.get("H2O", 0.0)
    rate = mass * rpm / 60 / (burn.get("period", 720.0) / 360)  # kg/s of exhaust per cylinder
    grams = lambda s, x: x * SPECIES[s]["M"] / M * rate * 3.6e6  # noqa: E731  g per hour
    per = lambda gh: gh / (ibp / 1e3) if ibp > 100 else math.nan  # noqa: E731
    c_atoms = gas.r.fuel.atoms().get("C", 0.0) / gas.r.fuel.M
    out = {"CO2": 100 * ex.get("CO2", 0.0) / dry, "CO": 100 * ex.get("CO", 0.0) / dry, "O2": 100 * ex.get("O2", 0.0) / dry, "H2": 100 * ex.get("H2", 0.0) / dry,
           "NO_ppm": 1e6 * no / dry, "HC_ppmC": 1e6 * hc_fuel * c_atoms / (mass / M) / dry,
           "CO_g_kWh": per(grams("CO", ex.get("CO", 0.0))), "NO_g_kWh": per(grams("NO", no) * 46.0055 / 30.0061), "CO2_g_kWh": per(grams("CO2", ex.get("CO2", 0.0))),
           "HC_g_kWh": per(hc_fuel * rpm / 60 / (burn.get("period", 720.0) / 360) * 3.6e6), "peak_burned_temperature": float(TT.max())}
    if direct:
        out |= dict.fromkeys(("CO", "H2", "NO_ppm", "HC_ppmC", "CO_g_kWh", "NO_g_kWh", "HC_g_kWh", "peak_burned_temperature"), math.nan)
    return {k: float(v) for k, v in out.items()}


# --- everything about one cylinder ------------------------------------------------------------------------------
def geometry_of(session, name) -> dict:
    c = chamber(session, name)
    return {**c, "stroke": float(shaft(session.sim.model)[_stroke()])}


def _stroke():
    from ..net import layout as L

    return L.X_STROKE


def analyse_cylinder(session, name="", cycles=3, cyc: Cycle | None = None, gas=True, measured=None) -> dict:
    """Indicator diagram, burn rate, energy balance and exhaust gas of a cylinder of a warmed-up engine.

    measured: (crank angle in degrees after firing TDC, pressure in Pa) of a real engine at this speed and
    load. Its burn rate is worked out with the trapped mass and residual gas of the simulation. If the
    trace has no reliable zero, it is shifted to the simulated pressure before compression."""
    names = chambers(session)
    if not names:
        raise ConfigError("this needs an engine")
    name = name or names[0]
    cyc = cyc or record_cycle(session, cycles)
    c, ind, rpm = geometry_of(session, name), None, session.sim.rpm
    ind = indicator(cyc, name)
    if measured is not None:
        P, x = c["period"], np.asarray(measured[0], float)
        x = (x + P / 2) % P - P / 2
        o = np.argsort(x)
        q = np.interp(ind["theta"], x[o], np.asarray(measured[1], float)[o], period=P)
        near = (ind["theta"] > -178) & (ind["theta"] < -150)
        shift = float(np.mean(ind["p"][near] - q[near]))
        ind = {**ind, "simulated_p": ind["p"], "p": q + (shift if abs(shift) > 0.02e5 else 0.0), "shift": shift}
        ind["T"] = ind["T"] * ind["p"] / ind["simulated_p"]
    out = {"name": name, "rpm": rpm, "indicator": ind, "imep": work_of(ind, c["vdisp"]), "vdisp": c["vdisp"], "period": c["period"]}
    fluid, fig = session.net.fluid, session.engine()
    if fluid.reaction is None:
        return out
    G, th = Gas(fluid), ind["theta"]
    closed = max(c.get("closes", c["period"] - 140.0) - c["period"], -c["period"] / 2)
    opens = c.get("opens", 130.0)
    direct = fluid.names[2] == "fuel" and session.net.meta.get("fuel") == "diesel"
    k = int(np.argmin(np.abs(th - (closed + 8))))
    m = float(ind["rho"][k] * ind["V"][k]) if "rho" in ind else float(ind["p"][k] * ind["V"][k] / (float(fluid.R(ind["burned"][k], 0.05)) * ind["T"][k]))
    y1 = float(ind["burned"][k])
    y2 = c["fuel"] / m if direct else float(ind["fuel"][k]) if "fuel" in ind else c["fuel"] / m
    out |= {"mass": m, "residual": y1, "fuel_share": y2}
    if y2 < 1e-5 or not (c["ca50"] < 900):
        out["note"] = "This cylinder did not fire."
        return out
    step = th[1] - th[0]
    b = burn_analysis(th, ind["p"], ind["V"], m, y1, y2, G, rpm, c, closed + 8, min(opens - 3, 178.0), direct, c.get("covolume", 0.0))
    b["period"] = c["period"]
    if "fuel" in ind and not direct:  # what the simulation itself burned, for comparison
        g = (th >= b["theta"][0] - 1e-9) & (th <= b["theta"][-1] + 1e-9)
        left = ind["fuel"][g] * ind["rho"][g] * ind["V"][g]
        b["simulated"] = (left[0] - left) / max(b["burnable"], 1e-12)
    out["burn"] = b
    nrev = c["period"] / 360
    fuel = c["fuel"] * fluid.reaction.lhv  # J per cycle
    W = out["imep"]["net"] * c["vdisp"]
    fric = fig["fmep"] * c["vdisp"]
    chem = max(1 - b["burnable"] * min(b["total"], 1.0) / max(b["fuel"], 1e-12), 0.0)
    out["balance"] = {k: float(v) for k, v in {"fuel_power": fuel * rpm / 60 / nrev, "work": (W - fric) / fuel, "friction": fric / fuel, "coolant": c["heat"] / fuel,
                                               "unburned": chem, "exhaust": 1 - W / fuel - c["heat"] / fuel - chem}.items()}
    if gas:
        power = max((W - fric) * rpm / 60 / nrev, 0.0)
        try:
            out["gas"] = exhaust_gas(G, b, m, y1, y2, rpm, c["vc"], power, c.get("covolume", 0.0), direct=direct)
        except (RuntimeError, ValueError, np.linalg.LinAlgError):
            out["gas"] = None
    out["step"] = float(step)
    return out
