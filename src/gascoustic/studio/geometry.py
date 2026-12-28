"""Pipe geometry from CAD: turn a drawn pipe into the length and the diameters the simulation needs.

    s = pipe_from_file("primary.stl")           # millimetres unless said otherwise
    s.length, s.diameter                        # along the bent centre line, in metres
    print(s.yaml("primary"))                    # ready to paste into a description

Accepted: STL (text and binary) and OBJ files that contain the *inside* of one pipe, either as a closed
body (the gas volume, with or without end faces) or as an open skin, and CSV tables with distance and
diameter (or area). The pipe may be bent and tapered as you like, but it has to be one pipe: a manifold
is imported branch by branch.

How it works: a smooth function is computed on the surface that is 0 at one end and 1 at the other (the
way heat would spread through the wall). Its level lines are cross-sections that stay square to the
pipe, however it bends; their centres form the centre line and their enclosed areas the area curve.
"""
from __future__ import annotations

import math
import re
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..units import ConfigError

SCALE = {"mm": 1e-3, "cm": 1e-2, "m": 1.0, "in": 0.0254}


@dataclass
class PipeShape:
    s: np.ndarray  # distance along the centre line, m
    area: np.ndarray  # m2
    centre: np.ndarray  # [n, 3], m
    name: str = ""
    volume: float = 0.0  # m3, enclosed by the surface
    bend: float = 0.0  # total change of direction, degrees
    note: str = ""

    @property
    def length(self):
        return float(self.s[-1])

    @property
    def diameter(self):
        """Diameter of a round pipe with the same area."""
        return np.sqrt(4 * self.area / math.pi)

    def profile(self, points=12) -> list[tuple[float, float]]:
        """The few (distance, diameter) pairs that describe the shape best."""
        d, keep = self.diameter, [0, len(self.s) - 1]
        while len(keep) < points:
            line = np.interp(self.s, self.s[keep], d[keep])
            e = np.abs(line - d)
            i = int(np.argmax(e))
            if e[i] < 0.004 * d.mean() or i in keep:
                break
            keep = sorted([*keep, i])
        return [(float(self.s[i]), float(d[i])) for i in keep]

    def yaml(self, name="") -> str:
        """Settings for a pipe, for example under exhaust.headers.primary or in a list of pipes."""
        p = self.profile()
        ds = [d for _, d in p]
        head = f"# {name or self.name}: {self.length * 1e3:.1f} mm long, {min(ds) * 1e3:.1f} to {max(ds) * 1e3:.1f} mm wide, {self.volume * 1e6:.0f} cc, bends {self.bend:.0f} deg in total\n" if self.volume else ""
        if (max(ds) - min(ds)) < 0.01 * max(ds):
            return head + f"{{length: {self.length * 1e3:.1f} mm, diameter: {np.mean(ds) * 1e3:.2f} mm}}"
        return head + "{profile: [" + ", ".join(f"[{x * 1e3:.1f} mm, {d * 1e3:.2f} mm]" for x, d in p) + "]}"


# --- reading meshes ------------------------------------------------------------------------------------------
def read_mesh(file) -> tuple[np.ndarray, np.ndarray]:
    """(corner points, triangles) of an STL or OBJ file, points that coincide joined."""
    data = Path(file).read_bytes()
    if str(file).lower().endswith(".obj"):
        V, T = [], []
        for ln in data.decode("utf-8", "replace").splitlines():
            q = ln.split()
            if not q:
                continue
            if q[0] == "v" and len(q) >= 4:
                V.append([float(v) for v in q[1:4]])
            elif q[0] == "f":
                idx = [int(v.split("/")[0]) for v in q[1:]]
                idx = [i - 1 if i > 0 else len(V) + i for i in idx]
                T += [(idx[0], idx[k], idx[k + 1]) for k in range(1, len(idx) - 1)]
        if not V or not T:
            raise ConfigError(f"{file}: no surface found in this file")
        return _weld(np.array(V, float)[np.array(T, int)])
    n = struct.unpack("<I", data[80:84])[0] if len(data) >= 84 else 0
    if len(data) == 84 + 50 * n and n > 0:
        q = np.frombuffer(data, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), n, 84)["v"].astype(float)
    else:
        num = re.findall(rb"vertex\s+([-+\d.eE]+)\s+([-+\d.eE]+)\s+([-+\d.eE]+)", data)
        if len(num) < 9 or len(num) % 3:
            raise ConfigError(f"{file}: this is not a complete STL file")
        q = np.array(num, dtype="S32").astype(float).reshape(-1, 3, 3)
    return _weld(q)


