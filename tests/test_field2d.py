import numpy as np
import pytest

from gascoustic.config import parse_text, read_text, replace_block
from gascoustic.field2d.sim import FieldSim
from gascoustic.gui.field_live import loop_of
from gascoustic.units import ConfigError

BOX = {"x": [0, 0.06], "y": [0, 0.04], "cell": 1e-3, "borders": {k: "wall" for k in ("left", "right", "bottom", "top")}}


def test_closed_box_with_walls_keeps_mass_and_energy():
    d = {"field": {**BOX, "walls": [{"shape": "circle", "center": [0.03, 0.02], "radius": 0.006}],
                   "initial": [{"x": [0, 0.01], "y": [0, 0.04], "pressure": "5 bar", "temperature": 900}]}}
    s = FieldSim(d, "cpu")

    def content():  # mass and energy: internal energy from the NASA polynomials plus kinetic energy
        rho, u, v, dp, y = s.primitives()
        w = s.cells.vol * (s.mask == 0)
        return (rho * w).sum(), ((s.gas.energy(rho, s.p0 + dp, y) + 0.5 * rho * (u * u + v * v)) * w).sum()

    a = content()
    s.advance(3e-4)
    b = content()
    assert np.hypot(*s.primitives()[1:3]).max() > 1  # something did happen
    assert b[0] == pytest.approx(a[0], rel=1e-6)
    assert b[1] == pytest.approx(a[1], rel=5e-3)  # energy above that of still ambient gas


def test_drawing_spares_probes_and_can_be_undone():
    s = FieldSim({"field": dict(BOX), "probes": [{"at": [0.03, 0.02]}]}, "cpu")
    s.edit_walls([[0.0, 0.02], [0.06, 0.02]], 0.004, True)
    s.strokes.append(([[0.0, 0.02], [0.06, 0.02]], 0.004, True))
    i, j = s.probes[0]["cell"]
    assert s.mask[j, i] == 0 and s.mask[j, i + 3] == 1
    s.advance(steps=20)
    s.set_strokes([])
    assert not s.mask.any()


def test_strokes_in_a_file():
    text, _ = read_text("2d_collector")
    d = parse_text(replace_block(text, "strokes", ["{width: 6 mm, points: [[300 mm, -30 mm], [300 mm, 30 mm]]}", "{width: 6 mm, gas: true, points: [[300 mm, 0 mm]]}"])).raw
    s = FieldSim(d, "cpu")
    i, j = s.cell_of(0.3, 0.0)
    assert s.mask[j, i] == 0 and s.mask[j + 10, i] == 1


@pytest.mark.parametrize("change,word", [({"cell": 1e-6}, "too many"), ({"walls": [{"x": [0, 1], "y": [0, 1]}]}, "inside a wall"), ({"sources": [{"x": [5, 6], "y": [5, 6]}]}, "covers no gas")])
def test_helpful_errors(change, word):
    with pytest.raises(ConfigError, match=word):
        FieldSim({"field": {**BOX, **change}, "probes": [{"at": [0.03, 0.02]}]}, "cpu")


def test_short_recordings_become_listenable():
    t = np.arange(int(0.02 * 48000)) / 48000
    loop, how = loop_of(np.sin(2 * np.pi * 523.25 * t) + 0.3 * np.sin(4 * np.pi * 523.25 * t), 48000)
    y = np.tile(loop, 60)
    f = np.fft.rfftfreq(len(y), 1 / 48000)
    assert f[np.argmax(np.abs(np.fft.rfft(y)))] == pytest.approx(523.25, rel=2e-3) and "steady" in how
    loop, how = loop_of(np.exp(-((t - 0.004) / 0.0003) ** 2), 48000)
    assert len(loop) > 0.8 * 48000 and "once a second" in how


def test_broken_state_is_reported():
    s = FieldSim({"field": dict(BOX)}, "cpu")
    s.advance(steps=5)
    U = np.array(s.backend.download())
    U[3, 20, 30] = np.nan
    s.backend.upload(U)
    with pytest.raises(RuntimeError, match="broke down"):
        s.advance(steps=5)
    with pytest.raises(RuntimeError, match="broke down"):
        s.image()


