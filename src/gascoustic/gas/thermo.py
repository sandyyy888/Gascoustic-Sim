"""Gas properties from first principles.

* Caloric equation of state: NASA 7-coefficient polynomials, cp(T), exact to 6000 K. The
  polynomials are fits to statistical mechanics (translation, rotation, vibration, electronic
  states), so gamma falls from 1.40 in cold air to about 1.25 in burned gas by itself.
* Viscosity / conductivity: Chapman-Enskog kinetic theory for Lennard-Jones molecules, Wilke's
  mixture rule, Eucken's correction.
* Energies include the enthalpy of formation. Burning is then nothing more than converting
  "fuel + air" mass into "burned" mass at constant energy: the temperature rise falls out.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources

import numpy as np

RU = 8.314462618  # J/mol/K
P_REF = 1.0e5  # NASA standard-state pressure, Pa
T_MID = 1000.0  # switch between the two NASA temperature ranges
T_MIN, T_MAX = 60.0, 6000.0  # polynomials are extended linearly outside this window

with resources.files(__package__).joinpath("species.json").open() as _fh:
    SPECIES = json.load(_fh)


def _species(name: str) -> dict:
    try:
        return SPECIES[name]
    except KeyError:
        raise ValueError(f"unknown species '{name}'. Known: {', '.join(sorted(SPECIES))}") from None


def species_cp_R(name, T):
    """cp/R of one species."""
    s = _species(name)
    T = np.asarray(T, float)

    def poly(a):
        return a[0] + T * (a[1] + T * (a[2] + T * (a[3] + T * a[4])))

    return np.where(T < T_MID, poly(s["lo"]), poly(s["hi"]))


def species_h_RT(name, T):
    """h/(RT) of one species, including the enthalpy of formation."""
    s = _species(name)
    T = np.asarray(T, float)

    def poly(a):
        return a[0] + T * (a[1] / 2 + T * (a[2] / 3 + T * (a[3] / 4 + T * a[4] / 5))) + a[5] / T

    return np.where(T < T_MID, poly(s["lo"]), poly(s["hi"]))


def species_s_R(name, T):
    """Standard-state entropy s0/R of one species."""
    s = _species(name)
    T = np.asarray(T, float)

    def poly(a):
        return a[0] * np.log(T) + T * (a[1] + T * (a[2] / 2 + T * (a[3] / 3 + T * a[4] / 4))) + a[6]

    return np.where(T < T_MID, poly(s["lo"]), poly(s["hi"]))


def _omega22(ts):
    """Neufeld's fit of the reduced viscosity collision integral."""
    return (1.16145 * ts**-0.14874 + 0.52487 * np.exp(-0.77320 * ts)
            + 2.16178 * np.exp(-2.43787 * ts))


def species_viscosity(name, T):
    """Chapman-Enskog dynamic viscosity, Pa s."""
    s = _species(name)
    T = np.asarray(T, float)
    return 2.6693e-6 * np.sqrt(s["M"] * 1e3 * T) / (s["sigma"] ** 2 * _omega22(T / s["eps"]))