def _weld(tri):
    P = tri.reshape(-1, 3)
    size = float(np.ptp(P, axis=0).max())
    if not size > 0:
        raise ConfigError("the surface has no size")
    key = np.round(P / (1e-5 * size)).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    T = inv.reshape(-1, 3)
    good = (T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 2] != T[:, 0])
    return P[first], T[good]


def _normals(V, T):
    n = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
    a = np.linalg.norm(n, axis=1)
    return n / np.maximum(a, 1e-300)[:, None], a / 2


# --- finding the ends ------------------------------------------------------------------------------------------
def _loops(V, T):
    """Open rims of a surface: lists of corner numbers."""
    E = np.sort(np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
    e, c = np.unique(E, axis=0, return_counts=True)
    nxt = {}
    for a, b in e[c == 1]:
        nxt.setdefault(int(a), []).append(int(b))
        nxt.setdefault(int(b), []).append(int(a))
    out = []
    while nxt:
        a = next(iter(nxt))
        loop, stack = {a}, [a]
        while stack:
            for q in nxt.get(stack.pop(), []):
                if q not in loop:
                    loop.add(q)
                    stack.append(q)
        for q in loop:
            nxt.pop(q, None)
        out.append(np.array(sorted(loop)))
    return out


def _end_faces(V, T):
    """Flat end faces of a closed body: groups of triangles that lie in one plane, touch each other and are
    bordered by a sharp edge all around. Returns lists of triangle numbers, most suitable pair first."""
    n, a = _normals(V, T)
    E = np.sort(np.stack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]], 1).reshape(-1, 2), axis=1)
    order = np.lexsort((E[:, 1], E[:, 0]))
    S = E[order]
    same = np.where((S[1:] == S[:-1]).all(1))[0]
    A, B = order[same] // 3, order[same + 1] // 3
    dot = (n[A] * n[B]).sum(1)
    parent = np.arange(len(T))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, j in zip(A[dot > 0.99985], B[dot > 0.99985]):
        parent[root(i)] = root(j)
    group = np.array([root(i) for i in range(len(T))])
    sharp = {}  # how sharp the edges around each group are, on average
    for i, j, d in zip(A, B, dot):
        for g, h in ((group[i], group[j]), (group[j], group[i])):
            if g != h:
                sharp.setdefault(g, []).append(d)
    faces = []
    for g in np.unique(group):
        tri = np.where(group == g)[0]
        if g in sharp and np.mean(np.array(sharp[g]) < 0.75) > 0.9:
            P = V[np.unique(T[tri])]
            faces.append((float(a[tri].sum()), tri, P.mean(0), n[tri[0]], float(np.linalg.norm(P - P.mean(0), axis=1).max())))
    return faces


