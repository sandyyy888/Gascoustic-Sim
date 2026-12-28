"""The simulation thread behind the GUI: runs a session in real time, streams sound, and takes
stroboscopic captures of complete cycles for the slow-motion view."""
from __future__ import annotations

import json
import math
import queue
import struct
import threading
import time
import traceback

import numpy as np

from ..audio.signal import Resampler, spl, spl_a
from ..config import ConfigError, Project, load, parse_text, preset_names, probe_line, read_text, replace_block
from ..net import layout as L
from ..net.simulation import SimulationError
from ..session import UNITS, Session
from .arrange import arrange

AUDIO_RATE = 48000
RATES = (12000, 14000, 16000, 18000, 20000, 22000, 24000, 26000, 28000, 32000, 36000, 40000, 44000, 48000, 64000, 96000)
MSG_AUDIO, MSG_CAPTURE, MSG_SPECTRUM, MSG_FIELD = 1, 2, 3, 4
SPEC_F = np.geomspace(20, 16000, 261)


def packed(kind, header: dict, *arrays):
    """Binary message: type, header length, JSON header, then raw little-endian arrays."""
    h = json.dumps(header).encode()
    h += b" " * (-(len(h) + 8) % 8)  # keep the arrays 8-byte aligned
    return struct.pack("<II", kind, len(h)) + h + b"".join(np.ascontiguousarray(a).tobytes() for a in arrays)


def spectrum_message(x, fs, pad=0):
    """Level against frequency on a logarithmic grid, plus the overall levels."""
    x = x - x.mean()
    w = np.hanning(x.size)
    n = max(x.size, pad)
    X = np.abs(np.fft.rfft(x * w, n)) * 2 / w.sum() / math.sqrt(2)
    f = np.fft.rfftfreq(n, 1 / fs)
    i = np.clip(np.searchsorted(f, SPEC_F), 0, len(X) - 1)
    out = np.array([X[a:max(b, a + 1)].max() for a, b in zip(i[:-1], i[1:])])
    db = 20 * np.log10(np.maximum(out, 1e-9) / 2e-5)
    db[SPEC_F[:-1] > fs / 2] = -200
    return packed(MSG_SPECTRUM, {"n": int(db.size), "f0": 20.0, "f1": 16000.0, "spl": float(spl(x)), "dba": float(spl_a(x, fs)),
                                 "peak": float(np.abs(x).max())}, db.astype("<f4"))


class AutoLevel:
    """Slow automatic gain: quiet probes and loud exhausts both end up at a comfortable level, while
    changes within a few seconds (throttle, notes) stay audible."""

    def __init__(self):
        self.env = 0.0

    def __call__(self, x):
        peak = float(np.abs(x).max()) if x.size else 0.0
        self.env = max(peak, self.env * math.exp(-x.size / AUDIO_RATE / 5.0), 1e-3)
        return np.tanh(x / self.env * 0.6)


