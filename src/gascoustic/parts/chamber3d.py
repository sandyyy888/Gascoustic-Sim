"""Cut a muffler into the lattice of cells that net/lattice.py works on."""
from __future__ import annotations

import math

import numpy as np

from ..units import ConfigError


class Box:
    """Cells, faces between them, and the windows through which pipes look in.

    x runs along the muffler, y sideways, z up; the origin is the centre of the front plate.
    `ends`: {name: (y, z, depth, diameter, at_back)}. A tube that reaches in is a tunnel of blocked faces.
    """

    def __init__(self, length, width, height, shape="round", cell=0.03, ends=None, baffles=0, baffle_open=0.15, packing=0.0):
        self.length, self.width, self.height, self.shape = length, width, width if shape == "round" else height, shape
        nx, ny, nz = (max(int(round(s / cell)), 2) for s in (length, width, self.height))
        if nx * ny * nz > 60000:
            raise ConfigError(f"{nx * ny * nz} cells are too many for a muffler; choose a larger cell size")
        dx, dy, dz = length / nx, width / ny, self.height / nz
        y, z = (np.arange(ny) + 0.5) * dy - width / 2, (np.arange(nz) + 0.5) * dz - self.height / 2
        Y, Z = np.meshgrid(y, z, indexing="ij")
        if shape == "box":
            inside, area = np.ones((ny, nz), bool), width * self.height
        else:
            inside = (Y / (width / 2)) ** 2 + (Z / (self.height / 2)) ** 2 <= 1.0
            area = math.pi / 4 * width * self.height
        self.area = area
        stretch = area / (inside.sum() * dy * dz)  # stair steps get the true cross-section back
        solid = np.zeros((nx, ny, nz), bool)
        solid[:, ~inside] = True
        holes, columns = {}, {}
        for name, (py, pz, depth, d, back) in (ends or {}).items():
            limit = (max(width / 2 - d / 2, 1e-6), max(self.height / 2 - d / 2, 1e-6))
            off = max(abs(py) / limit[0], abs(pz) / limit[1]) if shape == "box" else math.hypot(py / limit[0], pz / limit[1])
            if off > 1.01:
                raise ConfigError(f"the pipe at '{name}' does not fit into the end plate at that place")
            if depth > length - 0.5 * dx:
                raise ConfigError(f"the pipe at '{name}' reaches further in than the muffler is long")
            want = max(int(round(math.pi / 4 * d * d / (dy * dz * stretch))), 1)  # cells its cross-section covers
            r2 = np.where(inside, (Y - py) ** 2 + (Z - pz) ** 2, np.inf)
            hole = np.zeros((ny, nz), bool)
            hole.ravel()[r2.ravel().argsort()[:want]] = True
            i = min(int(round(depth / dx)), nx - 1)
            solid[(slice(nx - i, nx) if back else slice(0, i)), hole] = True  # the tube takes this room away
            holes[name], columns[name] = hole, nx - 1 - i if back else i
        index = -np.ones((nx, ny, nz), int)
        n = int((~solid).sum())
        index[~solid] = np.arange(n)
        self.index, self.dims, self.spacing = index, (nx, ny, nz), (dx, dy, dz)
        self.x, self.y, self.z = (np.arange(nx) + 0.5) * dx, y, z
        self.iv = np.full(n, 1.0 / (dx * dy * dz * stretch))
        self.volume = float((1.0 / self.iv).sum())
        self.windows = {k: [int(q) for q in index[columns[k]][h] if q >= 0] for k, h in holes.items()}
        for k, w in self.windows.items():
            if not w:
                raise ConfigError(f"the pipe at '{k}' ends inside another tube")
        opening = {a: np.ones(self._pairs(a)[0].shape) for a in range(3)}  # open share of every face
        for k in range(baffles):  # plates across the box, open on alternating sides
            i = int(round((k + 1) * nx / (baffles + 1))) - 1
            u = Y if width >= self.height else Z
            order = np.argsort((u if k % 2 == 0 else -u)[inside], kind="stable")
            share = np.zeros(inside.sum())
            m = max(int(round(baffle_open * len(order))), 1)
            share[order[:m]] = min(baffle_open * len(order) / m, 1.0)
            opening[0][i][inside] = share
        faces, props = [], []
        for a, (step, across) in enumerate(((dx, dy * dz * stretch), (dy, dx * dz * stretch), (dz, dx * dy * stretch))):
            p, q = self._pairs(a)
            keep = (p >= 0) & (q >= 0) & (opening[a] > 0)
            for i0, i1, o in zip(p[keep], q[keep], opening[a][keep]):
                faces.append((int(i0), int(i1)))
                # a hole in a plate adds inertia of about its own size and the loss of a sharp edge
                extra = 0.0 if o >= 1.0 else 0.8 * math.sqrt(across * o) * (1.0 - o)
                loss = 0.0 if o >= 1.0 else 0.5 * (1.0 / (0.7 * o) - 1.0) ** 2 / (across * step)
                props.append((across * o / (step + extra), packing, loss))
        self.faces, self.props = faces, props

    def _pairs(self, axis):
        a = np.moveaxis(self.index, axis, 0)
        p, q = a[:-1], a[1:]
        return np.moveaxis(p, 0, axis), np.moveaxis(q, 0, axis)

    @property
    def cells(self):
        return len(self.iv)
