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


# Jet noise after the ANOPP single-stream method (Zorumski 1982; SAE ARP876): hot jets are louder than cold
# ones of the same speed below Mach 0.7, quieter above.
_LGU = np.array([-0.45, -0.40, -0.35, -0.30, -0.25, -0.20, -0.15, -0.10, -0.05, 0.0, 0.05, 0.10, 0.15, 0.20, 0.25])
_OMEGA = np.array([-1.0, -0.9, -0.76, -0.58, -0.41, -0.22, 0.0, 0.22, 0.5, 0.77, 1.07, 1.39, 1.74, 1.95, 2.0])
_LGP = np.array([-0.13, -0.13, -0.13, -0.13, -0.13, -0.13, -0.12, -0.10, -0.05, 0.0, 0.10, 0.21, 0.32, 0.41, 0.43])
# level against the angle from the direction of the jet, dB re the same power sent out evenly (U/c = 0.4)
_AROUND = ([0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 120, 140, 160, 180], [4.5, 4.5, 4.0, 3.7, 3.1, 2.3, 1.4, 0.3, -0.7, -1.4, -2.1, -2.9, -3.7, -4.3, -4.8])


def jet_power(u, rho, area, rho0, c0):
    """Sound power (W) of a free jet of speed u and density rho."""
    m = np.maximum(u / c0, 1e-3)
    x = np.log10(m)
    return 6.67e-5 * rho0 * c0**3 * area * (rho / rho0) ** np.interp(x, _LGU, _OMEGA) * m**8 * 10 ** np.interp(x, _LGU, _LGP)


@nb.njit(**FAST)
def _jet_noise(u, rho, d, rho0, c0, dt, white, st, out):
    """Random pressure times distance (Pa m) with the power of the jet and its broad hump at Strouhal 0.25."""
    area = np.pi / 4 * d * d
    lp, hp = st[0], st[1]
    for i in range(len(u)):
        v = max(u[i], 0.0)  # only outflow forms a jet
        amp = 0.0
        if v > 1.0:
            x = np.log10(v / c0)
            q = min(max((x + 0.45) / 0.05, 0.0), 13.999)
            j = int(q)
            w = _OMEGA[j] + (q - j) * (_OMEGA[j + 1] - _OMEGA[j])
            loud = _LGP[j] + (q - j) * (_LGP[j + 1] - _LGP[j])
            power = 6.67e-5 * rho0 * c0**3 * area * (rho[i] / rho0) ** w * (v / c0) ** 8 * 10.0**loud
            amp = np.sqrt(power * rho0 * c0 / (4 * np.pi))
        fp = 0.25 * v / d + 1.0
        a = 1.0 - np.exp(-2 * np.pi * min(2.0 * fp * dt, 1.0))
        b = 1.0 - np.exp(-2 * np.pi * min(0.5 * fp * dt, 0.5))
        lp += a * (white[i] - lp)
        hp += b * (lp - hp)
        # exact variance of lp - hp for white noise of variance one
        q, r = 1.0 - a, 1.0 - b
        var = 2.0 * (a * r) ** 2 / ((1.0 - q * r) * (1.0 + q) * (1.0 + r))
        out[i] = amp * (lp - hp) / np.sqrt(max(var, 1e-9))
    st[0], st[1] = lp, hp


@nb.njit(**FAST)
def _moving(x, h0, start, n, rate, speed, side, ahead, run, c, out):
    """Sound of a source that passes at `speed`: every sample arrives with the delay and distance of the
    moment it was sent, which is the Doppler effect. The pass repeats every 2 `run` metres."""
    for i in range(n):
        t = (start + i) / rate
        s = (t * speed) % (2.0 * run) - run + ahead
        # the source was elsewhere when it sent what arrives now
        m = speed / c
        w = 1.0 - m * m
        r = (-m * s + np.sqrt(m * m * s * s + w * (s * s + side * side))) / w
        k = h0 + i - r / c * rate
        j = int(np.floor(k))
        if 0 <= j < len(x) - 1:
            f = k - j
            out[i] += ((1.0 - f) * x[j] + f * x[j + 1]) / max(r, 0.05)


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
    speed: float = 0.0  # m/s; not 0: the machine drives past
    distance: float = 1.0
    others: dict = field(default_factory=dict)  # "body" or a shell -> distances (with the reflection on the ground)

    def __post_init__(self):
        self.label = self.label or self.id


