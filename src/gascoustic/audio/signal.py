"""Signal helpers: levels, weighting, resampling, spectra, WAV files."""
from __future__ import annotations

import struct

import numpy as np

P_REF = 2.0e-5


def spl(p):
    """Overall sound pressure level, dB re 20 uPa."""
    p = np.asarray(p, float)
    return 20 * np.log10(max(np.sqrt(np.mean((p - p.mean()) ** 2)), 1e-12) / P_REF)


def a_weight(f):
    """IEC 61672 A-weighting (linear gain)."""
    f2 = np.asarray(f, float) ** 2
    r = 12194.0**2 * f2**2 / ((f2 + 20.6**2) * np.sqrt((f2 + 107.7**2) * (f2 + 737.9**2)) * (f2 + 12194.0**2))
    return r * 10 ** (2.0 / 20)


def spl_a(p, rate):
    """A-weighted level, dB(A)."""
    p = np.asarray(p, float)
    p = p - p.mean()
    P = np.fft.rfft(p) * a_weight(np.fft.rfftfreq(len(p), 1 / rate))
    e = 2 * np.sum(np.abs(P[1:]) ** 2) / len(p) ** 2
    return 10 * np.log10(max(e, 1e-24) / P_REF**2)


def spectrum(x, rate, n=8192):
    """Averaged amplitude spectrum (Hann, 50 % overlap): frequencies and rms amplitude per line."""
    x = np.asarray(x, float)
    n = min(n, len(x) // 2 * 2)
    if n < 16:
        return np.zeros(1), np.zeros(1)
    w = np.hanning(n)
    hop = n // 2
    acc = np.zeros(n // 2 + 1)
    k = 0
    for i in range(0, len(x) - n + 1, hop):
        s = x[i:i + n]
        acc += np.abs(np.fft.rfft((s - s.mean()) * w)) ** 2
        k += 1
    return np.fft.rfftfreq(n, 1 / rate), np.sqrt(2 * acc / k) / w.sum()


class Resampler:
    """Streaming band-limited resampler for any ratio (Kaiser-windowed sinc)."""

    def __init__(self, src, dst, taps=32, phases=256):
        self.ratio, self.taps, self.phases = src / dst, taps, phases
        cut = min(1.0, dst / src) * 0.94
        t = np.arange(taps) - taps / 2 + 1
        fr = np.arange(phases + 1) / phases
        x = t[None, :] - fr[:, None]
        win = np.i0(8.0 * np.sqrt(np.clip(1 - (x / (taps / 2)) ** 2, 0, 1))) / np.i0(8.0)
        h = cut * np.sinc(cut * x) * win
        self.h = h / h.sum(1, keepdims=True)
        self.pos = 0.0
        self.buf = None

    def __call__(self, x):
        x = np.atleast_2d(np.asarray(x, float))
        if self.ratio == 1.0:
            return x
        if self.buf is None:
            self.buf = np.zeros((x.shape[0], self.taps))
        z = np.concatenate([self.buf, x], 1)
        n = int(np.floor((z.shape[1] - self.taps - self.pos) / self.ratio)) + 1
        if n <= 0:
            self.buf = z
            return np.zeros((x.shape[0], 0))
        t = self.pos + self.ratio * np.arange(n)
        i = t.astype(int)
        f = (t - i) * self.phases
        k = f.astype(int)
        w = (f - k)[:, None]
        h = self.h[k] * (1 - w) + self.h[np.minimum(k + 1, self.phases)] * w
        idx = i[:, None] + np.arange(self.taps)[None, :]
        out = np.einsum("cnt,nt->cn", z[:, idx], h)
        end = self.pos + self.ratio * n
        drop = int(end)
        self.pos = end - drop
        self.buf = z[:, drop:]
        return out


def write_wav(path, data, rate, full_scale=None, bits=16):
    """Write [channels, n] samples. full_scale: pascal value that maps to digital full scale
    (default: normalise to -1 dBFS). bits=32 writes unscaled float pascals. Returns the scale."""
    x = np.atleast_2d(np.asarray(data, float))
    peak = float(np.abs(x).max()) or 1.0
    scale = 1.0 if bits == 32 else (full_scale or peak / 0.891)
    y = (x / scale).T
    if bits == 32:
        raw, fmt = y.astype("<f4").tobytes(), 3
    elif bits == 16:
        d = (np.random.default_rng(0).random(y.shape) - 0.5) / 32768  # dither
        raw, fmt = (np.clip(y + d, -1, 1) * 32767).astype("<i2").tobytes(), 1
    else:
        raise ValueError("bits must be 16 or 32")
    ch, by = x.shape[0], bits // 8
    head = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(raw), b"WAVE", b"fmt ", 16, fmt, ch, int(rate),
                       int(rate) * ch * by, ch * by, bits, b"data", len(raw))
    with open(path, "wb") as fh:
        fh.write(head + raw)
    return scale