def _split_ends(V, T):
    """(corner numbers of end 1, of end 2, triangles of the wall)."""
    loops = [q for q in _loops(V, T) if len(q) >= 3]
    if len(loops) == 2:
        return loops[0], loops[1], T
    if len(loops) > 2:
        raise ConfigError(f"the surface has {len(loops)} openings; import one pipe at a time, with exactly two ends")
    faces = _end_faces(V, T)
    if len(loops) == 1 and faces:
        f = max(faces, key=lambda q: q[0])
        return loops[0], np.unique(T[f[1]]), np.delete(T, f[1], 0)
    if len(faces) < 2:
        raise ConfigError("no two flat ends found. Export the inside of one pipe with square-cut ends, or leave the ends open")
    # among all pairs of flat faces take two that are compact, alike and far apart compared with their size
    best = None
    for i in range(len(faces)):
        for j in range(i):
            a, b = faces[i], faces[j]
            if len(np.intersect1d(T[a[1]], T[b[1]])):
                continue  # neighbours, for example two sides of a square duct
            fill = min(a[0] / (math.pi * a[4] ** 2 + 1e-300), b[0] / (math.pi * b[4] ** 2 + 1e-300))
            far = float(np.linalg.norm(a[2] - b[2])) / math.sqrt(max(a[0], b[0]))
            score = fill * min(a[0], b[0]) / max(a[0], b[0]) * min(far, 3.0) * (1 if fill > 0.5 else 0.2)
            if best is None or score > best[0]:
                best = (score, a, b)
    if best is None:
        raise ConfigError("no two separate flat ends found. Export the inside of one pipe with square-cut ends, or leave the ends open")
    _, a, b = best
    drop = np.concatenate([a[1], b[1]])
    return np.unique(T[a[1]]), np.unique(T[b[1]]), np.delete(T, drop, 0)


# --- the smooth function from end to end ---------------------------------------------------------------------------
def _refine(V, T, longest, mark):
    """Split long edges, so that the function has enough places to live on. mark: 1 and 2 for the corners
    on the two ends; new points between two of them belong to that end as well."""
    for _ in range(12):
        E = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
        L = np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1).reshape(3, -1)
        k = np.argmax(L, 0)
        split = L.max(0) > longest
        if not split.any() or len(T) > 400_000:
            break
        # split every marked edge once, in all triangles that share it
        m = len(T)
        idx = np.arange(m)[split]
        keys = np.sort(np.stack([T[idx, k[idx]], T[idx, (k[idx] + 1) % 3]], 1), 1)
        uniq = np.unique(keys, axis=0)
        mid = dict(zip(map(tuple, uniq), range(len(V), len(V) + len(uniq))))
        V = np.concatenate([V, 0.5 * (V[uniq[:, 0]] + V[uniq[:, 1]])])
        mark = np.concatenate([mark, np.where(mark[uniq[:, 0]] == mark[uniq[:, 1]], mark[uniq[:, 0]], 0)])
        out = []
        for t in T:
            e = [mid.get((min(t[i], t[(i + 1) % 3]), max(t[i], t[(i + 1) % 3]))) for i in range(3)]
            c = sum(x is not None for x in e)
            a, b, d = t
            if c == 0:
                out.append((a, b, d))
            elif c == 3:
                out += [(a, e[0], e[2]), (e[0], b, e[1]), (e[2], e[1], d), (e[0], e[1], e[2])]
            else:
                while e[0] is None or (c == 2 and e[1] is None):  # turn until the split edges come first
                    a, b, d = b, d, a
                    e = e[1:] + e[:1]
                if c == 1:
                    out += [(a, e[0], d), (e[0], b, d)]
                else:
                    out += [(a, e[0], d), (e[0], e[1], d), (e[0], b, e[1])]
        T = np.array(out)
    return V, T, np.where(mark == 1)[0], np.where(mark == 2)[0]


def _spread(V, T, end0, end1):
    """Harmonic function on the surface: 0 on one end, 1 on the other (cotangent weights, conjugate gradients)."""
    n = len(V)
    I, J, W = [], [], []
    for a, b, c in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
        p, q = V[T[:, a]] - V[T[:, c]], V[T[:, b]] - V[T[:, c]]
        w = 0.5 * (p * q).sum(1) / np.maximum(np.linalg.norm(np.cross(p, q), axis=1), 1e-300)
        I += [T[:, a], T[:, b]]
        J += [T[:, b], T[:, a]]
        W += [w, w]
    I, J, W = np.concatenate(I), np.concatenate(J), np.clip(np.concatenate(W), -1e6, 1e6)
    diag = np.bincount(I, W, n)
    fixed = np.zeros(n, bool)
    fixed[end0] = fixed[end1] = True
    u = np.zeros(n)
    u[end1] = 1.0
    used = np.zeros(n, bool)
    used[T.ravel()] = True
    free = used & ~fixed
    A = lambda x: diag * x - np.bincount(I, W * x[J], n)  # noqa: E731
    r = np.where(free, -A(u), 0.0)
    M = np.where(free, 1 / np.maximum(diag, 1e-300), 0.0)
    z, x = M * r, np.zeros(n)
    p, rz = z.copy(), float(r @ z)
    stop = 1e-20 * max(rz, 1e-300)
    for _ in range(20 * int(math.sqrt(n)) + 2000):
        if rz <= stop:
            break
        Ap = np.where(free, A(p), 0.0)
        al = rz / float(p @ Ap)
        x += al * p
        r -= al * Ap
        z = M * r
        new = float(r @ z)
        p = z + new / rz * p
        rz = new
    return u + x