@dataclass(frozen=True)
class Mixture:
    """Fixed-composition ideal-gas mixture, defined by mole fractions."""

    name: str
    X: tuple  # ((species, mole fraction), ...)

    @staticmethod
    def of(name: str, moles: dict) -> "Mixture":
        total = float(sum(moles.values()))
        if total <= 0 or any(v < 0 for v in moles.values()):
            raise ValueError(f"mixture '{name}' needs non-negative mole numbers with a positive sum")
        for k in moles:
            _species(k)
        return Mixture(name, tuple((k, v / total) for k, v in moles.items() if v > 0))

    @staticmethod
    def of_mass(name: str, masses: dict) -> "Mixture":
        return Mixture.of(name, {k: v / _species(k)["M"] for k, v in masses.items()})

    @property
    def M(self) -> float:
        return sum(x * SPECIES[k]["M"] for k, x in self.X)

    @property
    def R(self) -> float:
        return RU / self.M

    def cp(self, T):
        return sum(x * species_cp_R(k, T) for k, x in self.X) * self.R

    def cv(self, T):
        return self.cp(T) - self.R

    def gamma(self, T):
        cp = self.cp(T)
        return cp / (cp - self.R)

    def h(self, T):
        """Specific enthalpy including formation, J/kg."""
        T = np.asarray(T, float)
        return sum(x * species_h_RT(k, T) for k, x in self.X) * self.R * T

    def e(self, T):
        return self.h(T) - self.R * np.asarray(T, float)

    def sound_speed(self, T):
        return np.sqrt(self.gamma(T) * self.R * T)

    def viscosity(self, T):
        """Wilke's mixture rule on top of Chapman-Enskog species viscosities."""
        T = np.asarray(T, float)
        mu = [species_viscosity(k, T) for k, _ in self.X]
        M = [SPECIES[k]["M"] for k, _ in self.X]
        out = 0.0
        for i, (_, xi) in enumerate(self.X):
            d = 0.0
            for j, (_, xj) in enumerate(self.X):
                r = (1 + np.sqrt(mu[i] / mu[j]) * (M[j] / M[i]) ** 0.25) ** 2
                d = d + xj * r / np.sqrt(8 * (1 + M[i] / M[j]))
            out = out + xi * mu[i] / d
        return out

    def conductivity(self, T):
        return self.viscosity(T) * (self.cp(T) + 1.25 * self.R)

    def prandtl(self, T):
        return self.viscosity(T) * self.cp(T) / self.conductivity(T)

    def atoms(self) -> dict:
        """Atoms per mole of mixture."""
        out: dict = {}
        for k, x in self.X:
            for el, n in SPECIES[k]["atoms"].items():
                out[el] = out.get(el, 0.0) + n * x
        return out


# --- named gases -------------------------------------------------------------------------------
DRY_AIR = {"N2": 0.78084, "O2": 0.20946, "Ar": 0.00934, "CO2": 0.0004}

GASES = {
    "air": DRY_AIR, "nitrogen": {"N2": 1}, "oxygen": {"O2": 1}, "argon": {"Ar": 1},
    "helium": {"He": 1}, "hydrogen": {"H2": 1}, "co2": {"CO2": 1}, "sf6": {"SF6": 1},
    "xenon": {"Xe": 1}, "krypton": {"Kr": 1}, "neon": {"Ne": 1}, "steam": {"H2O": 1},
    "methane": {"CH4": 1}, "propane": {"C3H8": 1}, "n2o": {"N2O": 1}, "ammonia": {"NH3": 1},
}

# mass fractions; the gasoline surrogate gives H/C = 1.84 and a stoichiometric AFR of 14.6
_GASOLINE = {"iC8H18": 0.60, "toluene": 0.35, "nC7H16": 0.05}
FUELS = {
    # name: (composition by mass, latent heat of vaporisation J/kg)
    "gasoline": (_GASOLINE, 3.5e5),
    "e10": ({**{k: 0.9 * v for k, v in _GASOLINE.items()}, "C2H5OH": 0.10}, 4.0e5),
    "e85": ({**{k: 0.2 * v for k, v in _GASOLINE.items()}, "C2H5OH": 0.80}, 7.5e5),
    "ethanol": ({"C2H5OH": 1}, 8.4e5),
    "methanol": ({"CH3OH": 1}, 1.10e6),
    "methane": ({"CH4": 1}, 0.0),
    "propane": ({"C3H8": 1}, 0.0),
    "hydrogen": ({"H2": 1}, 0.0),
    "ammonia": ({"NH3": 1}, 0.0),
    "diesel": ({"JetA": 1}, 2.7e5),
    "isooctane": ({"iC8H18": 1}, 3.08e5),
}


def saturation_pressure(T):
    """Water vapour saturation pressure, Pa (Magnus form)."""
    tc = T - 273.15
    return 610.94 * np.exp(17.625 * tc / (tc + 243.04))


