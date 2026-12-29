"""Gas properties and equilibrium against Cantera (skipped when Cantera is not installed)."""
import numpy as np
import pytest

from gascoustic.gas.thermo import WorkingFluid, equilibrium, make_mixture

ct = pytest.importorskip("cantera")


@pytest.fixture(scope="module")
def gri():
    return ct.Solution("gri30.yaml")


@pytest.mark.parametrize("T", [250, 300, 600, 1000, 2000, 2900])
def test_frozen_properties(gri, T):
    X = {"N2": 0.71, "CO2": 0.12, "H2O": 0.14, "O2": 0.02, "CO": 0.01}
    gri.TPX = T, 101325, X
    m = make_mixture(X)
    assert m.R == pytest.approx(ct.gas_constant / gri.mean_molecular_weight, rel=1e-4)
    assert float(m.cp(T)) == pytest.approx(gri.cp_mass, rel=5e-3)
    assert float(m.sound_speed(T)) == pytest.approx(gri.sound_speed, rel=1e-3)
    assert float(m.viscosity(T)) == pytest.approx(gri.viscosity, rel=0.04)


@pytest.mark.parametrize("T,p", [(1800, 1e5), (2400, 1e5), (2800, 6e6), (3200, 3e7)])
def test_equilibrium_composition(gri, T, p):
    atoms = {"C": 1.0, "H": 1.85, "O": 2.925, "N": 11.0}
    names, X = equilibrium(atoms, T, p)
    gri.TPX = T, p, {"CO2": 1.0, "H2O": 0.925, "N2": 5.5}
    gri.equilibrate("TP")
    for s in ("CO2", "H2O", "CO", "O2", "OH", "NO", "H2"):
        assert X[..., names.index(s)] == pytest.approx(gri[s].X[0], rel=0.05, abs=2e-5), s


def test_kernel_table_matches_mixtures():
    f = WorkingFluid.engine("gasoline")
    for T in (300.0, 900.0, 2500.0):
        for y in ((0, 0), (1, 0), (0.3, 0.05)):
            want = sum(w * float(c.e(T)) for w, c in zip((1 - sum(y), *y), f.components))
            assert float(f.e(T, *y)) == pytest.approx(want, rel=1e-12)
    assert np.isfinite(f.table).all()