class Live(threading.Thread):
    def __init__(self, send):
        super().__init__(daemon=True, name="simulation")
        self.send = send  # callable(bytes | dict), thread-safe
        self.q: queue.Queue = queue.Queue()
        self.session: Session | None = None
        self.field = None
        self.project: Project | None = None
        self.text = ""
        self.source = None
        self.paused = False
        self.detail = "auto"
        self.window = 0.020
        self.listen = ("mic", 0)
        self.lead = 0.22
        self.quit = False
        self.job = None
        self.last_capture = None
        self.clients = 0

    # --- commands from the browser --------------------------------------------------------------
    def post(self, cmd: dict):
        self.q.put(cmd)

    def run(self):
        while not self.quit:
            try:
                self._commands()
                if self.field is not None:
                    if not self.clients:
                        time.sleep(0.03)
                    elif self.paused:
                        self.field.idle(self)
                    else:
                        self.field.step(self)
                    continue
                if self.session is None or self.paused or not self.clients:
                    self.t0 = None
                    time.sleep(0.03)
                    continue
                self._tick()
            except SimulationError as e:
                self.paused = True
                self.send({"type": "error", "text": str(e) + " The simulation is paused; press Restart."})
                self.send({"type": "paused", "value": True})
            except Exception as e:  # keep the thread alive, tell the user
                traceback.print_exc()
                self.paused = True
                self.send({"type": "error", "text": f"Unexpected problem: {e}. Details are in the terminal."})
                self.send({"type": "paused", "value": True})

    def _commands(self):
        while True:
            try:
                c = self.q.get_nowait()
            except queue.Empty:
                return
            try:
                getattr(self, "do_" + c.pop("cmd"))(**c)
            except (ConfigError, ValueError) as e:
                self.send({"type": "error", "text": str(e)})

    def do_hello(self):
        self.send({"type": "presets", "items": self._presets()})
        if self.project is not None:
            self._announce()
            self.send({"type": "paused", "value": self.paused})
            if self.field is None and self.last_capture:  # a page opened during a pause is not left empty
                self.send(self.last_capture)

    def _presets(self):
        out = []
        for n in preset_names():
            p = getattr(self, "_preset_cache", {}).get(n)
            if p is None:
                text, _ = read_text(n)
                name = next((ln[5:].strip().strip("\"'") for ln in text.splitlines() if ln.startswith("name:")), n)
                kind = "engine" if "\nengine:" in text else "field" if "\nfield:" in text else "other"
                p = {"id": n, "name": name, "kind": kind}
                self.__dict__.setdefault("_preset_cache", {})[n] = p
            out.append(p)
        return out

    def do_load(self, source):
        text, stem = read_text(source)
        self._open(text, stem, source)

    def do_apply(self, text):
        self._open(text, getattr(self.project, "name", "untitled"), self.source)

    def do_restart(self):
        if self.field is not None:
            self.field.restart()
            self.do_pause(False)
            self._controls()
        else:
            self._open(self.text, "untitled", self.source)

    def _open(self, text, stem, source):
        project = parse_text(text, stem)  # raises ConfigError before anything is torn down
        self.send({"type": "busy", "text": f"Preparing {project.name}"})
        if project.kind == "field":
            from .field_live import FieldLive

            self.field, self.session = FieldLive(project, self), None
        else:
            self.project = project
            self._build(project)
            if self.field is not None:
                self.field.close()
            self.field = None
            if self.listen[0] == "probe" and self.listen[1] not in {p["id"] for p in project.net.probes}:
                self.listen = ("mic", 0)
            if self.listen[0] == "mic" and not (isinstance(self.listen[1], int) and self.listen[1] < len(self.session.mics)):
                self.listen = ("mic", 0)
        self.project, self.text, self.source = project, text, source
        self.do_pause(False)
        self._announce()

    def save(self, key, lines):
        """Keep the description complete: what is placed by hand is written into it."""
        self.text = replace_block(self.text, key, lines)
        self.send({"type": "text", "text": self.text})

    def _build(self, project, rate=None):
        from .._jit import FIRST_RUN

        if FIRST_RUN and not getattr(Live, "_compiled", False):
            self.send({"type": "busy", "text": "First start: compiling the solver for this computer (up to a minute, only once)"})
        if rate is None:
            rate = self._pick_rate(project)
        self.session = Session(project, rate)
        Live._compiled = True
        self.send({"type": "busy", "text": "Warming up"})
        self.session.warm_up()
        self._reset_stream()

    def _pick_rate(self, project):
        """Finest grid this computer can run in real time with some headroom."""
        if self.detail != "auto":
            return float(self.detail)
        s = Session(project, 24000.0)
        s.sim.run(frames=8)
        s.run(0.12)
        t = time.perf_counter()
        s.run(0.12)
        cost = (time.perf_counter() - t) / 0.12  # seconds of work per simulated second at 24 kHz
        Live._compiled = True
        want = 24000 * math.sqrt(0.70 / max(cost, 1e-3))  # work grows with the square of the rate
        best = [r for r in RATES if r <= want and r <= 48000]
        return float(best[-1] if best else RATES[0])

    def _reset_stream(self):
        self.resample = Resampler(self.session.rate, AUDIO_RATE)
        self.level = AutoLevel()
        self.t0 = None
        self.sent = 0.0
        self.work = [0.0, 1e-9]
        self.recent = np.zeros(0)
        self.last_capture = None
        self.next_capture = self.next_status = self.next_spectrum = 0.0
        self.slow_since = None

    def do_set(self, name, value):
        if self.field is not None:
            self.field.set(name, float(value))
        elif self.session:
            self.session.sim.set(name, float(value))

    def do_mode(self, value):
        if not self.session or not len(self.session.sim.model.cyl_i):
            return
        m = self.session.sim.model
        free = value == "free"
        m.crank[L.X_MODE] = 1 if free else 0
        m.ctrl[L.U_STARTER] = 1.0 if free else 0.0
        if not free:
            m.ctrl[L.U_RPM] = max(self.session.sim.rpm, 600.0)
        self._controls()

    def do_pause(self, value):
        self.paused = bool(value)
        self.send({"type": "paused", "value": self.paused})

    def do_listen(self, kind, id):
        self.listen = (kind, id)
        self.level = AutoLevel()
        self.recent = np.zeros(0)
        self.send({"type": "listen", "kind": kind, "id": id})

    def do_window(self, ms):
        self.window = min(max(float(ms), 1.0), 400.0) / 1000

    def do_detail(self, rate):
        self.detail = rate if rate == "auto" else float(rate)
        if self.session:
            self.send({"type": "busy", "text": "Changing the level of detail"})
            keep = self._control_values()
            self.project = parse_text(self.text, self.project.name)
            self._build(self.project)
            for k, v in keep.items():
                self.session.sim.set(k, v)
            self._announce()

    def _control_values(self):
        return {k: self.session.sim.get(k) for k in self.session.sim.controls}

    def do_probe_add(self, quantity="pressure", pipe=None, x=0.0, y=None, node=None):
        if self.field is not None:
            return self.field.probe_add(self, quantity, float(x), float(y))
        net = self.session.net
        used = {p["id"] for p in net.probes}
        k = 1
        while f"probe{k}" in used:
            k += 1
        label = f"{pipe}, {float(x) * 1e3:.0f} mm" if pipe else node
        if quantity not in UNITS:
            raise ValueError(f"unknown quantity '{quantity}'")
        p = {"id": f"probe{k}", "pipe": pipe, "x": float(x), "node": node, "kind": quantity, "label": label}
        net.locate(p)
        net.probes.append(p)
        self._probes_changed()

    def do_probe_move(self, id, x, pipe=None, y=None):
        if self.field is not None:
            return self.field.probe_move(self, id, float(x), float(y))
        for p in self.session.net.probes:
            if p["id"] == id:
                p["pipe"], p["node"], p["x"] = pipe, None, float(x)
                p["label"] = f"{pipe}, {float(x) * 1e3:.0f} mm"
        self._probes_changed()

    def do_probe_remove(self, id):
        if self.field is not None:
            return self.field.probe_remove(self, id)
        net = self.session.net
        net.probes = [p for p in net.probes if p["id"] != id]
        if self.listen == ("probe", id):
            self.do_listen("mic", 0)
        self._probes_changed()

    def do_probe_quantity(self, id, quantity):
        if self.field is not None:
            return self.field.probe_quantity(self, id, quantity)
        for p in self.session.net.probes:
            if p["id"] == id and quantity in UNITS:
                p["kind"] = quantity
        self._probes_changed()

    def _probes_changed(self):
        self.session.sim.set_probes()
        self.save("probes", [probe_line(p) for p in self.session.net.probes])
        self.send({"type": "probes", "items": self._probe_items()})
        self.next_capture = 0.0

    def _probe_items(self):
        return [{"id": p["id"], "pipe": p["pipe"], "x": p["x"], "node": p["node"], "quantity": p["kind"], "label": p["label"],
                 "unit": UNITS[p["kind"]]} for p in self.session.net.probes]

    def do_note(self, name=None):
        """Play a note (sets the controls it lists); None stops blowing."""
        if not self.session:
            return
        sim = self.session.sim
        if name is None:
            if "blow" in sim.controls:
                sim.set("blow", 0.0)
            return
        for k, v in self.project.notes.get(name, {}).items():
            sim.set(k, v)
        if "blow" in sim.controls and "blow" not in self.project.notes.get(name, {}):
            d = self.session.net.controls["blow"]
            sim.set("blow", d["value"])
        self._controls()

    def do_field(self, **kw):
        if self.field is not None:
            self.field.command(self, **kw)

    # --- offline jobs ------------------------------------------------------------------------------
    def do_render(self, seconds=4.0, rate=48000, rpm_from=None, rpm_to=None):
        from .jobs import RenderJob

        self._start_job(RenderJob(self, self.text, float(seconds), float(rate), rpm_from, rpm_to))

    def do_sweep(self, start, stop, step, rate=24000):
        from .jobs import SweepJob

        self._start_job(SweepJob(self, self.text, float(start), float(stop), float(step), float(rate)))

    def do_cancel(self):
        if self.job:
            self.job.cancel = True

    def _start_job(self, job):
        if self.job and self.job.is_alive():
            raise ValueError("a calculation is already running")
        self.job = job
        self.paused = True  # give the calculation the whole processor
        self.send({"type": "paused", "value": True})
        job.start()

    # --- describing the project to the browser ------------------------------------------------------
    def _announce(self):
        p = self.project
        if self.field is not None:
            self.field.announce(self, p, self.text)
            return
        s, net = self.session, self.session.net
        if p.kind != "engine":
            arrange(net)
        pipes = []
        for q in net.pipes:
            xs = np.linspace(0, q.length, max(q.n, 2) + 1)
            pipes.append({"id": q.id, "a": q.a.node, "b": q.b.node, "length": q.length, "start": q.start, "n": q.n,
                          "d": [round(float(v), 6) for v in q.diameter(xs)], "channels": q.channels, "outline": q.outline,
                          "path": q.path, "group": q.group})
        nodes = [{"id": n, "kind": d["kind"], "pos": d.get("pos"), "size": d.get("size"), "volume": float(d["V"]),
                  "cyl": d.get("cyl"), "rotor": d.get("rotor"), "face": d.get("face"), "crankcase": bool(d.get("crankcase"))}
                 for n, d in net.nodes.items()]
        necks = [{"id": k["id"], "a": k["a"], "b": k["b"], "kind": k["kind"], "area": k["area"],
                  "control": next((c for c, d in net.controls.items() if k["valve"] >= 0 and net.valves[k["valve"]].get("control", -1) == d["slot"]), None)}
                 for k in net.necks]
        meta = {k: v for k, v in net.meta.items() if isinstance(v, (int, float, str, list, dict, tuple))}
        self.send({"type": "project", "name": p.name, "description": p.description, "kind": p.kind, "text": self.text,
                   "source": self.source, "meta": json.loads(json.dumps(meta, default=float)), "pipes": pipes, "nodes": nodes, "necks": necks,
                   "gases": net.fluid.names, "ambient": {"p": net.p, "T": net.T}, "notes": list(p.notes),
                   "score": p.raw.get("score") or [], "mics": [{"id": m.id, "label": m.label} for m in s.mics],
                   "listen": list(self.listen), "cells": int(s.sim.model.S.shape[1]), "hints": net.notes,
                   "rate": s.rate, "detail": self.detail, "window": self.window * 1e3, "quantities": list(UNITS)})
        self.send({"type": "probes", "items": self._probe_items()})
        self._controls()
        self.send({"type": "ready"})

    def _controls(self):
        if self.field is not None:
            self.send({"type": "controls", "items": self.field.controls(), "mode": "dyno"})
            return
        s = self.session
        m = s.sim.model
        items = []

        def add(name, label, lo, hi, step, unit="", group="main", scale=1.0):
            items.append({"name": name, "label": label, "lo": lo, "hi": hi, "step": step, "unit": unit, "scale": scale,
                          "value": s.sim.get(name), "group": group})

        if len(m.cyl_i):
            meta = s.net.meta
            add("rpm", "Engine speed", 500, round(meta["redline"] * 1.02, -2), 10, "rpm")
            add("throttle", "Pedal" if meta["fuel"] == "diesel" else "Throttle", 0, 1, 0.01, "%")
            add("load", "Brake load at 1000 rpm", 0, round(6e3 * meta["displacement"], 1), 0.1, "Nm")
            add("spark", "Ignition shift" if s.sim.get("spark") == 0 or meta["fuel"] != "diesel" else "Injection timing", -30, 45, 0.5, "deg", "more")
            add("lambda", "Air/fuel ratio (lambda)", 0.7, 2.0 if meta["fuel"] == "diesel" else 1.4, 0.01, "", "more")
            for k in ("intake_cam", "exhaust_cam"):
                if k in s.net.controls:
                    d = s.net.controls[k]
                    add(k, d["label"], d["lo"], d["hi"], 1, d["unit"], "more")
            add("limit", "Rev limiter", 1000, round(meta["redline"] * 1.2, -2), 50, "rpm", "more")
            add("ign", "Ignition", 0, 1, 1, "switch", "more")
            add("fuel", "Fuel", 0, 1, 1, "switch", "more")
            add("starter", "Starter", 0, 1, 1, "switch", "more")
        for k, d in s.net.controls.items():
            if k in ("intake_cam", "exhaust_cam"):
                continue
            unit = "switch" if k.startswith(("hole", "tone")) and d["hi"] == 1.0 else d["unit"]
            add(k, d["label"], d["lo"], d["hi"], 1 if unit == "switch" else 0.01, unit, scale=d.get("scale", 1.0))
        self.send({"type": "controls", "items": items, "mode": "free" if len(m.cyl_i) and m.crank[L.X_MODE] > 0.5 else "dyno"})

    # --- real-time loop -----------------------------------------------------------------------------
    def _tick(self):
        s = self.session
        now = time.monotonic()
        if self.t0 is None:
            self.t0, self.sent = now, 0.0
        ahead = self.sent - (now - self.t0)
        if ahead > self.lead:
            time.sleep(min(ahead - self.lead, 0.02))
            return
        if ahead < -0.5:  # too slow for a long time: do not try to catch up
            self.t0, self.sent = now, 0.0
        t = time.perf_counter()
        if now >= self.next_capture:
            block = self._capture()
            self.next_capture = now + 0.6
        else:
            block = s.run(0.02)
        el = time.perf_counter() - t
        secs = len(block.t) / s.rate
        self.work[0] = 0.95 * self.work[0] + el
        self.work[1] = 0.95 * self.work[1] + secs
        self.sent += secs
        x = self._listened(block)
        self.recent = np.concatenate([self.recent, x])[-int(0.35 * s.rate):]
        y = self.level(self.resample(x - (x.mean() if self.listen[0] == "probe" else 0.0))[0])
        self.send(packed(MSG_AUDIO, {"n": int(y.size)}, y.astype("<f4")))
        if now >= self.next_spectrum:
            self.next_spectrum = now + 0.12
            self._spectrum()
        if now >= self.next_status:
            self.next_status = now + 0.25
            self._status()

    def _listened(self, block):
        kind, id = self.listen
        if kind == "probe" and id in block.probes:
            return self.session.probe_signal(block, id)[0]
        if len(self.session.mics) == 0:
            pr = next(iter(block.probes), None)
            return block.probes[pr][:, 0] - self.session.net.p if pr else np.zeros(len(block.t))
        i = id if isinstance(id, int) else next((k for k, m in enumerate(self.session.mics) if m.id == id), 0)
        return block.mics[min(i, len(self.session.mics) - 1)]

    def _capture(self):
        s = self.session
        engine = len(s.sim.model.cyl_i) > 0
        if engine:
            n = int(s.rate * 60 * s.net.meta["nrev"] / max(s.sim.rpm, 60.0))
        else:
            n = int(s.rate * self.window)
        n = min(max(n, 32), int(0.5 * s.rate))
        every = max(1, round(n / 150))
        block = s.capture(n, every)
        cells, nodes = block.snaps
        probes, traces = [], []
        step = max(1, n // 900)
        for p in s.net.probes:
            y, u = s.probe_signal(block, p["id"])
            if p["kind"] == "sound":
                y = y - y.mean()
            probes.append({"id": p["id"], "min": float(y.min()), "max": float(y.max()), "mean": float(y.mean()),
                           "rms": float(np.sqrt(np.mean((y - y.mean()) ** 2)))})
            traces.append(y[::step].astype("<f4"))
        # 16-bit quantised fields keep a capture well below a megabyte
        lo = cells.min(axis=(0, 2)).astype(float)
        hi = np.maximum(cells.max(axis=(0, 2)).astype(float), lo + 1e-6 * (1 + np.abs(lo)))  # gas at rest has no range
        q = ((cells - lo[None, :, None]) / (hi - lo)[None, :, None] * 65535).astype("<u2")
        head = {"engine": engine, "frames": n, "every": every, "rate": s.rate, "snaps": int(cells.shape[0]), "cells": int(cells.shape[2]),
                "nodes": int(nodes.shape[2]), "lo": lo.tolist(), "hi": hi.tolist(), "probes": probes, "trace": len(traces[0]) if traces else 0,
                "step": step, "crank": np.round(block.crank[::every, 0], 2).tolist() if engine else [], "rpm": s.sim.rpm, "t": s.sim.time}
        parts = [q]
        if q.size % 4:
            parts.append(np.zeros(4 - q.size % 4, "<u2"))
        parts += [nodes.astype("<f4"), *traces]
        self.last_capture = packed(MSG_CAPTURE, head, *parts)
        self.send(self.last_capture)
        return block

    def _spectrum(self):
        if self.recent.size >= 1024:
            self.send(spectrum_message(self.recent, self.session.rate))

    def _status(self):
        s = self.session
        speed = self.work[1] / max(self.work[0], 1e-9)
        d = {"type": "status", "speed": speed, "rate": s.rate, "t": s.sim.time, "floors": float(s.sim.model.diag[0]), "engine": None}
        e = s.engine()
        if e:
            d["engine"] = {k: (None if isinstance(v, float) and not math.isfinite(v) else v) for k, v in e.items()}
        self.send(d)
        now = time.monotonic()
        if speed < 1.0:
            self.slow_since = self.slow_since or now
            if self.detail == "auto" and now - self.slow_since > 3.0 and s.rate > RATES[0]:
                lower = [r for r in RATES if r < s.rate][-1]
                keep = self._control_values()
                mode = s.sim.model.crank[L.X_MODE] if len(s.sim.model.cyl_i) else 0
                self.send({"type": "busy", "text": "This computer needs a coarser grid for live sound; adjusting"})
                self.project = parse_text(self.text, self.project.name)
                self._build(self.project, float(lower))
                for k, v in keep.items():
                    self.session.sim.set(k, v)
                if mode:
                    self.session.sim.model.crank[L.X_MODE] = mode
                self._announce()
        else:
            self.slow_since = None


def open_initial(live: Live, source):
    live.post({"cmd": "load", "source": source or "i4_2.0"})


__all__ = ["Live", "load", "open_initial"]