def _section(V, T, u, level):
    """Centre, area and direction of the level line u = level (a closed curve around the pipe)."""
    a = u[T] >= level
    k = a.sum(1)
    cut = (k == 1) | (k == 2)
    t, b = T[cut], a[cut]
    lone = np.where((b.sum(1) == 1)[:, None], b, ~b).argmax(1)
    i, j, l = t[np.arange(len(t)), lone], t[np.arange(len(t)), (lone + 1) % 3], t[np.arange(len(t)), (lone + 2) % 3]
    f = lambda p, q: V[p] + ((level - u[p]) / np.where(np.abs(u[q] - u[p]) > 1e-15, u[q] - u[p], 1.0))[:, None] * (V[q] - V[p])  # noqa: E731
    P, Q = f(i, j), f(i, l)
    flip = u[i] >= level
    P, Q = np.where(flip[:, None], Q, P), np.where(flip[:, None], P, Q)
    c0 = 0.5 * (P + Q)
    w = np.linalg.norm(Q - P, axis=1)
    o = (c0 * w[:, None]).sum(0) / max(w.sum(), 1e-300)
    vec = 0.5 * np.cross(P - o, Q - o)  # the area vector does not care how the pieces are ordered
    A = vec.sum(0)
    size = float(np.linalg.norm(A))
    d = A / max(size, 1e-300)
    part = vec @ d
    c = (part[:, None] * (P + Q + o) / 3).sum(0) / max(part.sum(), 1e-300)
    return c, size, d, float(w.sum())


def pipe_from_mesh(V, T, name="", stations=121) -> PipeShape:
    """Centre line and area curve of a pipe given as a triangle surface in metres."""
    if len(T) < 8:
        raise ConfigError("the surface is too simple to be a pipe")
    n, a = _normals(V, T)
    volume = abs(float((V[T[:, 0]] * np.cross(V[T[:, 1]], V[T[:, 2]])).sum() / 6))
    e0, e1, W = _split_ends(V, T)
    if len(np.intersect1d(e0, e1)):
        raise ConfigError("the two ends touch each other; this does not look like a pipe")
    c0, c1 = V[e0].mean(0), V[e1].mean(0)
    r = 0.5 * (np.linalg.norm(V[e0] - c0, axis=1).max() + np.linalg.norm(V[e1] - c1, axis=1).max())
    mark = np.zeros(len(V), int)
    mark[e0], mark[e1] = 1, 2
    V, W, e0, e1 = _refine(V, W, 0.6 * r, mark)
    u = _spread(V, W, e0, e1)
    grid = (np.arange(stations) + 0.5) / stations + 1.37e-7  # never exactly through a corner
    sec = [_section(V, W, u, g) for g in grid]
    C = np.array([s[0] for s in sec])
    A = np.array([s[1] for s in sec])
    D = np.array([s[2] for s in sec])
    step = np.linalg.norm(np.diff(C, axis=0), axis=1)
    # the two half steps at the ends: distance to the end planes along the pipe
    first, last = abs(float((C[0] - c0) @ D[0])), abs(float((C[-1] - c1) @ D[-1]))
    s = np.concatenate([[0], first + np.concatenate([[0], np.cumsum(step)]), [first + step.sum() + last]])
    area = np.concatenate([[A[0] + (A[0] - A[1]) * min(first / max(step[0], 1e-12), 1)], A, [A[-1] + (A[-1] - A[-2]) * min(last / max(step[-1], 1e-12), 1)]])
    centre = np.concatenate([[C[0] - D[0] * first * np.sign((C[1] - C[0]) @ D[0])], C, [C[-1] + D[-1] * last * np.sign((C[-1] - C[-2]) @ D[-1])]])
    if not np.all(np.isfinite(area)) or area.min() <= 0:
        raise ConfigError("no closed cross-sections found; the surface has holes or folds")
    t = np.diff(C, axis=0)
    t = np.concatenate([[D[0] * np.sign(t[0] @ D[0])], t / np.linalg.norm(t, axis=1)[:, None], [D[-1] * np.sign(t[-1] @ D[-1])]])
    t[1:-1] = 0.25 * t[:-2] + 0.5 * t[1:-1] + 0.25 * t[2:]
    t /= np.linalg.norm(t, axis=1)[:, None]
    turn = np.degrees(2 * np.arcsin(np.clip(0.5 * np.linalg.norm(np.diff(t, axis=0), axis=1), 0, 1)))
    bend = float(turn.sum()) if turn.sum() > 1.0 else 0.0
    round_ = [4 * math.pi * q[1] / max(q[3], 1e-12) ** 2 for q in sec]
    vol = float(np.trapezoid(area, s))
    note = ""
    if len(_loops(V, T)) == 0 and volume > 0 and abs(vol / volume - 1) > 0.05:
        note = f"The volume along the centre line ({vol * 1e6:.0f} cc) and the volume of the body ({volume * 1e6:.0f} cc) differ; check that the file contains the inside of a single pipe."
    elif min(round_) < 0.55:
        note = "Some cross-sections are far from round; friction and sound in very flat pipes differ from those of a round pipe with the same area."
    return PipeShape(s, area, centre, name, vol, bend, note)


