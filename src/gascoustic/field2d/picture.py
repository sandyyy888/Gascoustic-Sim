"""Turn fields into images without extra dependencies: colour maps and a small PNG writer."""
import struct
import zlib

import numpy as np


def _ramp(stops, n=256):
    c = np.array([[int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in stops], float)
    x = np.linspace(0, len(stops) - 1, n)
    return np.stack([np.interp(x, np.arange(len(stops)), c[:, k]) for k in range(3)], 1).round().astype(np.uint8)


REST = "#4c5357"
DIVERGING = _ramp(["#d9eafd", "#84b9f3", "#338ced", "#2a5f98", REST, "#8a4441", "#d8494a", "#f59a90", "#ffe3dc"])
HEAT = _ramp([REST, "#7c4a2c", "#c0561d", "#ec7a35", "#ffb27d", "#fff0df"])
STEEL = _ramp([REST, "#6d777c", "#9aa5a9", "#cdd5d7", "#ffffff"])
SPEED = _ramp([REST, "#2f6f66", "#239b85", "#7fd2be", "#e4f8f2"])
VIOLET = _ramp([REST, "#5f5a86", "#8172cf", "#a99bf2", "#dcd6ff"])
WALL_RGB, EDGE_RGB = np.array([36, 40, 43], np.uint8), np.array([163, 173, 176], np.uint8)
MAPS = {"pressure": DIVERGING, "vorticity": DIVERGING, "temperature": HEAT, "dye": VIOLET, "velocity": SPEED, "mach": SPEED, "schlieren": STEEL}


def auto_range(a, diverging, previous=None, view=""):
    """Limits that ignore the most extreme half percent and glide between frames."""
    if view == "dye":
        return 0.0, 1.0
    b = a[np.isfinite(a)]
    if b.size == 0:
        return (-1.0, 1.0)
    if diverging:
        m = max(float(np.quantile(np.abs(b[:: max(1, b.size // 60000)]), 0.995)), 1e-6)
        lo, hi = -m, m
    else:
        s = b[:: max(1, b.size // 60000)]
        lo, hi = float(np.quantile(s, 0.002)), float(np.quantile(s, 0.998))
        hi = max(hi, lo + 1e-6)
    if previous is not None:
        lo, hi = previous[0] + 0.3 * (lo - previous[0]), previous[1] + 0.3 * (hi - previous[1])
    return lo, hi


def to_index(a, lo, hi):
    """uint8 image, row 0 on top; value 255 is reserved for walls."""
    t = np.nan_to_num((a - lo) / (hi - lo), nan=0.0)
    out = np.clip(t * 254, 0, 254).astype(np.uint8)
    out[~np.isfinite(a)] = 255
    return out[::-1]


def to_rgb(idx, view):
    """Colours for an indexed image; walls are dark with a light outline."""
    lut = MAPS[view][np.minimum(np.arange(256) * 255 // 254, 255)].copy()
    lut[255] = WALL_RGB
    out = lut[idx]
    solid = np.pad(idx == 255, 1, constant_values=True)
    inner = solid[:-2, 1:-1] & solid[2:, 1:-1] & solid[1:-1, :-2] & solid[1:-1, 2:]
    out[(idx == 255) & ~inner] = EDGE_RGB
    return out


def write_png(path, rgb):
    h, w, _ = rgb.shape
    raw = np.zeros((h, 1 + 3 * w), np.uint8)
    raw[:, 1:] = rgb.reshape(h, 3 * w)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data))

    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                 + chunk(b"IDAT", zlib.compress(raw.tobytes(), 6)) + chunk(b"IEND", b""))
