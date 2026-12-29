"""Charts as SVG text, in the look of the window: for reports, without any plotting library."""
from __future__ import annotations

import base64
import html
import math
import struct
import zlib

import numpy as np

INK, INK2, GRID, PAPER, GREY = "#16191a", "#545c5e", "#dfe3e2", "#f8f9f8", "#aeb6b6"
SERIES = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")  # the probe colours, in their fixed order


def nice(lo, hi, n=5) -> list[float]:
    span = hi - lo or 1.0
    p = 10 ** math.floor(math.log10(span / n))
    q = span / n / p
    st = (10 if q > 5 else 5 if q > 2 else 2 if q > 1 else 1) * p
    return [round(k * st, 12) for k in range(math.ceil(lo / st - 1e-9), math.floor(hi / st + 1e-9) + 1)]


def decades(lo, hi) -> list[float]:
    out = [m * 10.0**e for e in range(math.floor(math.log10(lo)), math.ceil(math.log10(hi)) + 1) for m in (1, 2, 5)]
    out = [v for v in out if lo * 0.999 <= v <= hi * 1.001]
    return out if len(out) <= 8 else [v for v in out if abs(math.log10(v) - round(math.log10(v))) < 1e-9]


def label(v, step=None) -> str:
    if v == 0:
        return "0"
    a = abs(v)
    if step:
        d = max(0, -math.floor(math.log10(abs(step)) + 1e-9))
        t = f"{v:,.{d}f}"
    else:
        t = f"{v:,.0f}" if a >= 100 else f"{v:.3g}"
    return t.replace("-", "\u2212")


def _text(x, y, t, anchor="start", size=12.5, colour=INK2, weight=400, extra=""):
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-size="{size}" fill="{colour}" font-weight="{weight}"{extra}>{html.escape(str(t))}</text>'


