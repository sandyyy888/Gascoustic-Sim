"""GPU backend of the 2D solver (WebGPU: Direct3D 12, Vulkan or Metal, any vendor)."""
from __future__ import annotations

import struct
from importlib import resources

import numpy as np

from .cpu import AXIS, EVERY, OPEN

MAX_BATCH = 64
PARAMS = 176  # bytes of the uniform block
SLOT = 256  # uniform buffer offsets must be multiples of 256 bytes


def wall_codes(mask, bc):
    """Cell type (low byte) plus, per direction, whether a wall (1, 2) or an open border (3, 4)
    lies one or two cells away. Order: left, right, bottom, top, three bits each from bit 8."""
    ny, nx = mask.shape
    out = np.minimum(mask, 255).astype(np.uint32)
    solid = mask == 1
    for k, (ax, step, border) in enumerate(((1, -1, bc[0]), (1, 1, bc[1]), (0, -1, bc[2]), (0, 1, bc[3]))):
        code = np.zeros((ny, nx), np.uint32)
        for d in (2, 1):
            nb = np.ones((ny, nx), bool)  # outside the domain counts as blocked
            out_of = np.ones((ny, nx), bool)
            a = [slice(None)] * 2
            b = [slice(None)] * 2
            a[ax], b[ax] = (slice(d, None), slice(None, -d)) if step < 0 else (slice(None, -d), slice(d, None))
            nb[tuple(a)] = solid[tuple(b)]
            out_of[tuple(a)] = False
            blocked = nb | out_of
            code[blocked] = np.where(out_of[blocked] & (border == 1), d + 2, d)
        out |= code << (8 + 3 * k)
    return out