class Listener:
    """Streams simulation records into calibrated sound pressure (Pa) at every microphone."""

    def __init__(self, sources, mics, rate, flow_noise=1.0, seed=7, body=None, shells=None):
        self.sources, self.mics, self.rate, self.flow_noise = sources, mics, rate, flow_noise
        self.body, self.shells = body, shells or {}
        self.rng = np.random.default_rng(seed)
        self.last_q = None
        self.jet = [np.zeros(2) for _ in sources]
        self.count = 0
        self.taps, self.delay, self.jet_gain = [], [], []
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
                self.jet_gain.append((n0, p.gain / p.r * 10 ** (np.interp(math.degrees(p.angle), *_AROUND) / 20)))
                self.delay.append(max(n0 - k, 0))
                nmax = max(nmax, self.delay[-1] + len(h) + 1)
        self.c = sources[0]["c"] if sources else 343.0
        for m in mics:
            nmax = max([nmax, *(int(r / self.c * rate) + 2 for q in m.others.values() for r in q)])
            if m.speed:
                nmax = max(nmax, int(3.0 * (self._run(m) + m.distance) / self.c * rate))
        self.only = None  # index of the only microphone to work out, None: all
        self.hist = np.zeros((len(sources), nmax))
        self.jets = np.zeros((len(sources), nmax))
        self.other = {k: np.zeros(nmax) for k in (["body"] if body else []) + list(self.shells)}

    @staticmethod
    def _run(m):
        return max(8.0 * m.distance, 1.5 * abs(m.speed), 20.0)

    def process(self, src, mech=None, probes=None):
        """src: [n_sources, n, 4] from Simulation.run. Returns [n_mics, n] in pascal."""
        n = src.shape[1]
        out = np.zeros((len(self.mics), n))
        if n == 0 or not (len(self.sources) or self.other):
            return out
        q = src[:, :, 0]
        if self.last_q is None:
            self.last_q = q[:, 0].copy()
        dq = np.diff(np.concatenate([self.last_q[:, None], q], 1), axis=1) * self.rate
        self.last_q = q[:, -1].copy()
        noise = np.zeros((len(self.sources), n))
        if self.flow_noise > 0:
            for i, s in enumerate(self.sources):
                d = 2 * math.sqrt(s["area"] / math.pi)
                _jet_noise(src[i, :, 1], src[i, :, 2], d, s["rho"], s["c"], 1.0 / self.rate, self.rng.standard_normal(n), self.jet[i], noise[i])
            noise *= self.flow_noise
        x, y = np.concatenate([self.hist, dq], 1), np.concatenate([self.jets, noise], 1)
        extra = {}
        if self.body is not None and mech is not None:
            extra["body"] = self.body(mech)
        if probes is not None:
            for k, f in self.shells.items():
                extra[k] = f(probes)
        z = {k: np.concatenate([self.other[k], v]) for k, v in extra.items()}
        h0 = self.hist.shape[1]
        j = 0
        for k, m in enumerate(self.mics):
            if self.only is not None and k != self.only:  # nobody listens there
                j += len(m.paths)
                continue
            if m.speed:
                self._pass(m, x, y, z, h0, n, out[k])
                j += len(m.paths)
                continue
            for p in m.paths:
                h, d, (nj, gj) = self.taps[j], self.delay[j], self.jet_gain[j]
                j += 1
                out[k] += np.convolve(x[p.source, h0 - d - len(h) + 1:h0 - d + n], h, "valid")
                if self.flow_noise > 0:
                    out[k] += gj * y[p.source, h0 - nj:h0 - nj + n]
            for name, rs in m.others.items():
                if name in z:
                    for r in rs:
                        d = int(r / self.c * self.rate)
                        out[k] += z[name][h0 - d:h0 - d + n] / r
        self.hist, self.jets = x[:, -h0:], y[:, -h0:]
        for k, v in z.items():
            self.other[k] = v[-h0:]
        self.count += n
        return out

    def _pass(self, m, x, y, z, h0, n, out):
        run = self._run(m)
        v = abs(m.speed)
        for i, s in enumerate(self.sources):
            omega = 2 * math.pi if s["kind"] == "flanged" else 4 * math.pi
            _moving(x[i] * s["rho"] / omega + y[i], h0, self.count, n, self.rate, v, m.distance, -2.5 if s.get("front") else 0.0, run, self.c, out)
        for k, w in z.items():
            _moving(w, h0, self.count, n, self.rate, v, m.distance, -2.0 if k == "body" else -0.5, run, self.c, out)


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