def pipe_from_file(file, unit="mm", stations=121) -> PipeShape:
    """Read a pipe from STL, OBJ or a CSV table (distance, diameter or area)."""
    if unit not in SCALE:
        raise ConfigError(f"unknown unit '{unit}' (use {', '.join(SCALE)})")
    name = Path(file).stem
    if str(file).lower().endswith((".stl", ".obj")):
        V, T = read_mesh(file)
        shape = pipe_from_mesh(V * SCALE[unit], T, name, stations)
        if not 1e-3 < shape.diameter.mean() < 2 or not 5e-3 < shape.length < 100:
            shape.note = f"The pipe comes out {shape.length:.3g} m long and {shape.diameter.mean() * 1e3:.3g} mm wide. Is the drawing really in {unit}? " + shape.note
        return shape
    from .calibrate import read_table

    head, data = read_table(file)
    if data.shape[1] < 2:
        raise ConfigError("the table needs two columns: distance and diameter (or area)")
    low = [h.lower() for h in head]
    ix = next((i for i, h in enumerate(low) if re.search(r"dist|length|position|^x|^s\b|^s ", h)), 0)
    iy = next((i for i, h in enumerate(low) if i != ix and re.search(r"diam|bore|^d\b|area|radius|^r\b", h)), 1 if ix == 0 else 0)

    def factor(h, power=1):
        m = re.search(r"\b(mm|cm|m|in)\s*[²2^]*", h.split("[")[-1].split("(")[-1]) if re.search(r"[\[(]", h) else None
        return SCALE[m.group(1) if m else unit] ** power

    g = np.isfinite(data[:, ix]) & np.isfinite(data[:, iy])
    o = np.argsort(data[g, ix])
    x = data[g, ix][o] * factor(low[ix])
    y = data[g, iy][o]
    if "area" in low[iy]:
        area = y * factor(low[iy], 2)
    else:
        d = y * factor(low[iy]) * (2 if re.search(r"radius|^r\b", low[iy]) else 1)
        area = math.pi / 4 * d**2
    if len(x) < 2 or area.min() <= 0 or np.any(np.diff(x) <= 0):
        raise ConfigError("the table needs at least two rows with rising distance and positive size")
    x = x - x[0]
    return PipeShape(x, area, np.stack([x, 0 * x, 0 * x], 1), name, float(np.trapezoid(area, x)), 0.0)
