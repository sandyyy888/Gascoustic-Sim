"""Walls: from shapes to cells that may be cut anywhere, not only along the grid lines.

Every shape gives its signed distance at the corners of the cells. A straight cut between the corners
then yields, for every cell, the open part of its four faces, the gas volume, and the area, direction
and distance of the wall inside it. All of them fit together exactly (closed surface), which is what
keeps gas at rest at rest and lets nothing leak.
"""
from __future__ import annotations

import numpy as np

SMALLEST = 0.01  # cells with less gas than this share become solid; larger slivers would leave steps in the flow
POCKET = 0.6  # a cell and its largest neighbour with less gas than this between them become solid
MERGE = 0.95  # cells with less gas than this share exchange it with a neighbour after every step
SNAP = 0.01  # walls closer than this (in cells) to a corner are moved onto it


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
    """Signed distance to the nearest wall at all cell corners, positive in the gas, in cells. The same at
    four points right around each corner tells a wall from a mere seam between two regions of gas. A shape
    is a function distance(X, Y) in metres, negative inside."""

    BESIDE = ((-0.02, -0.02), (0.02, -0.02), (-0.02, 0.02), (0.02, 0.02))

    def __init__(self, x0, y0, dx, nx, ny):
        self.dx = dx
        self.X, self.Y = np.meshgrid(x0 + np.arange(nx + 1) * dx, y0 + np.arange(ny + 1) * dx)
        self.phi, self.near = np.full((ny + 1, nx + 1), 1e3), np.full((4, ny + 1, nx + 1), 1e3)

    def copy(self):
        w = object.__new__(Walls)
        w.__dict__.update(self.__dict__)
        w.phi, w.near = self.phi.copy(), self.near.copy()
        return w

    def _change(self, distance, best):
        self.phi = best(self.phi, distance(self.X, self.Y) / self.dx)
        for q, (a, b) in enumerate(self.BESIDE):
            self.near[q] = best(self.near[q], distance(self.X + a * self.dx, self.Y + b * self.dx) / self.dx)

    def add(self, distance):
        self._change(distance, np.minimum)

    def carve(self, distance):
        self._change(lambda X, Y: -distance(X, Y), np.maximum)

    def stroke(self, pts, width, solid):
        (self.add if solid else self.carve)(lambda X, Y: line_distance(X, Y, pts, width / 2 + 3 * self.dx) - width / 2)

    def cells(self, y0=0.0, axisymmetric=False):
        """Regions of gas that merely touch belong together. On their seam the distance comes from the
        corners on both sides of it."""
        p = np.pad(self.phi, 1, mode="edge")
        seam = (np.abs(self.phi) < SNAP) & (self.near.min(0) > 0)
        across = np.maximum(np.minimum(p[1:-1, :-2], p[1:-1, 2:]), np.minimum(p[:-2, 1:-1], p[2:, 1:-1]))
        return Cells(np.where(seam, np.maximum(across, 0.05), self.phi), y0 / self.dx if axisymmetric else None)


