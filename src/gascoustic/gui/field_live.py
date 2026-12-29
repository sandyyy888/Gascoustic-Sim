"""A 2D field in the GUI: marches in slow motion, streams pictures and probe recordings, takes drawn
walls and pressure pulses, and makes the recordings audible."""
from __future__ import annotations

import json
import math
import time

import numba as nb
import numpy as np

from ..audio.signal import write_wav
from ..field2d.cli import resample_uniform
from ..field2d.picture import auto_range, to_index
from ..field2d.sim import PROBE_QUANTITIES, VIEWS, FieldSim
from ..units import ConfigError

FRAME = 1 / 24  # wall time between pictures
CHUNK = 0.006  # seconds of work between two deliveries of fresh probe data to the graphs
SHOWN = 0.025  # the graphs show at most this much of the recording
GRAPH_RATE = 200_000.0  # samples per simulated second in the graphs
UNIT = {"sound": "Pa", "pressure": "Pa", "velocity": "m/s", "velocity_x": "m/s", "velocity_y": "m/s", "temperature": "K", "density": "kg/m³"}


class Record:
    """What one probe has seen since it was placed. When full, the older half is dropped."""

    CAP = 400_000

    def __init__(self):
        self.n = 0
        self.t, self.u = np.zeros(4096), np.zeros((4096, 5))

    def add(self, t, u):
        if self.n + len(t) > len(self.t):
            if len(self.t) >= self.CAP:
                k = self.n // 2
                self.t[: self.n - k], self.u[: self.n - k] = self.t[k:self.n].copy(), self.u[k:self.n].copy()
                self.n -= k
            else:
                self.t, self.u = np.concatenate([self.t, np.zeros_like(self.t)]), np.concatenate([self.u, np.zeros_like(self.u)])
        self.t[self.n:self.n + len(t)], self.u[self.n:self.n + len(t)] = t, u
        self.n += len(t)