def humid_air(T=293.15, p=101325.0, rh=0.0) -> Mixture:
    """Air with relative humidity rh (0..1)."""
    if rh <= 0:
        return Mixture.of("air", DRY_AIR)
    x = min(rh * saturation_pressure(T) / p, 0.5)
    return Mixture.of("air", {**{k: v * (1 - x) for k, v in DRY_AIR.items()}, "H2O": x})


def make_mixture(spec, name=None) -> Mixture:
    """Build a mixture from a gas name, a species name or a {species: moles} mapping."""
    if isinstance(spec, Mixture):
        return spec
    if isinstance(spec, str):
        key = spec.strip()
        if key.lower() in GASES:
            return Mixture.of(name or key.lower(), GASES[key.lower()])
        if key in SPECIES:
            return Mixture.of(name or key, {key: 1})
        if key.lower() in FUELS:
            return Mixture.of_mass(name or key.lower(), FUELS[key.lower()][0])
        raise ValueError(f"unknown gas '{spec}'. Named gases: {', '.join(sorted(GASES))}; "
                         f"fuels: {', '.join(sorted(FUELS))}; species: {', '.join(sorted(SPECIES))}")
    if isinstance(spec, dict):
        moles: dict = {}
        for k, v in spec.items():
            for sp, x in make_mixture(k).X:
                moles[sp] = moles.get(sp, 0.0) + x * float(v)
        return Mixture.of(name or "mixture", moles)
    raise ValueError(f"cannot interpret gas specification {spec!r}")


@dataclass(frozen=True)
class Reaction:
    """Complete combustion of a fuel in an oxidiser."""

    fuel: Mixture
    oxidiser: Mixture
    products: Mixture
    afr: float  # stoichiometric oxidiser/fuel mass ratio
    lhv: float  # lower heating value at 298.15 K, J per kg fuel
    h_vap: float


def complete_combustion(fuel: Mixture, oxidiser: Mixture, h_vap=0.0) -> Reaction:
    a = fuel.atoms()
    c, h, o, n = (a.get(k, 0.0) for k in ("C", "H", "O", "N"))
    need = c + h / 4 - o / 2
    x_o2 = dict(oxidiser.X).get("O2", 0.0)
    if x_o2 <= 0:
        raise ValueError("the oxidiser contains no O2")
    n_ox = need / x_o2
    prod = {k: x * n_ox for k, x in oxidiser.X if k != "O2"}
    for sp, m in (("CO2", c), ("H2O", h / 2), ("N2", n / 2)):
        if m > 0:
            prod[sp] = prod.get(sp, 0.0) + m
    products = Mixture.of("burned", prod)
    afr = n_ox * oxidiser.M / fuel.M
    T0 = 298.15
    lhv = float(fuel.h(T0) + afr * oxidiser.h(T0) - (1 + afr) * products.h(T0))
    return Reaction(fuel, oxidiser, products, float(afr), lhv, h_vap)


# --- chemical equilibrium (dissociation at combustion temperatures) ------------------------------
_EQ = ("CO2", "H2O", "CO", "H2", "O2", "OH", "H", "O", "NO", "N", "N2", "Ar")
_EL = ("C", "H", "O", "N", "Ar")


