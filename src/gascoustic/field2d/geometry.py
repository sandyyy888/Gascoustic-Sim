"""Walls: from shapes to cells that may be cut anywhere, not only along the grid lines.

Every shape gives its signed distance at the corners of the cells. A straight cut between the corners
then yields, for every cell, the open part of its four faces, the gas volume, and the area, direction
and distance of the wall inside it. All of them fit together exactly (closed surface), which is what
keeps gas at rest at rest and lets nothing leak.
"""
from __future__ import annotations

import numpy as np

SMALLEST = 0.2  # cells with less gas than this share become solid
SNAP = 0.03  # walls closer than this (in cells) to a corner are moved onto it


def segment_distance(X, Y, a, b):
    L2 = max((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2, 1e-30)
    f = np.clip(((X - a[0]) * (b[0] - a[0]) + (Y - a[1]) * (b[1] - a[1])) / L2, 0, 1)
    return np.hypot(X - a[0] - f * (b[0] - a[0]), Y - a[1] - f * (b[1] - a[1]))


def line_distance(X, Y, pts, reach=None):
    """Distance to a line through `pts`; beyond `reach` only a lower bound (much faster for long lines)."""
    pts = [tuple(p) for p in pts]
    seg = list(zip(pts[:-1], pts[1:])) if len(pts) > 1 else [(pts[0], pts[0])]
    if reach is None:
        return np.min([segment_distance(X, Y, a, b) for a, b in seg], 0)
    d = np.full(X.shape, float(reach))
    x, y = X[0], Y[:, 0]
    for a, b in seg:
        i = slice(*np.searchsorted(x, (min(a[0], b[0]) - reach, max(a[0], b[0]) + reach)))
        j = slice(*np.searchsorted(y, (min(a[1], b[1]) - reach, max(a[1], b[1]) + reach)))
        if i.start < i.stop and j.start < j.stop:
            d[j, i] = np.minimum(d[j, i], segment_distance(X[j, i], Y[j, i], a, b))
    return d


def polygon_distance(X, Y, P):
    """Negative inside."""
    inside = np.zeros(X.shape, bool)
    for (x0, y0), (x1, y1) in zip(P, np.roll(P, -1, 0)):
        c = (y0 > Y) != (y1 > Y)
        with np.errstate(divide="ignore", invalid="ignore"):
            inside ^= c & (X < (x1 - x0) * (Y - y0) / (y1 - y0) + x0)
    return line_distance(X, Y, [*P, P[0]]) * np.where(inside, -1.0, 1.0)


class Walls:
    """Signed distance to the nearest wall at all cell corners, positive in the gas, in cells."""

    def __init__(self, x0, y0, dx, nx, ny):
        self.dx, self.nx, self.ny = dx, nx, ny
        self.X, self.Y = np.meshgrid(x0 + np.arange(nx + 1) * dx, y0 + np.arange(ny + 1) * dx)
        self.phi = np.full((ny + 1, nx + 1), 1e3)

    def copy(self):
        w = object.__new__(Walls)
        w.__dict__.update(self.__dict__)
        w.phi = self.phi.copy()
        return w

    def add(self, distance):
        self.phi = np.minimum(self.phi, distance / self.dx)

    def carve(self, distance):
        self.phi = np.maximum(self.phi, -distance / self.dx)

    def stroke(self, pts, width, solid):
        d = line_distance(self.X, self.Y, pts, width / 2 + 3 * self.dx) - width / 2
        (self.add if solid else self.carve)(d)

    def cells(self, y0=0.0, axisymmetric=False):
        return Cells(self.phi, y0 / self.dx if axisymmetric else None)


class Cells:
    """What the solver needs to know about every cell.

    solid [ny, nx]; ax [ny, nx + 1] and ay [ny + 1, nx]: open part of the faces; vol [ny, nx]: gas share;
    cut: index of a cut cell or -1; table: one row per cut cell (columns below); wu, wv: friction area
    over distance to the wall and volume, for the two velocity components.
    """

    AXL, AXH, AYL, AYH, IV, WXL, WXH, WYL, WYH, NX, NY, SRC, UX, UY, FR = range(15)
    COLUMNS = 15

    def __init__(self, phi, r0=None):
        phi = np.where(np.abs(phi) < SNAP, 0.0, phi)
        g = phi > 0
        ny, nx = phi.shape[0] - 1, phi.shape[1] - 1
        with np.errstate(divide="ignore", invalid="ignore"):
            def part(a, b):  # open share of the edge between two corners
                hi, lo = np.maximum(a, b), np.minimum(a, b)
                return np.where(lo > 0, 1.0, np.where(hi <= 0, 0.0, np.where(lo == 0, 1.0, hi / (hi - lo))))

            ax, ay = part(phi[:-1], phi[1:]), part(phi[:, :-1], phi[:, 1:])
        corners = g[:-1, :-1].astype(int) + g[:-1, 1:] + g[1:, 1:] + g[1:, :-1]
        zero = (phi[:-1, :-1] < 0).astype(int) + (phi[:-1, 1:] < 0) + (phi[1:, 1:] < 0) + (phi[1:, :-1] < 0)
        vol = np.where(corners > 0, 1.0, 0.0)
        # cells that the wall passes through: polygon of the gas part, corner by corner
        J, I = np.nonzero((corners > 0) & (zero > 0) | (corners == 1))
        poly = _polygons(phi, J, I)
        vol[J, I] = poly[0]
        solid = vol < SMALLEST
        blocked = np.zeros_like(solid)
        while True:  # solid cells close their faces, which may shut in others
            ax[:, :-1][solid] = ax[:, 1:][solid] = ay[:-1][solid] = ay[1:][solid] = 0.0
            blocked = ~solid & (ax[:, :-1] + ax[:, 1:] + ay[:-1] + ay[1:] <= 0) & (vol < 1)
            if not blocked.any():
                break
            solid |= blocked
        vol[solid] = 0.0
        self.solid, self.ax, self.ay, self.vol = solid, ax, ay, vol
        partial = np.zeros_like(solid)
        for a in (ax[:, :-1], ax[:, 1:], ay[:-1], ay[1:]):
            partial |= (a > 0) & (a < 1)
        flag = ~solid & ((vol < 1) | partial)
        self.cut = np.full((ny, nx), -1, np.int32)
        cj, ci = np.nonzero(flag)
        self.cut[cj, ci] = np.arange(len(cj))
        self.at = np.stack([cj, ci], 1).astype(np.int32)
        self._table(cj, ci, poly, J, I, r0)
        # no-slip walls: 1 / distance (half a cell) for every closed face next to uncut gas
        free = ~solid & ~flag
        self.wv = 2.0 * free * ((ax[:, :-1] == 0).astype(float) + (ax[:, 1:] == 0))  # walls across x slow v
        self.wu = 2.0 * free * ((ay[:-1] == 0).astype(float) + (ay[1:] == 0))
        self.wu[cj, ci] = self.wv[cj, ci] = self.table[:, self.FR]

    def _table(self, cj, ci, poly, J, I, r0):
        n, t = len(cj), np.zeros((len(cj), self.COLUMNS))
        xl, xh, yl, yh, V = self.ax[cj, ci], self.ax[cj, ci + 1], self.ay[cj, ci], self.ay[cj + 1, ci], self.vol[cj, ci]
        where = np.full(self.solid.shape, -1)
        where[J, I] = np.arange(len(J))
        k = where[cj, ci]
        cx, cy, wx, wy = (np.where(k >= 0, q[np.maximum(k, 0)], d) if len(J) else np.full(n, d) for q, d in zip(poly[1:], (0.5, 0.5, 0.5, 0.5)))
        for lo, hi, a, b in ((xl, xh, self.WXL, self.WXH), (yl, yh, self.WYL, self.WYH)):
            s = np.abs(lo - hi)
            with np.errstate(divide="ignore", invalid="ignore"):
                part = np.where(s > 0, np.clip((V - np.minimum(lo, hi)) / s, 0, 1), 1.0)  # mean depth behind the shielded part
            t[:, a], t[:, b] = np.where(lo > hi, s * (1 - part), 0.0), np.where(hi > lo, s * (1 - part), 0.0)
        # a face shielded from both sides must not lose more than its shielded part
        for (dj, di), hi, lo, up, dn in (((0, 1), self.WXH, self.WXL, xh - xl, xl - xh), ((1, 0), self.WYH, self.WYL, yh - yl, yl - yh)):
            jn, in_ = cj + dj, ci + di
            ok = (jn < self.cut.shape[0]) & (in_ < self.cut.shape[1])
            m = np.full(n, -1)
            m[ok] = self.cut[jn[ok], in_[ok]]
            both = np.nonzero((m >= 0) & (t[:, hi] > 0))[0]
            both = both[t[m[both], lo] > 0]
            room = np.minimum(up[both], dn[m[both]])
            f = np.minimum(1.0, room / (t[both, hi] + t[m[both], lo]))
            t[both, hi] *= f
            t[m[both], lo] *= f
        rc = np.ones(n) if r0 is None else r0 + cj + 0.5
        if r0 is None:
            Nx, Ny, S, iv = xh - xl, yh - yl, np.zeros(n), 1 / V
            axl, axh = xl, xh
        else:  # areas and volumes of rings
            rl, rh = r0 + cj, r0 + cj + 1.0
            low = (self.ay[cj, ci] > 0) | (yh == 0)  # which end of a partly open side face is open?
            side = lambda a: np.where(low, rl + a / 2, rh - a / 2) / rc * a  # noqa: E731
            axl, axh = side(xl), side(xh)
            Nx, Ny, S = axh - axl, (rh * yh - rl * yl - V) / rc, V / rc
            iv = rc / (V * (rl + cy))
        A = np.hypot(Nx, Ny)
        ux, uy = np.where(A > 1e-9, Nx / np.maximum(A, 1e-9), 1.0), np.where(A > 1e-9, Ny / np.maximum(A, 1e-9), 0.0)
        dist = np.maximum(np.abs((cx - wx) * ux + (cy - wy) * uy), 0.1)
        for col, v in ((self.AXL, axl), (self.AXH, axh), (self.AYL, yl), (self.AYH, yh), (self.IV, iv), (self.NX, Nx), (self.NY, Ny), (self.SRC, S),
                       (self.UX, ux), (self.UY, uy), (self.FR, np.hypot(xh - xl, yh - yl) / (dist * V))):
            t[:, col] = v
        self.table = t.astype(np.float32)

    def outline(self, phi=None):
        """The walls as line pieces [n, 4] in cells (x0, y0, x1, y1), for drawing."""
        return getattr(self, "pieces", np.zeros((0, 4)))


def _polygons(phi, J, I):
    """Volume, centroid and middle of the wall for the gas part of the cells (J, I), in cell units."""
    n = len(J)
    if n == 0:
        return np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0)
    P = np.array([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)])
    f = np.stack([phi[J, I], phi[J, I + 1], phi[J + 1, I + 1], phi[J + 1, I]], 1)
    vx, vy, use = np.zeros((n, 8)), np.zeros((n, 8)), np.zeros((n, 8), bool)
    mx, my, count = np.zeros(n), np.zeros(n), np.zeros(n)
    for k in range(4):
        a, b, m = f[:, k], f[:, (k + 1) % 4], 2 * k
        vx[:, m], vy[:, m], use[:, m] = P[k][0], P[k][1], a > 0
        cross = ((a > 0) & (b <= 0)) | ((a <= 0) & (b > 0))
        with np.errstate(divide="ignore", invalid="ignore"):
            s = np.where(cross, a / (a - b), 0.0)
        Q = P[(k + 1) % 4]
        vx[:, m + 1], vy[:, m + 1], use[:, m + 1] = P[k][0] + s * (Q[0] - P[k][0]), P[k][1] + s * (Q[1] - P[k][1]), cross
        mx += np.where(cross, vx[:, m + 1], 0.0)
        my += np.where(cross, vy[:, m + 1], 0.0)
        count += cross
    # unused corners repeat the one before, so they add nothing to the area
    first = np.argmax(use, 1)
    r = np.arange(n)
    x, y = vx[r, first], vy[r, first]
    x0, y0, area, sx, sy = x.copy(), y.copy(), np.zeros(n), np.zeros(n), np.zeros(n)
    for q in range(1, 9):
        i = (first + q) % 8
        u = use[r, i]
        xn, yn = np.where(u, vx[r, i], x), np.where(u, vy[r, i], y)
        if q == 8:
            xn, yn = x0, y0
        c = x * yn - xn * y
        area += c / 2
        sx += (x + xn) * c / 6
        sy += (y + yn) * c / 6
        x, y = xn, yn
    a = np.maximum(area, 1e-12)
    return area, sx / a, sy / a, mx / np.maximum(count, 1), my / np.maximum(count, 1)