def loop_of(x, rate):
    """Make a recording of a few milliseconds listenable: (samples to repeat, how it was done).

    A steady note is continued by repeating whole periods of its last part; anything else is played
    from beginning to end, about once a second."""
    x = np.asarray(x, float) - np.mean(x)
    n = len(x)
    if n < rate * 1e-3 or np.abs(x).max() < 1e-9:
        return None, ""
    tail = x[-min(n, int(0.08 * rate)):]
    m = len(tail)
    w = m // 2
    F = np.fft.rfft(tail, 2 * m)
    ac = np.fft.irfft(np.abs(F) ** 2)[:w]
    e = np.concatenate([[0.0], np.cumsum(tail**2)])
    norm = e[m - np.arange(w)] + e[m] - e[np.arange(w)]
    r = 2 * ac / np.maximum(norm, 1e-30)  # 1 where the signal repeats exactly
    neg = np.nonzero(r < 0)[0]
    if len(neg) and neg[0] + 2 < w:
        k = neg[0] + int(np.argmax(r[neg[0]:]))
        if r[k] > 0.8:
            peaks = [i for i in range(neg[0] + 1, w - 1) if r[i] >= r[i - 1] and r[i] > r[i + 1] and r[i] > 0.93 * r[k]]
            i = peaks[0] if peaks else k
            d = r[i - 1] - 2 * r[i] + r[i + 1] if 0 < i < w - 1 else 0.0
            period = i + (0.5 * (r[i - 1] - r[i + 1]) / d if d else 0.0)
            fade = int(min(0.25 * period, 0.002 * rate)) + 1
            many = max(1, int((0.5 * m) / period))
            N = int(round(many * period))
            if N + fade < n:
                y = x[-N:].copy()
                q = np.linspace(0, 1, fade)
                y[-fade:] = y[-fade:] * (1 - q) + x[-N - fade:-N] * q
                return y, f"steady note of {rate / period:.0f} Hz, repeated"
    f = min(int(0.001 * rate), n // 4)
    y = x.copy()
    y[-f:] *= np.linspace(1, 0, f)
    return np.concatenate([y, np.zeros(max(int(0.9 * rate) - n, int(0.2 * rate)))]), f"all {n / rate * 1e3:.1f} ms, about once a second"


class FieldLive:
    def __init__(self, project, live):
        from .._jit import FIRST_RUN
        from .live import Live

        if FIRST_RUN and not getattr(Live, "_compiled2d", False):
            live.send({"type": "busy", "text": "First start: compiling the 2D solver for this computer (up to a minute, only once)"})
        nb.set_num_threads(max(1, nb.config.NUMBA_NUM_THREADS - 1))  # one core stays free for the browser
        self.sim = FieldSim(project.raw)
        self.rec = {p["id"]: Record() for p in self.sim.probes}
        self.chunk = 4
        self.advance()  # compiles
        Live._compiled2d = True
        self.speed = [0.0, 1e-9]
        self.restart(live)
        first = next((p["id"] for p in self.sim.probes if p["quantity"] in ("sound", "pressure")), None)
        live.listen = ("probe", first) if first else ("mic", 0)
        self.stroke = None

    def close(self):
        self.sim = None

    # --- running --------------------------------------------------------------------------------
    def restart(self, live=None):
        self.sim.reset()
        self.rec = {p["id"]: Record() for p in self.sim.probes}
        self.limit = self.sim.duration or math.inf
        self.range = None
        self.loop, self.loop_note, self.pos = None, "", 0
        self.t0, self.sent = None, 0.0
        self.next_loop = 0.0
        self.sent_n = 0  # samples of the graphs' uniform time grid already streamed
        if live is not None:
            live.gen += 1

    def advance(self):
        s = self.sim
        n = self.chunk
        if self_limit := getattr(self, "limit", None):
            left = (self_limit - s.t) / s.dt_limit()
            n = max(1, min(n, math.ceil(left))) if math.isfinite(left) else n
        t, u = s.advance(steps=n, batch=32)
        for k, p in enumerate(s.probes):
            self.rec[p["id"]].add(t, u[:, k])

    def step(self, live):
        """Simulate for one picture's worth of wall time, then show the result."""
        start, sim0 = time.perf_counter(), self.sim.t
        while True:
            a = time.perf_counter()
            self.advance()
            self.stream(live)
            b = time.perf_counter()
            self.chunk = int(min(max(self.chunk * min(max(CHUNK / max(b - a, 1e-6), 0.5), 2.0), 1), 64))
            if b - start > 0.85 * FRAME or self.sim.t >= self.limit:
                break
        self.speed = [0.9 * self.speed[0] + self.sim.t - sim0, 0.9 * self.speed[1] + b - start]
        self.frame(live)
        self.sound(live)
        if self.sim.t >= self.limit:  # the planned time is over: stop using the processor
            self.limit = math.inf
            live.do_pause(True)
            live.send({"type": "hint", "text": f"The planned {self.sim.t * 1e3:.3g} ms are done. Continue runs on; Restart begins again."})

    def idle(self, live):
        """While paused the picture can still change (walls, views) and the recording stays audible."""
        self.sound(live)
        time.sleep(0.02)

    # --- pictures, strips, numbers ------------------------------------------------------------------
    def series(self, p, last=None):
        r = self.rec[p["id"]]
        a = 0 if last is None or r.n == 0 else int(np.searchsorted(r.t[: r.n], r.t[r.n - 1] - last))
        return r.t[a:r.n], self.sim.probe_series(r.u[a:r.n, None], 0, p["quantity"])

    def frame(self, live):
        s = self.sim
        a, (div, unit, title) = s.image()
        self.range = auto_range(a, div, self.range, s.view)
        idx = to_index(a, *self.range)
        k = max(1, math.ceil(math.sqrt(idx.size / 900_000)))
        idx = idx[::k, ::k]
        raw = idx.tobytes()
        head = {"w": idx.shape[1], "h": idx.shape[0], "view": s.view, "unit": unit, "title": title, "lo": self.range[0], "hi": self.range[1],
                "t": s.t, "slow": self.speed[1] / max(self.speed[0], 1e-30)}
        from .live import MSG_FIELD, packed

        live.send(packed(MSG_FIELD, head, np.frombuffer(raw + bytes(-len(raw) % 4), np.uint8)))

    def stream(self, live, again=False):
        """New samples of every probe for the graphs, on a uniform time grid. After a change of the
        probes (`again`) the visible part of the recording is sent once more."""
        from .live import MSG_STREAM, packed

        s = self.sim
        end = int(s.t * GRAPH_RATE)
        if again:
            live.gen += 1
            self.sent_n = max(0, end - int(SHOWN * GRAPH_RATE))
        n = end - self.sent_n
        if n < 1:
            return
        grid = (self.sent_n + 1 + np.arange(n)) / GRAPH_RATE
        parts, raw = [], np.zeros(n)
        for p in s.probes:
            r = self.rec[p["id"]]
            if r.n < 2:
                y = np.full(n, np.nan)
            else:
                a = max(int(np.searchsorted(r.t[: r.n], grid[0])) - 1, 0)
                y = np.interp(grid, r.t[a:r.n], s.probe_series(r.u[a:r.n, None], 0, p["quantity"]), left=np.nan)
            parts.append(y.astype("<f4"))
            if live.listen == ("probe", p["id"]):
                raw = np.nan_to_num(y)
        live.send(packed(MSG_STREAM, {"na": 0, "n": n, "rate": GRAPH_RATE, "gen": live.gen, "t": s.t, "field": 1, "ids": [p["id"] for p in s.probes], "np": len(parts)},
                         raw.astype("<f4"), *parts))
        self.sent_n = end

    def sound(self, live):
        from .live import AUDIO_RATE, MSG_AUDIO, packed

        now = time.monotonic()
        p = next((q for q in self.sim.probes if live.listen == ("probe", q["id"])), None)
        if now >= self.next_loop:
            self.next_loop = now + 1.0
            if p is not None:
                t, y = self.series(p)
                if len(t) > 16 and t[-1] - t[0] > 1e-3:
                    x = resample_uniform(t, y, AUDIO_RATE)
                    loop, note = loop_of(x, AUDIO_RATE)
                    if loop is not None:
                        self.loop = loop / np.abs(loop).max()
                    if note != self.loop_note:
                        self.loop_note = note
                        live.send({"type": "field", "sound": note})
            else:
                self.loop = None
        if self.t0 is None:
            self.t0, self.sent = now, 0.0
        if self.sent < now - self.t0 - 0.5:
            self.t0, self.sent = now, 0.0
        while self.loop is not None and self.sent - (now - self.t0) < live.lead:
            n = 960
            y = np.take(self.loop, np.arange(self.pos, self.pos + n), mode="wrap") * 0.45
            self.pos = (self.pos + n) % len(self.loop)
            self.sent += n / AUDIO_RATE
            live.send(packed(MSG_AUDIO, {"n": n}, y.astype("<f4")))

    # --- describing it to the browser -----------------------------------------------------------------
    def announce(self, live, project, text):
        s = self.sim
        names = {"pressure": "Pressure", "velocity": "Speed", "mach": "Mach", "vorticity": "Rotation", "schlieren": "Schlieren", "temperature": "Temperature", "dye": "Source gas"}
        live.send({"type": "project", "name": project.name, "description": project.description, "kind": "field", "text": text, "source": live.source,
                   "meta": {}, "notes": [], "score": [], "mics": [], "gases": [], "quantities": list(PROBE_QUANTITIES), "listen": list(live.listen),
                   "rate": 0, "detail": "auto", "window": SHOWN * 1e3,
                   "field": {"x": [s.x0, s.x0 + s.nx * s.dx], "y": [s.y0, s.y0 + s.ny * s.dx], "cell": s.dx, "nx": s.nx, "ny": s.ny,
                             "axisymmetric": s.axisymmetric, "device": s.backend.device, "note": s.backend_note, "view": s.view,
                             "views": [{"id": k, "label": names[k], "title": VIEWS[k][2]} for k in VIEWS], "p0": s.p0, "T0": s.T0,
                             "strokes": len(s.strokes)}})
        self.probes_changed(live, save=False)
        live._controls()
        self.frame(live)
        live.send({"type": "ready"})

    def controls(self):
        out = []
        for i, q in enumerate(self.sim.sources):
            out.append({"name": f"source{i}.strength", "label": f"{q['label']}, strength", "lo": 0, "hi": 2, "step": 0.01, "unit": "%", "scale": 1.0,
                        "value": q["signal"].gain, "group": "main"})
            if q["signal"].kind in ("sine", "train", "noise"):
                f = q["signal"].f
                out.append({"name": f"source{i}.frequency", "label": f"{q['label']}, frequency", "lo": round(f / 5, 1), "hi": round(f * 5, 1), "step": round(f / 100, 2),
                            "unit": "Hz", "scale": 1.0, "value": f, "group": "main"})
        return out

    def set(self, name, value):
        where, what = name.split(".")
        g = self.sim.sources[int(where[6:])]["signal"]
        if what == "strength":
            g.gain = min(max(value, 0.0), 4.0)
        else:
            g.f = max(value, 1.0)

    # --- probes ---------------------------------------------------------------------------------------
    def probes_changed(self, live, save=True):
        s = self.sim
        live.send({"type": "probes", "items": [{"id": p["id"], "x": p["x"], "y": p["y"], "quantity": p["quantity"], "label": p["label"], "unit": UNIT[p["quantity"]]}
                                               for p in s.probes]})
        if save:
            live.save("probes", [f"{{id: {json.dumps(p['id'])}, at: [{p['x'] * 1e3:.2f} mm, {p['y'] * 1e3:.2f} mm], quantity: {p['quantity']}, "
                                 f"label: {json.dumps(p['label'], ensure_ascii=False)}}}" for p in s.probes])
        self.stream(live, again=True)
        if save:
            self.frame(live)

    def _label(self, x, y):
        return f"{x * 1e3:.0f}, {y * 1e3:.0f} mm"

    def probe_add(self, live, quantity, x, y):
        if len(self.sim.probes) >= 32:
            raise ConfigError("that is enough probes; remove one first")
        id = self.sim.add_probe(x, y, None, self._label(x, y), quantity)
        self.rec[id] = Record()
        self.probes_changed(live)
        if live.listen[0] != "probe":
            live.do_listen("probe", id)

    def probe_move(self, live, id, x, y):
        p = next(q for q in self.sim.probes if q["id"] == id)
        i, j = self.sim.cell_of(x, y)
        if self.sim.mask[j, i] == 1:
            self.probes_changed(live, save=False)  # puts the marker back
            raise ConfigError("there is a wall at that place, so the probe stays where it was")
        if p["label"] == self._label(p["x"], p["y"]):
            p["label"] = self._label(x, y)
        p.update(x=x, y=y, cell=(i, j))
        self.rec[id] = Record()
        self.probes_changed(live)

    def probe_remove(self, live, id):
        self.sim.probes = [p for p in self.sim.probes if p["id"] != id]
        self.rec.pop(id, None)
        if live.listen == ("probe", id):
            self.loop = None
            live.do_listen("probe", self.sim.probes[0]["id"]) if self.sim.probes else live.do_listen("mic", 0)
        self.probes_changed(live)

    def probe_quantity(self, live, id, quantity):
        if quantity not in PROBE_QUANTITIES:
            raise ConfigError(f"unknown quantity '{quantity}'")
        next(p for p in self.sim.probes if p["id"] == id)["quantity"] = quantity
        self.next_loop = 0.0
        self.probes_changed(live)

    # --- tools: views, walls, pulses --------------------------------------------------------------------
    def command(self, live, op, **kw):
        getattr(self, "op_" + op)(live, **kw)

    def op_view(self, live, value):
        if value in VIEWS:
            self.sim.view, self.range = value, None
            self.frame(live)

    def op_wall(self, live, points, width, solid, begin=False):
        pts = [[float(a), float(b)] for a, b in points][:2000]
        width = min(max(float(width), self.sim.dx), 0.5 * (self.sim.y[-1] - self.sim.y[0]))
        if begin or self.stroke is None:
            self.stroke = ([], width, bool(solid))
        old = self.stroke[0][-1:]
        for p in pts:  # keep only points that change the line
            if not self.stroke[0] or math.dist(p, self.stroke[0][-1]) > max(0.25 * width, self.sim.dx):
                self.stroke[0].append(p)
        self.sim.edit_walls(old + pts, width, bool(solid))
        if live.paused:
            self.frame(live)

    def op_wall_end(self, live):
        if self.stroke and self.stroke[0]:
            self.sim.strokes.append(self.stroke)
            self._save_strokes(live)
        self.stroke = None

    def op_undo(self, live):
        if self.sim.strokes:
            self.sim.set_strokes(self.sim.strokes[:-1])
            self._save_strokes(live)
            self.frame(live)

    def _save_strokes(self, live):
        live.save("strokes", [f"{{width: {w * 1e3:.2f} mm, {'' if solid else 'gas: true, '}points: ["
                              + ", ".join(f"[{x * 1e3:.2f} mm, {y * 1e3:.2f} mm]" for x, y in pts) + "]}" for pts, w, solid in self.sim.strokes])
        live.send({"type": "field", "strokes": len(self.sim.strokes)})

    def op_pulse(self, live, x, y, overpressure=1000.0):
        s = self.sim
        self.sim.add_pulse(float(x), float(y), min(max(float(overpressure), -0.8 * s.p0), 50 * s.p0), max(4 * s.dx, 0.02 * (s.ny * s.dx + s.nx * s.dx)))
        if s.duration and self.limit < math.inf:
            self.limit = max(self.limit, s.t + s.duration)  # leave time to watch it
        self.frame(live)

    def op_save(self, live):
        """The recordings so far as WAV and CSV files."""
        from .jobs import RenderJob

        d, url = RenderJob.new_folder()
        files, cols, names = [], [], ["time_s"]
        whole = [p for p in self.sim.probes if self.rec[p["id"]].n > 1]
        if not whole:
            raise ConfigError("nothing has been recorded yet; let the simulation run first")
        t = max((self.rec[p["id"]] for p in whole), key=lambda r: r.n)
        t = t.t[: t.n]
        for p in whole:
            a, y = self.series(p)
            cols.append(np.interp(t, a, y, left=np.nan))
            names.append(f"{p['label'].replace(',', '')} {p['quantity']} [{UNIT[p['quantity']]}]")
            if p["quantity"] in ("sound", "pressure") and a[-1] - a[0] > 1e-3:
                write_wav(d / f"{p['id']}.wav", resample_uniform(a, y - y.mean(), 48000), 48000)
                files.append({"name": f"{p['id']}.wav", "label": f"{p['label']} ({(a[-1] - a[0]) * 1e3:.1f} ms)", "url": f"{url}/{p['id']}.wav"})
                loop, note = loop_of(resample_uniform(a, y, 48000), 48000)
                if loop is not None:
                    write_wav(d / f"{p['id']}_repeated.wav", np.tile(loop, max(1, math.ceil(5 * 48000 / len(loop)))), 48000)
                    files.append({"name": f"{p['id']}_repeated.wav", "label": f"{p['label']}, 5 s ({note})", "url": f"{url}/{p['id']}_repeated.wav"})
        k = max(1, len(t) // 200000)
        np.savetxt(d / "probes.csv", np.column_stack([t, *cols])[::k], delimiter=",", header=",".join(names), comments="", fmt="%.7g", encoding="utf-8")
        files.append({"name": "probes.csv", "label": "All probes as a table", "url": f"{url}/probes.csv"})
        live.send({"type": "job", "state": "done", "what": "render", "files": files})
