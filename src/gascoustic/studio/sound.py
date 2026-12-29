"""Sound measures people use to judge a noise: third octaves, loudness, sharpness, engine orders."""
from __future__ import annotations

import math

import numpy as np

from ..audio.signal import P_REF, a_weight

CENTRES = np.array([25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150,
                    4000, 5000, 6300, 8000, 10000, 12500.0])
_EXACT = 1000.0 * 10 ** (np.arange(-16, 12) / 10.0)  # IEC 61260 base-ten mid-band frequencies


def third_octaves(x, rate, weighted=False):
    """Levels of the 28 third-octave bands from 25 Hz to 12.5 kHz, dB re 20 uPa.

    The bands have the skirts of the usual sixth-order filters (IEC 61260), applied to the spectrum
    of the whole recording, so a pure tone also shows up faintly next door."""
    x = np.asarray(x, float) - np.mean(x)
    n = len(x)
    w = np.hanning(n)
    X = np.abs(np.fft.rfft(x * w)) ** 2 * 2 / (n * np.sum(w**2))
    f = np.fft.rfftfreq(n, 1 / rate)
    if weighted:
        X = X * a_weight(f) ** 2
    q = 1 / (10**0.05 - 10**-0.05) * (math.pi / 6 / math.sin(math.pi / 6))  # effective bandwidth equals the nominal one
    r = f[1:] / _EXACT[:, None]
    e = (X[1:] / (1 + ((r - 1 / r) * q) ** 6)).sum(1)
    return 10 * np.log10(np.maximum(e, 1e-30) / P_REF**2)


# --- loudness of steady sounds: ISO 532-1 (Zwicker), the procedure of DIN 45631 -------------------------------
_RAP = (45, 55, 65, 71, 80, 90, 100, 120)
_DLL = np.array([(-32, -24, -16, -10, -5, 0, -7, -3, 0, -2, 0), (-29, -22, -15, -10, -4, 0, -7, -2, 0, -2, 0), (-27, -19, -14, -9, -4, 0, -6, -2, 0, -2, 0),
                 (-25, -17, -12, -9, -3, 0, -5, -2, 0, -2, 0), (-23, -16, -11, -7, -3, 0, -4, -1, 0, -1, 0), (-20, -14, -10, -6, -3, 0, -4, -1, 0, -1, 0),
                 (-18, -12, -9, -6, -2, 0, -3, -1, 0, -1, 0), (-15, -10, -8, -4, -2, 0, -3, -1, 0, -1, 0)], float)
_LTQ = np.array([30, 18, 12, 8, 7, 6, 5, 4] + [3] * 12, float)
_A0 = np.array([0] * 10 + [-0.5, -1.6, -3.2, -5.4, -5.6, -4, -1.5, 2, 5, 12], float)
_DDF = np.array([0, 0, 0.5, 0.9, 1.2, 1.6, 2.3, 2.8, 3, 2, 0, -1.4, -2, -1.9, -1, 0.5, 3, 4, 4.3, 4], float)
_DCB = np.array([-0.25, -0.6, -0.8, -0.8, -0.5, 0, 0.5, 1.1, 1.5, 1.7, 1.8, 1.8, 1.7, 1.6, 1.4, 1.2, 0.8, 0.5, 0, -0.5])
_ZUP = (0.9, 1.8, 2.8, 3.5, 4.4, 5.4, 6.6, 7.9, 9.2, 10.6, 12.3, 13.8, 15.2, 16.7, 18.1, 19.3, 20.6, 21.8, 22.7, 23.6, 24.0)
_RNS = (21.5, 18.0, 15.1, 11.5, 9.0, 6.1, 4.4, 3.1, 2.13, 1.36, 0.82, 0.42, 0.30, 0.22, 0.15, 0.10, 0.035, 0.0)
_USL = ((13, 8.2, 6.3, 5.5, 5.5, 5.5, 5.5, 5.5), (9, 7.5, 6, 5.1, 4.5, 4.5, 4.5, 4.5), (7.8, 6.7, 5.6, 4.9, 4.4, 3.9, 3.9, 3.9),
        (6.2, 5.4, 4.6, 4.0, 3.5, 3.2, 3.2, 3.2), (4.5, 3.8, 3.6, 3.2, 2.9, 2.7, 2.7, 2.7), (3.7, 3.0, 2.8, 2.35, 2.2, 2.2, 2.2, 2.2),
        (2.9, 2.3, 2.1, 1.9, 1.8, 1.7, 1.7, 1.7), (2.4, 1.7, 1.5, 1.35, 1.3, 1.3, 1.3, 1.3), (1.95, 1.45, 1.3, 1.15, 1.1, 1.1, 1.1, 1.1),
        (1.5, 1.2, 0.94, 0.86, 0.82, 0.82, 0.82, 0.82), (0.72, 0.67, 0.64, 0.63, 0.62, 0.62, 0.62, 0.62), (0.59, 0.53, 0.51, 0.50, 0.42, 0.42, 0.42, 0.42),
        (0.40, 0.33, 0.26, 0.24, 0.24, 0.22, 0.22, 0.22), (0.27, 0.21, 0.20, 0.18, 0.17, 0.17, 0.17, 0.17), (0.16, 0.15, 0.14, 0.12, 0.11, 0.11, 0.11, 0.11),
        (0.12, 0.11, 0.10, 0.08, 0.08, 0.08, 0.08, 0.08), (0.09, 0.08, 0.07, 0.06, 0.06, 0.06, 0.06, 0.05), (0.06, 0.05, 0.03, 0.02, 0.02, 0.02, 0.02, 0.02))