class Cells:
    """What the solver needs to know about every cell.

    solid [ny, nx]; ax [ny, nx + 1] and ay [ny + 1, nx]: open part of the faces; vol [ny, nx]: gas share;
    cut: index of a cut cell or -1; table: one row per cut cell (columns below); wu, wv: friction area
    over distance to the wall and volume, for the two velocity components.
    """

    # open faces (x low, x high, y low, y high), 1 / volume, weights of the wall's flux on shaded faces,
    # wall area (x, y; positive if the wall lies on the low side), extra pressure area of rings, wall normal
    # (into the gas), centroid of the gas; distance along the wall from there to the middle
    # of the wall; lever arms that move the face pressures to the middle of the open parts; which neighbours
    # the gas reaches
    (AXL, AXH, AYL, AYH, IV, WXL, WXH, WYL, WYH, NX, NY, SRC, UX, UY, CX, CY, TW, BX, BY, NB) = range(20)
    COLUMNS = 20
    AROUND = ((0, -1), (0, 1), (-1, 0), (1, 0), (-1, -1), (-1, 1), (1, -1), (1, 1))  # (dj, di), bit by bit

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
        J, I = np.nonzero((corners > 0) & (zero > 0))
        poly = _polygons(phi, J, I)
        vol[J, I] = poly[0]
        solid = vol < SMALLEST
        blocked = np.zeros_like(solid)
        while True:  # solid cells close their faces, which may shut in others
            ax[:, :-1][solid] = ax[:, 1:][solid] = ay[:-1][solid] = ay[1:][solid] = 0.0
            v = np.pad(np.where(solid, 0.0, vol), 1)  # the largest neighbour the gas can reach
            best = np.max([(ax[:, :-1] > 0) * v[1:-1, :-2], (ax[:, 1:] > 0) * v[1:-1, 2:], (ay[:-1] > 0) * v[:-2, 1:-1], (ay[1:] > 0) * v[2:, 1:-1]], 0)
            blocked = ~solid & (vol < 1) & ((best <= 0) | (vol + best < POCKET))
            if not blocked.any():
                break
            solid = solid | blocked
        vol[solid] = 0.0
        self.solid, self.ax, self.ay, self.vol = solid, ax, ay, vol
        self.phi = phi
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
        self.wu[cj, ci] += self.drag[cj, ci]
        self.wv[cj, ci] += self.drag[cj, ci]
        rest = free & (self.drag > 0)
        self.wu[rest] += self.drag[rest]
        self.wv[rest] += self.drag[rest]

    def _table(self, cj, ci, poly, J, I, r0):
        n, t = len(cj), np.zeros((len(cj), self.COLUMNS))
        self.table = t.astype(np.float32)
        self.drag = np.zeros(self.solid.shape)  # friction area / (distance x volume) of slanted walls
        self.pairs, self.share = np.zeros((0, 3), np.int32), np.zeros((0, 2), np.float32)
        if n == 0:
            return
        ny, nx = self.solid.shape
        xl, xh, yl, yh, V = self.ax[cj, ci], self.ax[cj, ci + 1], self.ay[cj, ci], self.ay[cj + 1, ci], self.vol[cj, ci]
        where = np.full(self.solid.shape, -1)
        where[J, I] = np.arange(len(J))
        k = where[cj, ci]
        cx, cy, wx, wy, wl = (np.where(k >= 0, q[np.maximum(k, 0)], d) for q, d in zip(poly[1:], (0.5, 0.5, 0.5, 0.5, 0.0)))
        for lo, hi, a, b in ((xl, xh, self.WXL, self.WXH), (yl, yh, self.WYL, self.WYH)):
            s = np.abs(lo - hi)
            with np.errstate(divide="ignore", invalid="ignore"):
                part = np.where(s > 0, np.clip((V - np.minimum(lo, hi)) / s, 0, 1), 1.0)  # mean depth behind the shaded part
            t[:, a], t[:, b] = np.where(lo > hi, s * (1 - part), 0.0), np.where(hi > lo, s * (1 - part), 0.0)

        def beside(dj, di):  # cut cell next door, or -1
            m, j, i = np.full(n, -1), cj + dj, ci + di
            ok = (j >= 0) & (i >= 0) & (j < ny) & (i < nx)
            m[ok] = self.cut[j[ok], i[ok]]
            return m

        # a face shaded from both sides must not lose more than its shaded part
        for (dj, di), hi, lo, up, dn in (((0, 1), self.WXH, self.WXL, xh - xl, xl - xh), ((1, 0), self.WYH, self.WYL, yh - yl, yl - yh)):
            m = beside(dj, di)
            both = np.nonzero((m >= 0) & (t[:, hi] > 0))[0]
            both = both[t[m[both], lo] > 0]
            f = np.minimum(1.0, np.minimum(up[both], dn[m[both]]) / (t[both, hi] + t[m[both], lo]))
            t[both, hi] *= f
            t[m[both], lo] *= f
        # middle of the open part of each face, in cell coordinates; and of the whole wall, including faces
        # that are closed although the gas of this cell reaches them
        g = self.phi > 0
        g00, g10, g01, g11 = g[cj, ci], g[cj, ci + 1], g[cj + 1, ci], g[cj + 1, ci + 1]

        def middle(area, low, high):
            return np.where(low & ~high, area / 2, np.where(high & ~low, 1 - area / 2, 0.5))

        def corner_part(a, b):
            hi, lo = np.maximum(a, b), np.minimum(a, b)
            with np.errstate(divide="ignore", invalid="ignore"):
                return np.where(lo > 0, 1.0, np.where(hi <= 0, 0.0, np.where(lo == 0, 1.0, hi / (hi - lo))))

        f00, f10, f01, f11 = self.phi[cj, ci], self.phi[cj, ci + 1], self.phi[cj + 1, ci], self.phi[cj + 1, ci + 1]
        own = [corner_part(f00, f01), corner_part(f10, f11), corner_part(f00, f10), corner_part(f01, f11)]
        mid = [middle(own[0], g00, g01), middle(own[1], g10, g11), middle(own[2], g00, g10), middle(own[3], g01, g11)]
        place = [(np.zeros(n), mid[0]), (np.ones(n), mid[1]), (mid[2], np.zeros(n)), (mid[3], np.ones(n))]
        sx, sy, sl = wx * wl, wy * wl, wl.copy()
        for q, o in enumerate((xl, xh, yl, yh)):
            shut = np.where(o <= 0, own[q], 0.0)
            sx, sy, sl = sx + shut * place[q][0], sy + shut * place[q][1], sl + shut
        wx, wy = np.where(sl > 0, sx / np.maximum(sl, 1e-9), 0.5), np.where(sl > 0, sy / np.maximum(sl, 1e-9), 0.5)
        # where the solver's face pressures are taken: halfway between the centroids of both cells
        arm = np.zeros((4, 2, n))
        for q, ((dj, di), o) in enumerate(zip(((0, -1), (0, 1), (-1, 0), (1, 0)), (xl, xh, yl, yh))):
            m = beside(dj, di)
            nxt = [np.where(m >= 0, c[np.maximum(m, 0)], 0.5) + d for c, d in ((cx, di), (cy, dj))]
            for a, c in enumerate((cx, cy)):
                arm[q, a] = np.where(m >= 0, (o - t[:, self.WXL + q]) * (0.5 * (c + nxt[a]) - place[q][a]), 0.0)
        # neighbours for gradients: only those the gas can reach
        pad = lambda a: np.pad(a, 1)  # noqa: E731
        ax, ay, jj, ii = pad(self.ax > 0), pad(self.ay > 0), cj + 1, ci + 1
        L, R, B, T = xl > 0, xh > 0, yl > 0, yh > 0
        L, R, B, T = L & (ci > 0), R & (ci < nx - 1), B & (cj > 0), T & (cj < ny - 1)
        reach = [L, R, B, T, (B & ax[jj - 1, ii]) | (L & ay[jj, ii - 1]), (B & ax[jj - 1, ii + 1]) | (R & ay[jj, ii + 1]),
                 (T & ax[jj + 1, ii]) | (L & ay[jj + 1, ii - 1]), (T & ax[jj + 1, ii + 1]) | (R & ay[jj + 1, ii + 1])]
        inside = np.pad(~self.solid, 1)
        t[:, self.NB] = sum((r & inside[jj + dj, ii + di]) * 2.0**q for q, (r, (dj, di)) in enumerate(zip(reach, self.AROUND)))
        rc = np.ones(n) if r0 is None else r0 + cj + 0.5
        if r0 is None:
            Nx, Ny, S, iv = xh - xl, yh - yl, np.zeros(n), 1 / V
            axl, axh = xl, xh
        else:  # areas and volumes of rings
            rl, rh = r0 + cj, r0 + cj + 1.0
            axl, axh = xl * (rl + mid[0]) / rc, xh * (rl + mid[1]) / rc
            Nx, Ny, S = axh - axl, (rh * yh - rl * yl - V) / rc, V / rc
            iv = rc / (V * (rl + cy))
        A = np.hypot(Nx, Ny)
        ux, uy = np.where(A > 1e-9, Nx / np.maximum(A, 1e-9), 1.0), np.where(A > 1e-9, Ny / np.maximum(A, 1e-9), 0.0)
        dist = np.maximum(np.abs((cx - wx) * ux + (cy - wy) * uy), 0.05)
        along = lambda x, y: y * ux - x * uy  # noqa: E731
        t[:, self.TW] = along(wx - cx, wy - cy)
        t[:, self.BX], t[:, self.BY] = along(arm[1, 0] - arm[0, 0], arm[1, 1] - arm[0, 1]), along(arm[3, 0] - arm[2, 0], arm[3, 1] - arm[2, 1])
        for col, v in ((self.AXL, axl), (self.AXH, axh), (self.AYL, yl), (self.AYH, yh), (self.IV, iv), (self.NX, Nx), (self.NY, Ny), (self.SRC, S),
                       (self.UX, ux), (self.UY, uy)
                       , (self.CX, cx), (self.CY, cy)):
            t[:, col] = v
        self.table = t.astype(np.float32)
        # small cells share their gas with the neighbour away from the wall after every step
        size = 1 / iv * rc
        whole = self.vol * (1.0 if r0 is None else (r0 + np.arange(ny) + 0.5)[:, None])
        side = np.where(np.abs(ux) > np.abs(uy), np.where(ux > 0, 1, 0), np.where(uy > 0, 3, 2))
        other = np.where(np.abs(ux) > np.abs(uy), np.where(uy > 0, 3, 2), np.where(ux > 0, 1, 0))
        open_ = np.stack([L, R, B, T], 1)
        beyond = np.pad(self.vol, 1)
        beyond = np.stack([beyond[jj, ii - 1], beyond[jj, ii + 1], beyond[jj - 1, ii], beyond[jj + 1, ii]], 1) * open_
        r = np.arange(n)
        side = np.where(beyond[r, side] >= 0.5, side, np.where(beyond[r, other] >= 0.5, other, np.argmax(beyond, 1)))
        s = np.nonzero((V < MERGE) & open_.any(1))[0]
        step = np.array(self.AROUND)[side[s]]
        nj, ni = cj[s] + step[:, 0], ci[s] + step[:, 1]
        m = self.cut[nj, ni]
        vn = np.where(m >= 0, size[np.maximum(m, 0)], whole[nj, ni])
        count = np.zeros((ny, nx))
        np.add.at(count, (nj, ni), 1)
        wn = vn / (1 + count[nj, ni])  # what the neighbour brings in, when several small cells lean on it
        self.pairs = np.stack([s, nj, ni], 1).astype(np.int32)
        # friction acts on the pair as a whole: its distance to the wall, and its share for each of the two
        give = wn / (size[s] + wn)
        qx, qy = np.where(m >= 0, cx[np.maximum(m, 0)], 0.5) + step[:, 1], np.where(m >= 0, cy[np.maximum(m, 0)], 0.5) + step[:, 0]
        away = np.abs((qx - wx[s]) * ux[s] + (qy - wy[s]) * uy[s])
        d = dist.copy()
        d[s] += give * (np.maximum(away, dist[s]) - dist[s])
        force = np.hypot(xh - xl, yh - yl) / d
        own = np.ones(n)
        own[s] = 1 - give
        self.drag[cj, ci] = force * own / V
        np.add.at(self.drag, (nj, ni), force[s] * give / self.vol[nj, ni])
        self.share = np.stack([wn / (size[s] + wn), size[s] / vn * wn / (size[s] + wn)], 1).astype(np.float32)

    def outline(self, phi=None):
        """The walls as line pieces [n, 4] in cells (x0, y0, x1, y1), for drawing."""
        return getattr(self, "pieces", np.zeros((0, 4)))


def _polygons(phi, J, I):
    """Volume, centroid, middle and length of the wall for the gas part of the cells (J, I), in cell units."""
    n = len(J)
    P = np.array([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)])
    f = np.stack([phi[J, I], phi[J, I + 1], phi[J + 1, I + 1], phi[J + 1, I]], 1)
    vx, vy, use = np.zeros((n, 8)), np.zeros((n, 8)), np.zeros((n, 8), bool)
    mx, my, count, ends = np.zeros(n), np.zeros(n), np.zeros(n), []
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
        ends.append((cross, vx[:, m + 1], vy[:, m + 1]))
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
    a, c = np.maximum(area, 1e-12), np.maximum(count, 1)
    mx, my = mx / c, my / c
    length = 2 * np.sqrt(sum(np.where(u, (x - mx) ** 2 + (y - my) ** 2, 0.0) for u, x, y in ends) / c)  # exact for two ends
    return area, sx / a, sy / a, mx, my, length