class GpuBackend:
    name = "GPU"

    def __init__(self, s, allow_software=False):
        import wgpu

        if len(s.cells.table):
            raise RuntimeError("slanted walls are calculated on the processor ('smooth_walls: false' in the file allows the graphics card, with stair steps)")
        self.s, self.w = s, wgpu
        adapter = wgpu.gpu.request_adapter_sync(power_preference="high-performance")
        if adapter is None:
            raise RuntimeError("no graphics adapter found")
        info = adapter.info
        if str(info.get("adapter_type", "")).upper() == "CPU" and not allow_software:
            raise RuntimeError("only a software renderer is available")
        self.device_name = info.get("device") or "GPU"
        n, nf = s.nx * s.ny, (s.nx + 1) * (s.ny + 1)
        need = 7 * nf * 4
        lim = adapter.limits
        if need > lim["max-storage-buffer-binding-size"]:
            raise RuntimeError("the field is too large for this graphics adapter")
        self.dev = d = adapter.request_device_sync(required_limits={
            "max-storage-buffer-binding-size": max(need, 1 << 27), "max-buffer-size": max(need, 1 << 28)}
            if lim["max-storage-buffer-binding-size"] >= (1 << 27) else {})
        U = wgpu.BufferUsage
        st = U.STORAGE | U.COPY_DST | U.COPY_SRC

        def buf(size, usage=st):
            return d.create_buffer(size=max(int(size), 16), usage=usage)

        self.bU, self.bSave, self.bF = buf(20 * n), buf(20 * n), buf(need)
        self.bM, self.bD = buf(4 * n), buf(4 * n)
        self.nsrc = max(len(s.sources), 1)
        self.bS = buf(20 * self.nsrc * MAX_BATCH)
        self.max_probes = 64
        self.bProbe, self.bOut = buf(4 * self.max_probes), buf(20 * self.max_probes * MAX_BATCH)
        self.bMax = buf(4)
        self.bP = buf(SLOT * 2 * MAX_BATCH, U.UNIFORM | U.COPY_DST)
        code = resources.files(__package__).joinpath("solver.wgsl").read_text(encoding="utf-8")
        mod = d.create_shader_module(code=code)
        C = wgpu.ShaderStage.COMPUTE
        ro, rw = wgpu.BufferBindingType.read_only_storage, wgpu.BufferBindingType.storage
        kinds = [None, rw, rw, ro, ro, ro, ro, rw, rw]
        layout = d.create_bind_group_layout(entries=[
            {"binding": i, "visibility": C, "buffer": {"type": k} if k else
             {"type": wgpu.BufferBindingType.uniform, "has_dynamic_offset": True, "min_binding_size": PARAMS}} for i, k in enumerate(kinds)])
        pl = d.create_pipeline_layout(bind_group_layouts=[layout])
        self.pipe = {e: d.create_compute_pipeline(layout=pl, compute={"module": mod, "entry_point": e}) for e in ("flux", "update", "sample", "prepare", "viscosity", "spread")}
        bufs = [None, self.bU, self.bF, self.bM, self.bS, self.bD, self.bProbe, self.bOut, self.bMax]
        self.group = d.create_bind_group(layout=layout, entries=[
            {"binding": i, "resource": {"buffer": b, "offset": 0, "size": b.size} if b else {"buffer": self.bP, "offset": 0, "size": PARAMS}}
            for i, b in enumerate(bufs)])
        self.set_mask()
        rate = s.damping_rate if s.damping_rate is not None else np.zeros((s.ny, s.nx))
        d.queue.write_buffer(self.bD, 0, rate.astype(np.float32).tobytes())
        self.flip, self.count = False, 0
        self.speed = s.c0

    @property
    def device(self):
        return f"GPU, {self.device_name}"

    def set_mask(self):
        self.dev.queue.write_buffer(self.bM, 0, wall_codes(self.s.mask, self.s.bc).tobytes())

    def upload(self, U):
        self.dev.queue.write_buffer(self.bU, 0, np.asarray(U, np.float32).tobytes())

    def download(self):
        s = self.s
        return np.frombuffer(self.dev.queue.read_buffer(self.bU), np.float32).reshape(5, s.ny, s.nx)

    def _copy(self, a, b):
        e = self.dev.create_command_encoder()
        e.copy_buffer_to_buffer(a, 0, b, 0, a.size)
        self.dev.queue.submit([e.finish()])

    def save(self):
        self._copy(self.bU, self.bSave)
        self.saved_flip = self.flip, self.count

    def restore(self):
        self._copy(self.bSave, self.bU)
        self.flip, self.count = self.saved_flip

    def advance(self, dt, sources, probes, damping):
        s, q = self.s, self.dev.queue
        n, np_ = len(sources), min(len(probes), self.max_probes)
        assert n <= MAX_BATCH
        if len(s.sources):
            q.write_buffer(self.bS, 0, np.asarray(sources, np.float32).tobytes())
        if np_:
            q.write_buffer(self.bProbe, 0, np.array([j * s.nx + i for i, j in probes[:np_]], np.uint32).tobytes())
        q.write_buffer(self.bMax, 0, bytes(4))
        par = bytearray(SLOT * 2 * n)
        every = max(1, min(EVERY, int(0.08 * s.dx**2 * s.rho0 / max(s.mu * dt, 1e-30))))
        walls = 0 if s.slip else 256
        for side, bc in enumerate(s.bc):
            walls |= (0 if bc == OPEN else 1 if bc == AXIS or s.slip else 2) << (2 * side)
        fl = (1 if s.axisymmetric else 0) | (8 if s.bc[2] == AXIS else 0) | (16 if s.gas.two else 0) | (32 if s.les > 0 else 0)
        for k in range(n):
            for h, dr in enumerate((1, 0) if self.flip else (0, 1)):
                struct.pack_into("<iiiI4fIIII4f", par, SLOT * (2 * k + h), s.nx, s.ny, dr, fl | (4 if h == 1 and damping is not None else 0), dt / s.dx, s.dx, s.y0, dt,
                                 k, np_, self.nsrc, walls, *s.wind, every * dt / s.dx**2, s.les)
                par[SLOT * (2 * k + h) + 64:SLOT * (2 * k + h) + PARAMS] = s.gas.table.tobytes()
            self.flip = not self.flip
        q.write_buffer(self.bP, 0, bytes(par))
        e = self.dev.create_command_encoder()
        c = e.begin_compute_pass()
        gx, gy = (s.nx + 8) // 8, (s.ny + 8) // 8
        for k in range(n):
            for h in range(2):
                c.set_bind_group(0, self.group, [SLOT * (2 * k + h)])
                c.set_pipeline(self.pipe["flux"])
                c.dispatch_workgroups(gx, gy)
                c.set_pipeline(self.pipe["update"])
                c.dispatch_workgroups(gx, gy)
            self.count += 1
            if s.mu > 0 and self.count % every == 0:
                for e_ in ("prepare", "viscosity", "spread"):
                    c.set_pipeline(self.pipe[e_])
                    c.dispatch_workgroups(gx, gy)
            if np_:
                c.set_pipeline(self.pipe["sample"])
                c.dispatch_workgroups((np_ + 15) // 16)
        c.end()
        q.submit([e.finish()])
        self.speed = float(np.frombuffer(q.read_buffer(self.bMax), np.float32)[0])
        if not np_:
            return np.zeros((n, 0, 5))
        return np.frombuffer(q.read_buffer(self.bOut, size=20 * np_ * n), np.float32).reshape(n, np_, 5).astype(float)
