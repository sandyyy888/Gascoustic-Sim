"""From gas leaving an opening to sound at a microphone.

An opening much smaller than a wavelength is an acoustic monopole: the pressure at distance r is
rho0/(4 pi r) times the rate of change of the volume flow, delayed by r/c. The finite size of the
opening adds directivity: a microphone off the axis hears the near edge before the far edge, which
smooths the signal over the crossing time a sin(theta)/c. Nothing is recorded or convolved with
samples; every sound is computed from the simulated flow.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numba as nb
import numpy as np

from .._jit import FAST

P_REF = 2.0e-5  # 0 dB SPL


@nb.njit(**FAST)
def _jet_noise(u, rho, d, rho0, c0, dt, white, st, out):
    """Flow noise leaving an opening: turbulence generated along the pipe and at its edge (dipole
    type, power ~ U^6) plus free-jet mixing noise (Lighthill, power ~ U^8). Peak at Strouhal 0.2."""
    area = np.pi / 4 * d * d
    lp, lp2, hp = st[0], st[1], st[2]
    for i in range(len(u)):
        v = max(u[i], 0.0)  # only outflow forms a jet
        m = v / c0
        power = 1.0e-4 * (m**3 + m**5) * 0.5 * rho[i] * v**3 * area  # efficiency ~ 1e-4 M^n
        amp = np.sqrt(power * rho0 * c0 / (4 * np.pi))  # rms pressure x distance
        fp = 0.2 * v / d + 1.0
        a = 1.0 - np.exp(-2 * np.pi * 1.6 * fp * dt)
        b = 1.0 - np.exp(-2 * np.pi * 0.5 * fp * dt)
        lp += a * (white[i] - lp)
        hp += b * (lp - hp)
        y = lp - hp
        # variance of the shaped noise for unit white input, so that amp is the true rms level
        g = np.sqrt(a / (2 - a)) * np.sqrt(max(1.0 - b * 1.2, 0.2))
        lp2 = y / max(g, 1e-3)
        out[i] = amp * lp2
    st[0], st[1], st[2] = lp, lp2, hp


@dataclass
class Path:
    """Acoustic path from one source to one microphone."""

    source: int
    r: float
    angle: float  # radians from the opening's axis
    gain: float = 1.0
    solid_angle: float = 4 * math.pi


@dataclass
class Microphone:
    id: str
    paths: list = field(default_factory=list)
    label: str = ""

    def __post_init__(self):
        self.label = self.label or self.id


class Listener:
    """Streams simulation records into calibrated sound pressure (Pa) at every microphone."""

    def __init__(self, sources, mics, rate, flow_noise=1.0, seed=7):
        self.sources, self.mics, self.rate, self.flow_noise = sources, mics, rate, flow_noise
        self.rng = np.random.default_rng(seed)
        self.last_q = None
        self.jet = [np.zeros(3) for _ in sources]
        self.taps, self.delay = [], []
        nmax = 1
        for m in mics:
            for p in m.paths:
                s = sources[p.source]
                a = math.sqrt(s["area"] / math.pi)
                d = p.r / s["c"] * rate
                n0 = int(d)
                f = d - n0
                # aperture smoothing: projection of a disc on the direction of the listener
                half = a * abs(math.sin(p.angle)) / s["c"] * rate
                k = int(math.ceil(half)) + 2
                x = np.arange(-k, k + 2) - f
                edge = np.clip(x[:, None] + np.linspace(-0.5, 0.5, 9)[None], -max(half, 1e-9), max(half, 1e-9)) / max(half, 1e-9)
                if half > 0.5:
                    h = np.sqrt(np.clip(1 - edge**2, 0, 1)) * (np.abs(x[:, None] + np.linspace(-0.5, 0.5, 9)[None]) < half)
                    h = h.sum(1)
                else:  # plain fractional delay
                    h = np.zeros(len(x))
                    h[k], h[k + 1] = 1 - f, f
                h = h / h.sum()
                self.taps.append(h * p.gain * s["rho"] / (p.solid_angle * p.r))
                self.delay.append(max(n0 - k, 0))
                nmax = max(nmax, self.delay[-1] + len(h) + 1)
        self.hist = np.zeros((len(sources), nmax))

    def process(self, src):
        """src: [n_sources, n, 4] from Simulation.run. Returns [n_mics, n] in pascal."""
        n = src.shape[1]
        out = np.zeros((len(self.mics), n))
        if not len(self.sources) or n == 0:
            return out
        q = src[:, :, 0]
        if self.last_q is None:
            self.last_q = q[:, 0].copy()
        dq = np.diff(np.concatenate([self.last_q[:, None], q], 1), axis=1) * self.rate
        self.last_q = q[:, -1].copy()
        if self.flow_noise > 0:
            for i, s in enumerate(self.sources):
                buf = np.empty(n)
                d = 2 * math.sqrt(s["area"] / math.pi)
                _jet_noise(src[i, :, 1], src[i, :, 2], d, s["rho"], s["c"], 1.0 / self.rate,
                           self.rng.standard_normal(n), self.jet[i], buf)
                # expressed as an equivalent volume acceleration so it shares the propagation path
                dq[i] += self.flow_noise * buf * 4 * math.pi / s["rho"]
        x = np.concatenate([self.hist, dq], 1)
        h0 = self.hist.shape[1]
        j = 0
        for k, m in enumerate(self.mics):
            for p in m.paths:
                h, d = self.taps[j], self.delay[j]
                j += 1
                seg = x[p.source, h0 - d - len(h) + 1:h0 - d + n]
                out[k] += np.convolve(seg, h, "valid")
        self.hist = x[:, -h0:]
        return out


def directions(sources_pos, mic_pos, axis):
    v = np.asarray(mic_pos, float) - np.asarray(sources_pos, float)
    r = float(np.linalg.norm(v))
    ax = np.asarray(axis, float)
    return r, math.acos(float(np.clip(v @ ax / (max(r, 1e-9) * np.linalg.norm(ax)), -1, 1)))


def make_microphone(id, position, placements, sources, ground=None, label=""):
    """Microphone at a 3D point hearing every source.

    placements: {source index: (position, outflow axis)}; ground: height of a hard floor (z), or
    None for free field. A hard floor is an image source below ground.
    """
    paths = []
    for i, (pos, axis) in placements.items():
        flanged = sources[i]["kind"] == "flanged"
        omega = 2 * math.pi if flanged else 4 * math.pi
        r, th = directions(pos, position, axis)
        paths.append(Path(i, max(r, 0.02), th, 1.0, omega))
        if ground is not None:
            img = [pos[0], pos[1], 2 * ground - pos[2]]
            ax = [axis[0], axis[1], -axis[2]]
            r, th = directions(img, position, ax)
            paths.append(Path(i, max(r, 0.02), th, 0.9, omega))
    return Microphone(id, paths, label)