def line_chart(series, x="", y="", title="", w=520, h=250, xlog=False, ylog=False, marks=False, xticks=None, yrange=None, xrange=None, zero=False, notes=()) -> str:
    """series: [{"x": ..., "y": ..., "name": "", "colour": "", "width": 2, "dash": ""}, ...]."""
    S = [{**s, "x": np.asarray(s["x"], float), "y": np.asarray(s["y"], float)} for s in series]
    ok = [np.isfinite(s["x"]) & np.isfinite(s["y"]) & ((s["x"] > 0) | (not xlog)) & ((s["y"] > 0) | (not ylog)) for s in S]
    if not any(g.any() for g in ok):
        return f'<svg viewBox="0 0 {w} {h}" role="img"><text x="20" y="40" fill="{INK2}">no data</text></svg>'
    X, Y = np.concatenate([s["x"][g] for s, g in zip(S, ok)]), np.concatenate([s["y"][g] for s, g in zip(S, ok)])
    x0, x1 = xrange or (float(X.min()), float(X.max()))
    y0, y1 = yrange or (float(Y.min()), float(Y.max()))
    if zero:
        y0, y1 = min(y0, 0.0), max(y1, 0.0)
    if x1 <= x0:
        x0, x1 = x0 - 0.5, x1 + 0.5
    if yrange is None:
        if ylog:
            y0, y1 = y0 / 1.15, y1 * 1.15
        else:
            r = (y1 - y0) or abs(y1) or 1.0
            y0, y1 = (y0 if zero and y0 == 0 else y0 - 0.06 * r), y1 + 0.08 * r
    fx, fy = (math.log10 if xlog else float), (math.log10 if ylog else float)
    ty = decades(y0, y1) if ylog else nice(y0, y1, max(int(h / 55), 2))
    many = [s for s in S if s.get("name")]
    top, bottom, right = 12 + (22 if title else 0) + (20 if len(many) > 1 else 0), 38 if x else 24, 14
    step = ty[1] - ty[0] if len(ty) > 1 and not ylog else None
    left = 14 + max((len(label(v, step)) for v in ty), default=3) * 6.6
    px = lambda v: left + (fx(v) - fx(x0)) / (fx(x1) - fx(x0)) * (w - left - right)  # noqa: E731
    py = lambda v: h - bottom - (fy(v) - fy(y0)) / (fy(y1) - fy(y0)) * (h - top - bottom)  # noqa: E731
    o = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(title or y or "chart")}">', f'<rect width="{w}" height="{h}" fill="{PAPER}"/>']
    if title:
        o.append(_text(left, 17, title, size=14, colour=INK, weight=600))
    if y:
        o.append(_text(w - right, 17, y, "end"))
    for v in ty:
        o.append(f'<path d="M{left:.1f} {py(v):.1f}H{w - right}" stroke="{GRID}"/>' + _text(left - 6, py(v) + 4, label(v, step), "end"))
    tx = xticks if xticks is not None else decades(x0, x1) if xlog else nice(x0, x1, max(int((w - left) / 75), 2))
    sx = tx[1] - tx[0] if len(tx) > 1 and not xlog else None
    for v in tx:
        if x0 <= v <= x1:
            o.append(_text(px(v), h - bottom + 16, f"{label(v / 1000)}k" if xlog and v >= 1000 else label(v, sx), "middle"))
    if x:
        o.append(_text((left + w - right) / 2, h - 6, x, "middle"))
    at = left
    for i, (s, g) in enumerate(zip(S, ok)):
        c = s.get("colour") or (INK if len(S) == 1 else SERIES[i % 8])
        xs, ys = s["x"], np.clip(s["y"], *(sorted((y0, y1))))
        d, pen = [], False
        k = max(1, len(xs) // 1500)
        for a, b, fine in zip(xs[::k], ys[::k], g[::k]):
            d.append(f"{'L' if pen else 'M'}{px(a):.1f} {py(b):.1f}" if fine else "")
            pen = bool(fine)
        o.append(f'<path d="{"".join(d)}" fill="none" stroke="{c}" stroke-width="{s.get("width", 2)}" stroke-linejoin="round"' + (f' stroke-dasharray="{s["dash"]}"' if s.get("dash") else "") + "/>")
        if marks or s.get("marks"):
            o += [f'<circle cx="{px(a):.1f}" cy="{py(b):.1f}" r="3.4" fill="{c}" stroke="{PAPER}" stroke-width="1.6"/>' for a, b, fine in zip(xs, ys, g) if fine]
        if s.get("name") and len(many) > 1:
            yy = 12 + (22 if title else 0) + 5
            o.append(f'<path d="M{at:.1f} {yy}h16" stroke="{c}" stroke-width="3"' + (f' stroke-dasharray="{s["dash"]}"' if s.get("dash") else "") + "/>" + _text(at + 21, yy + 4, s["name"], colour=INK))
            at += 36 + 6.7 * len(s["name"])
    for v, t in notes:  # vertical markers with a word
        if x0 <= v <= x1:
            o.append(f'<path d="M{px(v):.1f} {top}V{h - bottom}" stroke="{INK2}" stroke-dasharray="4 3"/>' + _text(px(v) + 4, top + 11, t))
    return "".join(o) + "</svg>"


def bar_chart(items, unit="", title="", w=520, zero_mark="") -> str:
    """Horizontal bars around zero: items = [(name, value), ...]; for sensitivities and energy shares."""
    n, lab = len(items), 15 + 6.4 * max((len(str(a)) for a, _ in items), default=5)
    top, row = 12 + (22 if title else 0), 24
    h = top + row * n + 10
    v = [0.0 if b != b else b for _, b in items]
    lo, hi = min(0.0, *v), max(0.0, *v)
    room = w - lab - 20 - 62
    k = room / ((hi - lo) or 1.0)
    z = lab + 8 + (62 if lo < 0 else 0) * (0 if hi > 0 else 1) + (-lo) * k
    o = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(title or "bars")}"><rect width="{w}" height="{h}" fill="{PAPER}"/>']
    if title:
        o.append(_text(12, 17, title, size=14, colour=INK, weight=600))
    for i, (a, _) in enumerate(items):
        y, b = top + i * row, v[i]
        x = z + min(b, 0) * k
        o.append(_text(lab, y + 15, a, "end", colour=INK))
        o.append(f'<rect x="{x:.1f}" y="{y + 4}" width="{max(abs(b) * k, 1):.1f}" height="14" rx="2" fill="{SERIES[0] if b >= 0 else SERIES[1]}"/>')
        right = b >= 0
        o.append(_text(z + max(b, 0) * k + 6 if right else z + 6, y + 15, f"{label(float(f'{b:.3g}'))} {unit}".strip()))
    o.append(f'<path d="M{z:.1f} {top}V{h - 8}" stroke="{INK2}"/>')
    return "".join(o) + "</svg>"