def equilibrium(atoms: dict, T, p, iterations=80):
    """Equilibrium composition by the element-potential method (Gibbs minimisation).

    atoms: moles of each element. T and p broadcast. Returns (species, X) with X[..., k].
    """
    T, p = np.broadcast_arrays(np.asarray(T, float), np.asarray(p, float))
    shape, T, p = T.shape, T.ravel().copy(), p.ravel().copy()
    els = [e for e in _EL if atoms.get(e, 0.0) > 0]
    sp = [s for s in _EQ if all(e in els for e in SPECIES[s]["atoms"])]
    A = np.array([[SPECIES[s]["atoms"].get(e, 0.0) for e in els] for s in sp])  # species x elements
    b = np.array([atoms[e] for e in els])
    b = b / b.sum()
    g = np.stack([species_h_RT(s, T) - species_s_R(s, T) for s in sp], -1)
    lnp = np.log(p / P_REF)[:, None]
    # start from a guess in which the main products dominate
    guess = {"CO2": 0.12, "H2O": 0.12, "O2": 5e-3, "N2": 0.72, "Ar": 0.01, "H2": 1e-3, "CO": 1e-3}
    x0 = np.array([guess.get(s, 1e-6) for s in sp])
    rows = np.sqrt(x0)[:, None]
    rhs = np.log(x0)[None, :] + g + lnp
    pinv = np.linalg.pinv(A * rows)
    lam = np.einsum("ek,nk->ne", pinv, rhs * rows[:, 0])
    ntot = np.full(len(T), 1.0 / (A[:, :].sum(1) @ x0))  # moles per unit total atoms
    ne = len(els)
    X = np.empty((len(T), len(sp)))
    for _ in range(iterations):
        X = np.exp(np.clip(lam @ A.T - g - lnp, -690, 50))
        nk = X * ntot[:, None]
        res = np.empty((len(T), ne + 1))
        res[:, :ne] = nk @ A - b
        res[:, ne] = X.sum(1) - 1
        J = np.empty((len(T), ne + 1, ne + 1))
        J[:, :ne, :ne] = np.einsum("nk,ke,kf->nef", nk, A, A)
        J[:, :ne, ne] = X @ A
        J[:, ne, :ne] = X @ A
        J[:, ne, ne] = 0.0
        step = np.linalg.solve(J, -res[..., None])[..., 0]
        dl = step[:, :ne]
        damp = np.minimum(1.0, 2.0 / np.maximum(np.abs(dl @ A.T).max(1), 1e-300))
        damp = np.minimum(damp, 0.7 * ntot / np.maximum(np.abs(step[:, ne]), 1e-300))
        lam += damp[:, None] * dl
        ntot += damp * step[:, ne]
        if np.abs(res).max() < 1e-12:
            break
    else:
        if np.abs(res).max() > 1e-6:
            raise RuntimeError("chemical equilibrium did not converge")
    return tuple(sp), X.reshape(shape + (len(sp),))


def equilibrium_properties(atoms: dict, T, p):
    """(R, e) of the equilibrium mixture, per kg."""
    names, X = equilibrium(atoms, T, p)
    T = np.asarray(T, float)
    M = X @ np.array([SPECIES[s]["M"] for s in names])
    R = RU / M
    h = sum(X[..., i] * species_h_RT(s, T) for i, s in enumerate(names)) * R * T
    return R, h - R * T


class DissociationTable:
    """Difference between equilibrium and frozen burned gas: extra energy and extra gas constant.

    Tabulated against T and ln p; used only inside cylinders, where gas is hot enough for CO2 and
    H2O to break up. Dissociation is what keeps real flame temperatures ~200 K below the
    complete-combustion value.
    """

    T0, DT, NT = 1200.0, 25.0, 153  # 1200 .. 5000 K
    LP0, DLP, NP = float(np.log(2.0e4)), 0.75, 14  # 0.2 bar .. ~3400 bar

    def __init__(self, products: Mixture):
        T = self.T0 + self.DT * np.arange(self.NT)
        p = np.exp(self.LP0 + self.DLP * np.arange(self.NP))
        TT, PP = np.meshgrid(T, p, indexing="ij")
        R, e = equilibrium_properties(products.atoms(), TT, PP)
        de, dR = e - products.e(TT), R - products.R
        fade = np.clip((TT - 1200.0) / 200.0, 0, 1)  # exactly frozen at and below 1200 K
        self.table = np.stack([de * fade, dR * fade])  # [2, NT, NP]


# --- the three-component working fluid seen by the flow solver ------------------------------------
TH_CV_LO, TH_E_LO, TH_CV_HI, TH_E_HI, TH_R, TH_MU, TH_MUN, TH_PR = 0, 5, 6, 11, 12, 13, 14, 15
TH_N = 16