def noisy(field, **kw):
    s = FieldSim({"field": {**BOX, "viscosity": 0, "no_slip": False, **field}, **kw}, "cpu")
    p = np.random.default_rng(0).normal(size=s.mask.shape) * (s.mask == 0)
    s.backend.upload(np.stack([p / s.c0**2, 0 * p, 0 * p, p, 0 * p]))
    return s


@pytest.mark.parametrize("angle", [7.25, 26, 45, 68, 88.75])  # directions that once were unstable
def test_noise_dies_out_in_slanted_pipes(angle):
    a = np.radians(angle)
    c, s_ = 0.016 * np.cos(a), 0.016 * np.sin(a)
    s = noisy({"walls": [{"x": [-1, 1], "y": [-1, 1]}, {"shape": "line", "points": [[0.03 - c, 0.02 - s_], [0.03 + c, 0.02 + s_]], "thickness": 0.0113, "gas": True}]})
    assert len(s.cells.table) > 20 and s.cells.vol[s.cells.vol > 0].min() < 0.2
    s.advance(steps=800)
    assert np.abs(s.primitives()[3]).max() < 1.0


def test_strong_shock_among_random_walls():
    rng = np.random.default_rng(10)
    walls = [{"shape": "line", "points": (rng.uniform(0, 1, (3, 2)) * [0.06, 0.04]).tolist(), "thickness": float(rng.uniform(0.002, 0.006))} for _ in range(5)]
    s = FieldSim({"field": {**BOX, "cell": 5e-4, "walls": walls, "initial": [{"x": [0, 0.012], "y": [0, 0.04], "pressure": "30 bar", "temperature": 1500}]}}, "cpu")
    mass = lambda: ((s.rho0 + s.backend.download()[0].astype(float)) * s.cells.vol).sum()  # noqa: E731
    m0 = mass()
    s.advance(1e-4)
    assert mass() == pytest.approx(m0, rel=1e-6)


def test_touching_regions_of_gas_are_joined():
    walls = [{"x": [0, 0.06], "y": [0, 0.04]}, {"x": [0.01, 0.03], "y": [0.01, 0.02], "gas": True}, {"x": [0.03, 0.05], "y": [0.01, 0.02], "gas": True}]
    c = FieldSim({"field": {**BOX, "walls": walls}}, "cpu").cells
    assert (c.ax[10:20, 30] == 1).all() and not len(c.table) and c.vol.sum() == 400


def test_second_gas_and_its_density():
    s = FieldSim({"field": {**BOX, "source_gas": "helium", "initial": [{"x": [0, 0.03], "y": [0, 0.04], "dye": 1}]}, "probes": [{"at": [0.01, 0.02], "quantity": "temperature"}]}, "cpu")
    rho, *_ = s.primitives()
    assert rho[20, 5] / rho[20, 50] == pytest.approx(4.0026 / 28.965, rel=1e-3)
    _, o = s.advance(steps=10)
    assert s.probe_series(o, 0, "temperature") == pytest.approx(293.15, abs=0.01)


def test_walls_can_be_stair_steps_and_forces_add_up():
    wall = [{"shape": "circle", "center": [0.03, 0.02], "radius": 0.0083}]
    assert not len(FieldSim({"field": {**BOX, "walls": wall, "smooth_walls": False}}, "cpu").cells.table)
    s = FieldSim({"field": {**BOX, "walls": wall, "initial": [{"x": [-1, 1], "y": [-1, 1], "pressure": "1.2 bar"}]}}, "cpu")
    assert np.abs(s.force((0.015, 0.045), (0.005, 0.035))).max() < 1e-3 * 0.2e5 * 0.0166  # even pressure does not push


def test_options_that_make_no_sense():
    for bad in ({"turbulence": "les", "viscosity": 0}, {"turbulence_constant": 0.1}, {"axisymmetric": True, "force": {"x": [0, 1], "y": [0, 1]}}):
        with pytest.raises(ConfigError):
            FieldSim({"field": {**BOX, **bad}}, "cpu")