# --- pictures -------------------------------------------------------------------------------------------------
def _ramp(stops, n=256):
    c = np.array([[int(s[i:i + 2], 16) for i in (1, 3, 5)] for s in stops], float)
    t = np.linspace(0, len(c) - 1, n)
    i = np.minimum(t.astype(int), len(c) - 2)
    return (c[i] + (c[i + 1] - c[i]) * (t - i)[:, None]).round().astype(np.uint8)


DIVERGING = _ramp(["#d9eafd", "#84b9f3", "#338ced", "#2a5f98", "#4c5357", "#8a4441", "#d8494a", "#f59a90", "#ffe3dc"])
SEQUENTIAL = _ramp(["#f8f9f8", "#cfe0f2", "#8fb8e4", "#4a8ad0", "#1f5fa6", "#123a68", "#0a1f38"])


def png(rgb) -> bytes:
    """An RGB picture [rows, columns, 3] as a PNG file."""
    a = np.asarray(rgb, np.uint8)
    h, w, _ = a.shape
    raw = b"".join(b"\0" + a[i].tobytes() for i in range(h))
    part = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))  # noqa: E731
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(raw, 6)) + part(b"IEND", b"")


def heat_map(z, x, y, xlabel="", ylabel="", title="", unit="", middle=None, w=520, h=330, limits=None, marks=(), xlog=False, lines=(), region=None) -> str:
    """A table z[y, x] as colours. middle: value that is neutral (diverging colours), otherwise light to dark."""
    z, x, y = np.asarray(z, float), np.asarray(x, float), np.asarray(y, float)
    if z.size and min(z.shape) > 1:  # onto a fine regular grid, so that the picture fits the axes exactly
        gx = np.geomspace(x[0], x[-1], max(len(x), 260)) if xlog else np.linspace(x[0], x[-1], max(len(x), 260))
        gy = np.linspace(y[0], y[-1], max(len(y), 200))
        z = np.array([np.interp(gx, x, row) for row in z])
        z = np.array([np.interp(gy, y, col) for col in z.T]).T
        x, y = gx, gy
    good = z[np.isfinite(z)]
    if not good.size:
        return line_chart([], title=title)
    lo, hi = limits or (float(np.quantile(good, 0.002)), float(np.quantile(good, 0.998)))
    if middle is not None:
        r = max(hi - middle, middle - lo, 1e-12)
        lo, hi = middle - r, middle + r
    cmap = DIVERGING if middle is not None else SEQUENTIAL
    i = np.clip((z - lo) / ((hi - lo) or 1.0) * 255, 0, 255)
    rgb = np.where(np.isfinite(z)[..., None], cmap[np.nan_to_num(i).astype(int)], np.array([226, 229, 229], np.uint8))[::-1]
    left, top, bottom, right = 58, 14 + (22 if title else 0) + (18 if marks else 0), 40, 74
    pw, ph = w - left - right, h - top - bottom
    fx = math.log10 if xlog else float
    px = lambda v: left + (fx(v) - fx(x[0])) / ((fx(x[-1]) - fx(x[0])) or 1) * pw  # noqa: E731
    py = lambda v: top + ph - (v - y[0]) / ((y[-1] - y[0]) or 1) * ph  # noqa: E731
    o = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{html.escape(title or "map")}"><rect width="{w}" height="{h}" fill="{PAPER}"/>',
         f'<image x="{left}" y="{top}" width="{pw}" height="{ph}" preserveAspectRatio="none" href="data:image/png;base64,{base64.b64encode(png(rgb)).decode()}"/>']
    if title:
        o.append(_text(left, 17, title, size=14, colour=INK, weight=600))
    ty, tx = nice(y[0], y[-1], max(int(ph / 50), 2)), decades(x[0], x[-1]) if xlog else nice(x[0], x[-1], max(int(pw / 75), 2))
    o += [_text(left - 6, py(v) + 4, label(v, ty[1] - ty[0] if len(ty) > 1 else None), "end") for v in ty]
    o += [_text(px(v), h - bottom + 16, f"{label(v / 1000)}k" if xlog and v >= 1000 else label(v, tx[1] - tx[0] if len(tx) > 1 and not xlog else None), "middle") for v in tx]
    o += [_text((left + w - right) / 2, h - 6, xlabel, "middle"), _text(0, 0, ylabel, "middle", extra=f' transform="translate(13 {top + ph / 2}) rotate(-90)"')]
    for a, b, t in marks:
        o.append(f'<path d="M{px(b):.1f} {top}v{ph}" stroke="{PAPER}" stroke-opacity=".7"/>' + (_text((px(a) + px(b)) / 2, top - 5, t, "middle", 11) if px(b) - px(a) > 7 * len(t) else ""))
    path = lambda pts: "".join(f"{'L' if k else 'M'}{px(a):.1f} {py(b):.1f}" for k, (a, b) in enumerate(pts))  # noqa: E731
    for lv, polys in lines:  # contour lines
        o += [f'<path d="{path(p)}" fill="none" stroke="{INK}" stroke-width="1.1"/>' for p in polys if len(p) > 2]
    inside = lambda a, b: True  # noqa: E731
    if region:  # the map ends at the full-load curve
        rx, hi_, lo_ = region["x"], region["top"], region["bottom"]
        for edge, yy in ((hi_, y[-1]), (lo_, y[0])):
            o.append(f'<path d="{path([(rx[0], yy), *zip(rx, edge), (rx[-1], yy)])}Z" fill="#e2e5e5"/>')
        o.append(f'<path d="{path(zip(rx, hi_))}" fill="none" stroke="{INK}" stroke-width="2"/>')
        inside = lambda a, b: np.interp(a, rx, lo_) < b < np.interp(a, rx, hi_)  # noqa: E731
    for lv, polys in lines:
        p = [q for w_ in polys for q in w_ if inside(*q)]
        if len(p) > 2:
            a, b = p[len(p) // 2]
            o.append(f'<rect x="{px(a) - 15:.1f}" y="{py(b) - 8:.1f}" width="30" height="15" rx="2" fill="{PAPER}" fill-opacity=".86"/>' + _text(px(a), py(b) + 4, label(lv), "middle", 12, INK, 600))
    bar = base64.b64encode(png(cmap[::-1].reshape(256, 1, 3))).decode()
    o.append(f'<image x="{w - right + 14}" y="{top}" width="11" height="{ph}" preserveAspectRatio="none" href="data:image/png;base64,{bar}"/>')
    o += [_text(w - right + 29, top + ph - (v - lo) / (hi - lo) * ph + 4, label(v)) for v in nice(lo, hi, 4)]
    if unit:
        o.append(_text(w - 6, 17, unit, "end"))
    return "".join(o) + "</svg>"
