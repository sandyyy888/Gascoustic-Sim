"""Sound that does not leave through an opening: the engine block and thin exhaust walls.

Engine block. Gas pressure, knock, valve impacts and piston slap push on the structure, which rings and
radiates. Nobody can compute that from a pipe drawing, so its transfer function is taken from measurements:
the "structure attenuation" of a small petrol engine (Yoon & Yoon 2005), continued below 500 Hz and above
2.5 kHz with the slope of nine diesel blocks. Impacts count like gas forces of the same size. Nothing is
fitted: a two-litre four then makes 76, 90 and 99 dB(A) at 1 m at 1000, 3000 and 6000 rpm, where Lalor,
Grover and Priede (1980) measured 75, 90 and 105. Bearings and gears are missing at high speed. Expect
+/- 5 dB from engine to engine.

Walls. A pipe or muffler shell lets part of the pressure inside through; the loss follows IEC 60534-8-3
(eq. 20a). For thin round sheet metal that formula is on the safe side by 5 to 10 dB below 1 kHz (ASHRAE
2019, table 30), so 6 dB are added there.
"""
from __future__ import annotations

import math

import numpy as np

TAPS = 255
A_REF = math.pi / 4 * 0.086**2  # bore of the engines behind the curve
BLOCK_F = (63, 125, 250, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 5000, 10000, 20000)
BLOCK_DB = (160, 146, 130, 116, 122, 117, 115, 111, 109, 103, 98, 100, 110, 120, 130)  # cylinder level minus level at 1 m


def fir(f, db, rate, taps=TAPS):
    """Linear-phase filter with the gain `db` at the frequencies f (interpolated over log f)."""
    n = 4096
    g = np.fft.rfftfreq(n, 1 / rate)
    amp = 10 ** (np.interp(np.log(np.maximum(g, 1.0)), np.log(f), db) / 20)
    amp[0] = 0.0
    h = np.roll(np.fft.irfft(amp, n), taps // 2)[:taps]
    return h * np.hanning(taps + 2)[1:-1]


def wall_loss(f, diameter, thickness, rho=0.59, c=491.0):
    """Transmission loss of a round steel wall, dB (inside level minus level at the outer wall)."""
    f = np.asarray(f, float)
    fr, ca, t = 5000.0 / (math.pi * diameter), 343.0, thickness
    fo, fg = fr / 4 * c / ca, math.sqrt(3) * ca**2 / (math.pi * t * 5000.0)
    low = f < fo
    gx = np.where(low, (fo / fr) ** (2 / 3) * (f / fo) ** 4, np.where(f < fr, np.sqrt(f / fr), 1.0))
    gy = np.where(low, fo / fg if fo < fg else 1.0, np.where(f < fg, f / fg, 1.0))
    eta = np.sqrt(1 / (100 * f))
    tl = -10 * np.log10(8.25e-7 * (c / (t * f)) ** 2 * gx / ((rho * c + 2 * math.pi * t * f * 8000.0 * eta) / (415 * gy) + 1))
    return tl + np.interp(np.log(f), np.log([1000, 2000]), [6.0, 0.0])


def shell_filter(diameter, thickness, rate, **gas):
    """Pressure inside -> pressure 1 m from the wall."""
    f = np.geomspace(20, rate / 2, 60)
    out = diameter + 2 * thickness
    return fir(f, -(wall_loss(f, diameter, thickness, **gas) + 10 * math.log10((out + 2) / out)), rate)


class Running:
    """A filter that keeps its state between blocks."""

    def __init__(self, h):
        self.h, self.tail = h, np.zeros(len(h) - 1)

    def __call__(self, x):
        y = np.concatenate([self.tail, x])
        self.tail = y[-len(self.tail):]
        return np.convolve(y, self.h, "valid")


class Body:
    """Pressure at 1 m from the engine block, from the forces of Simulation.run (mech)."""

    def __init__(self, rate, amount=1.0):
        self.filter = Running(fir(BLOCK_F, [-v for v in BLOCK_DB], rate))
        self.scale = amount / A_REF
        self.mean = None

    def __call__(self, mech):
        x = self.scale * (mech[0] + mech[1] + mech[2] + mech[3])
        if self.mean is None:
            self.mean = float(x[0])
        return self.filter(x - self.mean) + mech[4]


class Shell:
    """One pipe or muffler body; `probe` is the hidden probe that listens inside."""

    def __init__(self, probe, diameter, thickness, rate, amount=1.0):
        self.probe, self.amount, self.mean = probe, amount, None
        self.filter = Running(shell_filter(diameter, thickness, rate))

    def __call__(self, probes):
        x = probes[self.probe][:, 0]
        if self.mean is None:
            self.mean = float(x[0])
        return self.amount * self.filter(x - self.mean)
