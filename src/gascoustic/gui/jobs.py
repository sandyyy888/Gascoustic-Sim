"""Longer calculations started from the GUI: high-detail recordings and power curves."""
from __future__ import annotations

import math
import tempfile
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from ..audio.signal import Resampler, spl_a, write_wav
from ..config import parse_text
from ..net import layout as L
from ..session import Block, Session


class Job(threading.Thread):
    def __init__(self, live, text):
        super().__init__(daemon=True)
        self.live, self.text, self.cancel = live, text, False

    def run(self):
        try:
            self.work()
        except Exception as e:
            traceback.print_exc()
            self.live.send({"type": "job", "state": "failed", "text": str(e)})

    def progress(self, f, text):
        self.live.send({"type": "job", "state": "running", "progress": f, "text": text})


class RenderJob(Job):
    """Record the microphones (and all probes) at any level of detail."""

    folder: Path | None = None  # temporary, one per run of the program
    count = 0

    def __init__(self, live, text, seconds, rate, rpm_from, rpm_to):
        super().__init__(live, text)
        self.seconds = min(max(seconds, 0.2), 120.0)
        self.rate = min(max(rate, 12000.0), 192000.0)
        self.a = None if rpm_from in (None, "") else float(rpm_from)
        self.b = None if rpm_to in (None, "") else float(rpm_to)
        self.controls = live._control_values() if live.session else {}

    @classmethod
    def new_folder(cls):
        """A fresh folder for recordings and the address the browser finds it under."""
        if cls.folder is None:
            cls.folder = Path(tempfile.mkdtemp(prefix="gascoustic_"))
        cls.count += 1
        d = cls.folder / f"take_{cls.count}"
        d.mkdir()
        return d, f"/recordings/take_{cls.count}"

    def work(self):
        p = parse_text(self.text)
        s = Session(p, self.rate)
        for k, v in self.controls.items():
            s.sim.set(k, v, now=True)
        engine = len(s.sim.model.cyl_i) > 0
        if engine:
            rpm = self.a or self.controls.get("rpm", 3000.0)
            s.sim.set("rpm", rpm, now=True)
            s.sim.model.crank[0, L.X_OMEGA] = rpm * math.pi / 30
        self.progress(0.0, "Warming up")
        s.warm_up()
        blocks, t = [], 0.0
        while t < self.seconds - 1e-9:
            if self.cancel:
                self.live.send({"type": "job", "state": "cancelled"})
                return
            dt = min(0.05, self.seconds - t)
            if engine and self.a and self.b:
                s.sim.set("rpm", self.a + (self.b - self.a) * (t + dt) / self.seconds)
            blocks.append(s.run(dt))
            t += dt
            self.progress(t / self.seconds, f"{t:.1f} of {self.seconds:g} s")
        b = Block.join(blocks)
        d, url = self.new_folder()
        files = []
        for i, m in enumerate(s.mics):
            write_wav(d / f"{m.id}.wav", Resampler(b.rate, 48000)(b.mics[i]), 48000)
            files.append({"name": f"{m.id}.wav", "label": m.label, "url": f"{url}/{m.id}.wav",
                          "dba": round(spl_a(b.mics[i], b.rate), 1)})
        if p.net.probes:
            cols, names = [b.t], ["time_s"]
            if engine:
                cols += [b.crank[:, 0], b.crank[:, 1]]
                names += ["crank_deg", "rpm"]
            for q in p.net.probes:
                y, u = s.probe_signal(b, q["id"])
                cols.append(y)
                names.append(f"{q['label'].replace(',', '')} {q['kind']}" + (f" [{u}]" if u else ""))
            k = max(1, len(b.t) // 200000)
            np.savetxt(d / "probes.csv", np.column_stack(cols)[::k], delimiter=",", header=",".join(names), comments="", fmt="%.7g", encoding="utf-8")
            files.append({"name": "probes.csv", "label": "All probes as a table", "url": f"{url}/probes.csv"})
        self.live.send({"type": "job", "state": "done", "what": "render", "files": files})


class SweepJob(Job):
    """Torque and power over engine speed, several speeds in parallel."""

    def __init__(self, live, text, start, stop, step, rate):
        super().__init__(live, text)
        self.speeds = np.arange(start, stop + 1e-6, max(step, 50.0))[:60]
        self.rate = rate
        self.controls = live._control_values() if live.session else {}

    def one(self, rpm):
        if self.cancel:
            return None
        s = Session(parse_text(self.text), self.rate)
        for k, v in self.controls.items():
            s.sim.set(k, v, now=True)
        s.sim.set("rpm", rpm, now=True)
        s.sim.model.crank[0, L.X_OMEGA] = rpm * math.pi / 30
        s.sim.model.crank[0, L.X_MODE] = 0
        s.warm_up()
        b = s.run(max(0.2, 240 / rpm))
        e = s.engine()
        return {"rpm": rpm, "torque": e["torque"], "power": e["power"], "ve": e["ve"], "bmep": e["bmep"],
                "dba": spl_a(b.mics[0], s.rate) if len(s.mics) else None}

    def work(self):
        done = 0
        self.live.send({"type": "sweep", "reset": True, "speeds": self.speeds.tolist()})
        with ThreadPoolExecutor(4) as ex:
            for f in as_completed([ex.submit(self.one, r) for r in self.speeds]):
                r = f.result()
                done += 1
                if r:
                    self.live.send({"type": "sweep", "point": r})
                self.progress(done / len(self.speeds), f"{done} of {len(self.speeds)} speeds")
        self.live.send({"type": "job", "state": "cancelled" if self.cancel else "done", "what": "sweep"})