def loudness_from_bands(levels, field="free"):
    """(loudness in sone, specific loudness in sone per Bark at 0.1 .. 24.0 Bark) from the 28
    third-octave levels. The tables end at 120 dB; louder low bands are treated like 120 dB ones."""
    L = np.asarray(levels, float)
    x = L[:11].copy()
    for i in range(11):
        j = next((k for k in range(8) if x[i] <= _RAP[k] - _DLL[k, i]), 7)
        x[i] += _DLL[j, i]
    e = 10 ** (x / 10)
    le = L[8:].copy()
    le[:3] = 10 * np.log10(np.maximum([e[:6].sum(), e[6:9].sum(), e[9:11].sum()], 1e-30))
    le -= _A0
    if field == "diffuse":
        le += _DDF
    heard = le > _LTQ
    le = le - _DCB
    nm = np.where(heard, 0.0635 * 10 ** (0.025 * _LTQ) * ((0.75 + 0.25 * 10 ** (0.1 * (le - _LTQ))) ** 0.25 - 1), 0.0)
    nm = np.append(np.maximum(nm, 0.0), 0.0)
    nm[0] *= min(0.4 + 0.32 * nm[0] ** 0.2, 1.0)  # the lowest band is narrower than a critical band

    total, z1, n1, j = 0.0, 0.0, 0.0, 17
    spec, iz, z = np.zeros(240), 0, 0.1
    for i, top in enumerate(_ZUP):
        top += 1e-4
        col = min(max(i - 1, 0), 7)
        while z1 < top:
            if n1 <= nm[i]:
                if n1 < nm[i]:
                    j = next((k for k in range(18) if _RNS[k] < nm[i]), 17)
                z2, n2, slope = top, nm[i], 0.0
                total += n2 * (z2 - z1)
                n1 = n2
            else:  # above a loud band the ear hears a slope that falls off gradually
                slope = _USL[j][col]
                n2 = max(_RNS[j], nm[i])
                dz = (n1 - n2) / slope
                z2 = z1 + dz
                if z2 > top:
                    z2 = top
                    dz = z2 - z1
                    n2 = n1 - dz * slope
                total += dz * (n1 + n2) / 2
            while z <= z2 and iz < 240:
                spec[iz] = n1 - (z - z1) * slope
                iz += 1
                z = 0.1 * (iz + 1)
            while j < 17 and n2 <= _RNS[j]:
                j += 1
            z1, n1 = z2, n2
    return max(total, 0.0), spec


def loudness(x, rate, field="free"):
    """(sone, specific loudness) of a steady sound given in pascal."""
    return loudness_from_bands(third_octaves(x, rate), field)


def phon(sone):
    """Loudness level: every doubling of the loudness adds 10 phon."""
    return 40 + 10 * math.log2(sone) if sone >= 1 else 40 * max(sone + 0.0005, 0.0) ** 0.35


def sharpness(sone, specific):
    """Sharpness in acum, DIN 45692: how much of the loudness sits in the treble."""
    if sone < 1e-3:
        return 0.0
    z = 0.1 * np.arange(1, 241)
    g = np.where(z > 15.8, 0.15 * np.exp(0.42 * (z - 15.8)) + 0.85, 1.0)
    return float(0.11 * np.sum(specific * g * z) * 0.1 / sone)


# --- engine orders ---------------------------------------------------------------------------------------------
def orders(x, rate, rpm, top=None, step=0.5):
    """Levels of the engine orders (multiples of the shaft speed): (orders, dB re 20 uPa).

    The recording should last a whole number of cycles; half orders are resolved from two
    revolutions on."""
    x = np.asarray(x, float) - np.mean(x)
    f0 = rpm / 60
    top = top or 0.45 * rate / f0
    o = np.arange(step, top + 1e-9, step)
    n = len(x)
    w = np.hanning(n)
    size = max(1 << 16, 4 * n)
    X = np.abs(np.fft.rfft(x * w, size)) * 2 / w.sum() / math.sqrt(2)
    k = o * f0 * size / rate
    i = np.minimum(k.astype(int), len(X) - 2)
    return o, 20 * np.log10(np.maximum(X[i] + (k - i) * (X[i + 1] - X[i]), 1e-9) / P_REF)


def spectrum_db(x, rate, bins=None):
    """Level spectrum on a logarithmic frequency grid: (frequencies, dB)."""
    x = np.asarray(x, float) - np.mean(x)
    n = max(len(x), 1 << 14)
    w = np.hanning(len(x))
    X = np.abs(np.fft.rfft(x * w, n)) * 2 / w.sum() / math.sqrt(2)
    f = np.fft.rfftfreq(n, 1 / rate)
    e = np.geomspace(20, min(16000, 0.5 * rate), 241) if bins is None else bins
    i = np.clip(np.searchsorted(f, e), 0, len(X) - 1)
    out = np.array([X[a:max(b, a + 1)].max() for a, b in zip(i[:-1], i[1:])])
    return np.sqrt(e[1:] * e[:-1]), 20 * np.log10(np.maximum(out, 1e-9) / P_REF)