class WorkingFluid:
    """Three transported components. Engines use (fresh air, burned gas, fuel vapour); any other
    set of up to three gases works too (for example air, helium, SF6)."""

    def __init__(self, components, names=None, reaction: Reaction | None = None):
        comps = [make_mixture(c) for c in components]
        while len(comps) < 3:
            comps.append(comps[0])
        if len(comps) > 3:
            raise ValueError("at most three gas components are supported")
        self.components = comps
        self.names = list(names or [c.name for c in comps])
        self.reaction = reaction
        self.table = self._kernel_table()

    @staticmethod
    def engine(fuel="gasoline", oxidiser: Mixture | None = None) -> "WorkingFluid":
        ox = oxidiser or Mixture.of("air", DRY_AIR)
        if isinstance(fuel, str):
            if fuel.lower() not in FUELS:
                raise ValueError(f"unknown fuel '{fuel}'. Known: {', '.join(sorted(FUELS))}")
            comp, h_vap = FUELS[fuel.lower()]
            fm = Mixture.of_mass(fuel.lower(), comp)
        else:
            fm, h_vap = make_mixture(fuel, "fuel"), 0.0
        r = complete_combustion(fm, ox, h_vap)
        return WorkingFluid([ox, r.products, fm], ["air", "burned", "fuel"], r)

    def _kernel_table(self):
        """Rows: component 0, then (1 - 0), then (2 - 0), so mixing costs two multiply-adds."""
        raw = np.zeros((3, TH_N))
        for i, m in enumerate(self.components):
            for off, key in ((TH_CV_LO, "lo"), (TH_CV_HI, "hi")):
                c = np.zeros(6)
                for sp, x in m.X:
                    c += x * np.array(SPECIES[sp][key][:6])
                c *= m.R
                c[0] -= m.R
                raw[i, off:off + 6] = c

            def e_at(off, T):
                c = raw[i, off:off + 6]
                return T * (c[0] + T * (c[1] / 2 + T * (c[2] / 3 + T * (c[3] / 4 + T * c[4] / 5)))) + c[5]

            # remove the ~1e-6 mismatch between the two NASA ranges so e(T) is exactly continuous
            raw[i, TH_E_HI] += e_at(TH_CV_LO, T_MID) - e_at(TH_CV_HI, T_MID)
            raw[i, TH_R] = m.R
            T = np.geomspace(250, 2500, 24)
            n, lnmu = np.polyfit(np.log(T / 300.0), np.log(m.viscosity(T)), 1)
            raw[i, TH_MU], raw[i, TH_MUN], raw[i, TH_PR] = np.exp(lnmu), n, float(m.prandtl(600.0))
        out = raw.copy()
        out[1] -= raw[0]
        out[2] -= raw[0]
        self.raw = raw
        return out

    # convenience evaluations (NumPy; the solver kernels carry their own compiled versions)
    def _blend(self, fn, Y1, Y2):
        a, b, c = (fn(m) for m in self.components)
        return a * (1 - Y1 - Y2) + b * Y1 + c * Y2

    def R(self, Y1=0.0, Y2=0.0):
        return self._blend(lambda m: m.R, Y1, Y2)

    def cp(self, T, Y1=0.0, Y2=0.0):
        return self._blend(lambda m: m.cp(T), Y1, Y2)

    def h(self, T, Y1=0.0, Y2=0.0):
        return self._blend(lambda m: m.h(T), Y1, Y2)

    def e(self, T, Y1=0.0, Y2=0.0):
        return self._blend(lambda m: m.e(T), Y1, Y2)

    def gamma(self, T, Y1=0.0, Y2=0.0):
        cp = self.cp(T, Y1, Y2)
        return cp / (cp - self.R(Y1, Y2))

    def sound_speed(self, T, Y1=0.0, Y2=0.0):
        return np.sqrt(self.gamma(T, Y1, Y2) * self.R(Y1, Y2) * T)

    def viscosity(self, T, Y1=0.0, Y2=0.0):
        r = self.raw
        return ((r[0, TH_MU] * (1 - Y1 - Y2) + r[1, TH_MU] * Y1 + r[2, TH_MU] * Y2)
                * (np.asarray(T) / 300.0) ** r[0, TH_MUN])
