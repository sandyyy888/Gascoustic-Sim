"""The simulation thread behind the GUI: runs a session in real time and streams every sample of
every probe, together with the sound, in small blocks (200 per second), so that the graphs can show
new data in every picture. Now and then it also captures a complete cycle for the coloured machine view.
"""
from __future__ import annotations

import copy
import json
import math
import os
import queue
import re
import struct
import threading
import time
import traceback
from collections import deque
from pathlib import Path

import numpy as np
import yaml

from ..audio.signal import Resampler
from ..config import ConfigError, Project, _Loader, build_project, load, parse_text, preset_names, read_text, replace_block
from ..net import layout as L
from ..net.simulation import SimulationError
from ..parts.model import Issue, read_value
from ..parts.project import add_probes, bound
from ..parts.text import to_yaml, wizard
from ..session import SI, UNITS, Session

AUDIO_RATE = 48000
RATES = (8000, 10000, 12000, 14000, 16000, 18000, 20000, 22000, 24000, 26000, 28000, 32000, 36000, 40000, 44000, 48000, 64000, 96000)
MSG_AUDIO, MSG_CAPTURE, MSG_FIELD, MSG_STREAM = 1, 2, 4, 5
BUSY = 0.65  # share of the time the simulation may take on this computer; the rest is reserve
BLOCK = 0.005  # simulated seconds per message: 200 fresh sets of data per second
MAP_EVERY = 1.0  # seconds between captures for the machine view
FIGURES = ("rpm", "torque", "power", "ve", "pmax", "bmep", "spark", "bsfc", "misfires", "knock")


def packed(kind, header: dict, *arrays):
    """Binary message: type, header length, JSON header, then raw little-endian arrays."""
    h = json.dumps(header).encode()
    h += b" " * (-(len(h) + 8) % 8)  # keep the arrays 8-byte aligned
    return struct.pack("<II", kind, len(h)) + h + b"".join(np.ascontiguousarray(a).tobytes() for a in arrays)


class Zero:
    """Removes the slowly varying mean of a pressure, so that a stream of short blocks shows sound."""

    def __init__(self):
        self.m = None

    def __call__(self, y, rate):
        new = float(y.mean())
        old = new if self.m is None else self.m
        self.m = old + (1 - math.exp(-y.size / rate / 0.3)) * (new - old)
        return y - np.linspace(old, self.m, y.size)


class AutoLevel:
    """Slow automatic gain: quiet probes and loud exhausts both end up at a comfortable level, while
    changes within a few seconds (throttle, notes) stay audible."""

    def __init__(self):
        self.env = 0.0

    def __call__(self, x):
        peak = float(np.abs(x).max()) if x.size else 0.0
        self.env = max(peak, self.env * math.exp(-x.size / AUDIO_RATE / 5.0), 1e-3)
        return np.tanh(x / self.env * 0.6)


class Beside(threading.Thread):
    """Does the work after the solver in a second thread, in order. The solver only waits when this falls behind."""

    def __init__(self):
        super().__init__(daemon=True)
        self.jobs, self.failed = queue.Queue(maxsize=4), None
        self.start()

    def run(self):
        while True:
            f, a = self.jobs.get()
            try:
                if self.failed is None:
                    f(*a)
            except Exception as e:
                traceback.print_exc()
                self.failed = e
            finally:
                self.jobs.task_done()

    def put(self, f, *a):
        self.check()
        self.jobs.put((f, a))

    def wait(self):
        """Until everything handed over is done."""
        self.jobs.join()
        self.check()

    def check(self):
        if self.failed is not None:
            e, self.failed = self.failed, None
            raise e


class Live(threading.Thread):
    def __init__(self, send):
        super().__init__(daemon=True, name="simulation")
        self.send = send  # callable(bytes | dict), thread-safe
        self.q: queue.Queue = queue.Queue()
        self.session: Session | None = None
        self.field = None
        self.project: Project | None = None
        self.text = ""
        self.raw = None  # the model as a dictionary (None for 2D experiments)
        self.source = self.saved = None
        self.paused = False
        self.detail = "auto"
        self.window = 0.020
        self.listen = ("mic", 0)
        self.lead = 0.22
        self.beside = Beside()
        self.todo = deque()
        self.quit = False
        self.job = None
        self.last_capture = self.cap = None
        self.gen = 0  # changes whenever the signals in the stream change their meaning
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
                while True:
                    self.todo.append(self.q.get_nowait())
            except queue.Empty:
                pass
            if not self.todo:
                return
            c = self.todo.popleft()
            if self.todo and same_target(c, self.todo[0]):
                continue  # a slider on the move: only the newest value counts
            self.beside.wait()  # nothing in flight while something changes
            try:
                name = c.pop("cmd")
                (self.open_file if name == "file" else getattr(self, "do_" + name))(**c)
            except (ConfigError, ValueError) as e:
                self.send({"type": "error", "text": str(e)})

    def do_hello(self):
        self.send({"type": "presets", "items": self._presets()})
        if self.raw is not None or self.field is not None:
            self._announce(model=True)
            self.send({"type": "paused", "value": self.paused})
            if self.field is None and self.last_capture:  # a page opened during a pause is not left empty
                self.send(self.last_capture)

    def _presets(self):
        if not hasattr(self, "_preset_list"):
            out = []
            for n in preset_names():
                text, _ = read_text(n)
                d = yaml.safe_load(text)
                kinds = {p.get("type") for p in (d.get("parts") or {}).values()}
                kind = "engine" if "engine" in d or kinds & {"cylinder", "opposed_cylinder", "rotor"} else "field" if "field" in d else "other"
                out.append({"id": n, "name": str(d.get("name", n)), "kind": kind, "description": " ".join(str(d.get("description") or "").split())})
            self._preset_list = out
        return self._preset_list

    # --- opening and saving ---------------------------------------------------------------------
    @staticmethod
    def folder() -> Path:
        """Where projects are kept."""
        docs = Path.home() / "Documents"
        return Path(os.environ.get("GASCOUSTIC_PROJECTS") or (docs if docs.is_dir() else Path.home()) / "Gascoustic")

    @staticmethod
    def file_of(name) -> Path:
        clean = re.sub(r"[^\w\- .()]+", "_", str(name)).strip(" .") or "untitled"
        return Live.folder() / f"{clean[:80]}.yaml"

    def do_load(self, source):
        """Open an example, or a saved project ("saved:name"). Other files only from the command line."""
        source = str(source)
        if source.startswith("saved:"):
            f = self.file_of(source[6:])
            if not f.is_file():
                raise ConfigError(f"there is no saved project '{source[6:]}'")
            self._open(f.read_text(encoding="utf-8"), f.stem, source, saved=f.stem)
        elif source in preset_names():
            text, stem = read_text(source)
            self._open(text, stem, source)
        else:
            raise ConfigError(f"there is no example named '{source}'")

    def open_file(self, source):
        """From the command line: any file or example."""
        text, stem = read_text(source)
        self._open(text, stem, source)

    def do_open_text(self, text, name="untitled"):
        self._open(str(text), str(name), None)

    def do_new(self, spec=None):
        self._open("name: New model\nparts: {}\n", "New model", None)

    def do_wizard(self, spec):
        self._open(to_yaml(wizard(spec or {})), "New engine", None)

    def do_text(self):
        self.send({"type": "text", "text": self.text})

    def do_apply(self, text):
        """The description was edited as text."""
        self._open(str(text), getattr(self.project, "name", "untitled"), self.source, saved=self.saved, edit="Edit text")

    def do_save(self, name, overwrite=False):
        f = self.file_of(name)
        if f.exists() and not overwrite:
            self.send({"type": "error", "code": "exists", "name": f.stem, "text": f"A project named '{f.stem}' exists already."})
            return
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(self.text, encoding="utf-8")
        tmp.replace(f)  # never leaves half a file behind
        self.saved = f.stem
        self.send({"type": "saved", "name": f.stem})

    def do_projects(self):
        d = self.folder()
        files = sorted(d.glob("*.yaml"), key=lambda f: -f.stat().st_mtime) if d.is_dir() else []
        self.send({"type": "projects", "folder": str(d), "items": [{"name": f.stem, "source": f"saved:{f.stem}", "changed": time.strftime("%Y-%m-%d %H:%M", time.localtime(f.stat().st_mtime))} for f in files[:200]]})

    def do_restart(self):
        if self.field is not None:
            self.field.restart()
            self.do_pause(False)
            self._controls()
        elif self.raw is not None:
            self._start(fresh=True)

    def _open(self, text, stem, source, saved=None, edit=None):
        try:
            data = yaml.load(text, Loader=_Loader)
        except yaml.YAMLError as e:
            at = getattr(e, "problem_mark", None)
            raise ConfigError((f"line {at.line + 1}: " if at else "") + str(getattr(e, "problem", None) or e)) from None
        if not isinstance(data, dict):
            raise ConfigError("this is not a description of a model")
        for k in ("parts", "pipes"):  # names may be written as numbers
            if isinstance(data.get(k), dict):
                data[k] = {str(i): b for i, b in data[k].items()}
        if "field" in data:
            project = parse_text(text, stem)
            self.send({"type": "busy", "text": f"Preparing {project.name}"})
            from .field_live import FieldLive

            old, self.field, self.session, self.raw = self.field, FieldLive(project, self), None, None
            if old is not None:
                old.close()
            self.project, self.text, self.source, self.saved = project, text, source, saved
            self.do_pause(False)
            self._announce(model=True)
            return
        data.setdefault("name", stem)
        if "engine" in data:
            from ..parts.expand import expand

            data = expand(data)
        project = build_project(data, stem, strict=False)  # raises before anything is torn down if it cannot be read at all
        if self.field is not None:
            self.field.close()
            self.field = None
        self.raw, self.source, self.saved = project.raw, source, saved
        self.text = to_yaml(self.raw)
        self._start(project, fresh=edit is None, model=edit or True)

    # --- editing ------------------------------------------------------------------------------------
    def do_model(self, model, why="", drawing=False):
        """The window changed the model: check it, rebuild, and let the machine run on."""
        if self.field is not None or not isinstance(model, dict):
            return
        self.raw = model
        self.text = to_yaml(model)
        if drawing and self.session is not None:
            self.project.raw.update(model)
            self.send({"type": "ready"})
            return
        self._start()

    def do_param(self, id, key, value):
        """One setting of a part or pipe. Live ones act at once, others rebuild."""
        if self.raw is None:
            return
        body = (self.raw.get("parts") or {}).get(id) or (self.raw.get("pipes") or {}).get(id)
        if body is None:
            raise ConfigError(f"there is no part or pipe named '{id}'")
        if value in (None, ""):
            body.pop(key, None)
        else:
            body[key] = value
        if body.get("type") == "dyno" and key in ("speed", "hold"):  # the bench decides, not an older entry under run:
            self.raw["run"] = {**(self.raw.get("run") or {}), **({"rpm": value} if key == "speed" and value not in (None, "") else {"mode": "dyno" if body.get("hold", True) else "free"} if key == "hold" else {})}
        self.text = to_yaml(self.raw)
        live = self.project.built.live.get((id, key)) if self.session is not None and self.project.built else None
        if live is None:
            self._start()
            return
        part = self.project.built.model.parts[id]
        q = next(p for p in part.type.params if p.id == key)
        x = read_value(q, body.get(key), self.project.built.model.variables)
        if x is None:
            self._start()
            return
        x, m = float(x), self.session.sim.model
        if live[0] == "control":
            self.session.sim.set(live[1], x)
        elif live[0] == "slot":
            m.ctrl[live[1]] = x
        else:
            for array, row, col, scale in live[1]:
                getattr(m, array)[row, col] = x * scale

    def save(self, key, lines):
        """2D experiments: what is placed by hand is written into the description."""
        self.text = replace_block(self.text, key, lines)
        self.send({"type": "text", "text": self.text})

    def _start(self, project=None, fresh=False, model=False):
        """(Re)build the running model from self.raw. With errors the old machine keeps running."""
        project = project or build_project(self.raw, "untitled", strict=False)
        issues = project.built.model.issues
        if project.built.model.errors or not (project.net.pipes or project.net.necks or project.net.cylinders):
            if fresh:
                self.session = None
                self.project = project
            self._announce(model, project)
            return
        old = None if fresh else self.session
        if fresh or old is None:
            self.send({"type": "busy", "text": f"Preparing {project.name}"})
        self.project = project
        try:
            self._build(project, old=old)
        except (ValueError, ConfigError, SimulationError) as e:
            issues.append(Issue("error", str(e)))
            self.session = old
            self._announce(model, project)
            return
        if self.listen[0] == "probe" and self.listen[1] not in {p["id"] for p in project.net.probes}:
            self.listen = ("mic", 0)
        if self.listen[0] == "mic" and not any(self.listen[1] in (i, m.id) for i, m in enumerate(self.session.mics)):
            self.listen = ("mic", 0)
        if fresh:
            self.do_pause(False)
        self._announce(model)

    def _build(self, project, rate=None, old=None):
        from .._jit import FIRST_RUN

        if FIRST_RUN and not getattr(Live, "_compiled", False):
            self.send({"type": "busy", "text": "First start: compiling the solver for this computer (one or two minutes, only once)"})
        if rate is None:
            rate = old.rate if old is not None else self._pick_rate(project)
        new = Session(project, rate, live=True)
        Live._compiled = True
        if old is not None:  # after an edit: start from the state the machine is in
            carry_over(old, new)
            new.run(0.02)
        else:
            new.warm_up()
        self.session = new
        self.good = copy.deepcopy(project.raw)  # what runs now, whatever happens to the drawing
        self._reset_stream()

    def _pick_rate(self, project):
        """Finest grid this computer can run in real time with some headroom."""
        if self.detail != "auto":
            return float(self.detail)
        rate, best = 24000.0, None
        for _ in range(4):  # measure, do not guess: small models hardly get cheaper with a coarser grid
            s = Session(build_project(project.raw, project.name), rate, live=True)
            s.sim.run(frames=8)
            s.run(0.05)
            Live._compiled = True
            t = time.perf_counter()
            for _ in range(24):
                s.advance(max(int(round(BLOCK * s.rate)), 1))
            cost = (time.perf_counter() - t) / (24 * BLOCK) + 0.05  # seconds of work per simulated second
            if cost <= BUSY:
                best = rate
            now = rate
            rate = nearest(rate * (BUSY / cost) ** (0.5 if cost < BUSY else 0.75))
            if best is not None and (rate <= best or cost > BUSY) or rate == now:
                break
        return float(best or rate)

    def _reset_stream(self):
        self.resample = Resampler(self.session.rate, AUDIO_RATE)
        self.level = AutoLevel()
        self.t0 = None
        self.sent = 0.0
        self.work = [0.0, 1e-9]
        self.gen += 1
        self.zero, self.zeros = Zero(), {}
        self.last_capture = self.cap = None
        self.next_capture = self.next_status = 0.0
        self.slow_since = None

    def do_set(self, name, value):
        if self.field is not None:
            self.field.set(name, float(value))
        elif self.session:
            self.session.sim.set(name, float(value))

    def do_mode(self, value):
        if not self.session or self.project.kind != "engine":
            return
        m = self.session.sim.model
        free = value == "free"
        m.crank[0, L.X_MODE] = 1 if free else 0
        m.ctrl[L.U_STARTER] = 1.0 if free else 0.0
        if not free:
            m.ctrl[L.U_RPM] = max(self.session.sim.rpm, 600.0)
        self._controls()

    def do_pause(self, value):
        self.paused = bool(value)
        self.send({"type": "paused", "value": self.paused})

    def do_listen(self, kind, id):
        self.listen = (kind, id)
        self.level, self.zero = AutoLevel(), Zero()
        self.send({"type": "listen", "kind": kind, "id": id})

    def do_window(self, ms):
        self.window = min(max(float(ms), 1.0), 400.0) / 1000

    def do_detail(self, rate):
        self.detail = rate if rate == "auto" else float(rate)
        if self.session:
            self.send({"type": "busy", "text": "Changing the level of detail"})
            keep = self._control_values()
            old = self.session
            self.project = build_project(copy.deepcopy(self.good), self.project.name)  # the version that runs; the drawing may have a mistake just now
            self._build(self.project, self._pick_rate(self.project) if self.detail == "auto" else self.detail, old)
            for k, v in keep.items():
                self.session.sim.set(k, v)
            self._announce()

    def _control_values(self):
        return {k: self.session.sim.get(k) for k in self.session.sim.controls}

    # --- probes: they act without rebuilding ------------------------------------------------------
    def do_probe_add(self, quantity="pressure", pipe=None, x=0.0, y=None, part=None, id=None, label=None):
        if self.field is not None:
            return self.field.probe_add(self, quantity, float(x), float(y))
        items = self.raw.setdefault("probes", [])
        used = {p.get("id") for p in items}
        k = 1
        while id is None and f"probe{k}" in used:
            k += 1
        id = str(id or f"probe{k}")
        entry = {"id": id, **({"pipe": pipe, "x": x} if pipe else {"part": part}), "quantity": quantity}
        if label:
            entry["label"] = label
        if id not in used:
            items.append(entry)
        if not self._probes_changed():
            self.raw["probes"] = [p for p in items if p.get("id") != id]
            self._probes_changed()

    def _probe(self, id):
        return next((p for p in self.raw.get("probes") or [] if p.get("id") == id), None)

    def do_probe_move(self, id, x=0.0, pipe=None, y=None, part=None):
        if self.field is not None:
            return self.field.probe_move(self, id, float(x), float(y))
        p = self._probe(id)
        if p is not None:
            for k in ("pipe", "x", "part", "label"):
                p.pop(k, None)
            p.update({"pipe": pipe, "x": x} if pipe else {"part": part})
            self._probes_changed()

    def do_probe_remove(self, id):
        if self.field is not None:
            return self.field.probe_remove(self, id)
        self.raw["probes"] = [p for p in self.raw.get("probes") or [] if p.get("id") != id]
        if self.listen == ("probe", id):
            self.do_listen("mic", 0)
        self._probes_changed()

    def do_probe_quantity(self, id, quantity):
        if self.field is not None:
            return self.field.probe_quantity(self, id, quantity)
        p = self._probe(id)
        if p is not None:
            before, p["quantity"] = p.get("quantity", "pressure"), quantity
            if not self._probes_changed():
                p["quantity"] = before
                self._probes_changed()

    def _probes_changed(self):
        """Place all probes again. False if one of them cannot be measured (the reason was sent)."""
        self.text = to_yaml(self.raw)
        if self.session is None:
            return True
        built, m = self.project.built, self.project.built.model
        m.raw = self.raw
        n = len(m.issues)
        self.session.net.probes.clear()
        add_probes(built)
        bad = [i for i in m.issues[n:] if i.level == "error"]
        del m.issues[n:]
        self.session.sim.set_probes()
        self.zeros = {}
        self.gen += 1
        for i in bad:
            self.send({"type": "error", "text": i.text})
        self.send({"type": "probes", "items": self._probe_items()})
        return not bad

    def _probe_items(self):
        return [{"id": p["id"], "at": p["at"], "quantity": p["kind"], "label": p["label"], "unit": SI.get(p["dim"], "") if p.get("tap") else UNITS[p["kind"]]} for p in self.session.net.probes]

    def do_note(self, name=None):
        """Play a note (sets the controls it lists); None stops blowing."""
        if not self.session:
            return
        sim = self.session.sim
        blow = [k for k in sim.controls if k.endswith(".blow")]
        if name is None:
            for k in blow:
                sim.set(k, 0.0)
            return
        for k, v in self.project.notes.get(name, {}).items():
            sim.set(k, v)
        for k in blow:
            if k not in self.project.notes.get(name, {}):
                sim.set(k, self.session.net.controls[k]["value"])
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

    def do_tool(self, tool, args=None):
        """Studies, optimiser, calibration, analysis, reports (see jobs_tools.py)."""
        from .jobs_tools import start_tool

        start_tool(self, str(tool), **(args or {}))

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
    def _announce(self, model=False, checked=None):
        """Tell the page about the model. `checked`: the version whose problems are shown, if it could not be started."""
        if self.field is not None:
            self.field.announce(self, self.project, self.text)
            return
        if model:
            self.send({"type": "model", "model": self.raw, "source": self.source, "saved": self.saved, **({"edit": model} if isinstance(model, str) else {})})
        issues = [i.as_dict() for i in (checked or self.project).built.model.issues]
        s = self.session
        p = self.project
        base = {"type": "project", "name": self.raw.get("name", ""), "description": self.raw.get("description", ""), "kind": "model", "text": self.text, "source": self.source}
        if s is None:
            self.send({**base, "engine": False, "meta": {}, "gases": ["air"], "ambient": {"p": 101325.0, "T": 293.15}, "notes": [], "score": [], "mics": [], "listen": ["mic", 0], "cells": 0, "rate": 0, "detail": self.detail, "window": self.window * 1e3, "quantities": list(UNITS)})
            self.send({"type": "bound", "pipes": {}, "parts": {}, "nodes": [], "valves": [], "rotors": []})
            self.send({"type": "probes", "items": []})
            self.send({"type": "controls", "items": [], "mode": "dyno"})
        else:
            net = s.net
            meta = {k: v for k, v in net.meta.items() if isinstance(v, (int, float, str, list, dict, tuple))}
            self.send({**base, "engine": p.kind == "engine", "meta": json.loads(json.dumps(meta, default=float)), "gases": net.fluid.names, "ambient": {"p": net.p, "T": net.T}, "notes": list(p.notes),
                       "score": p.raw.get("score") or [], "mics": [{"id": m.id, "label": m.label} for m in s.mics], "listen": list(self.listen), "cells": int(s.sim.model.S.shape[1]), "rate": s.rate, "detail": self.detail,
                       "window": self.window * 1e3, "quantities": list(UNITS)})
            self.send({"type": "bound", **json.loads(json.dumps(bound(p.built), default=float))})
            self.send({"type": "probes", "items": self._probe_items()})
            self._controls()
        self.send({"type": "problems", "items": issues})
        self.send({"type": "ready"})

    def _controls(self):
        if self.field is not None:
            self.send({"type": "controls", "items": self.field.controls(), "mode": "dyno"})
            return
        s = self.session
        m, items = s.sim.model, []

        def add(name, label, lo, hi, step, unit="", group="main", scale=1.0):
            items.append({"name": name, "label": label, "lo": lo, "hi": hi, "step": step, "unit": unit, "scale": scale, "value": s.sim.get(name), "group": group})

        if self.project.kind == "engine":
            meta = s.net.meta
            diesel = meta["fuel"] == "diesel"
            add("rpm", "Engine speed", 500, round(meta["redline"] * 1.02, -2), 10, "rpm")
            add("throttle", "Pedal" if diesel else "Throttle", 0, 1, 0.01, "%")
            add("load", "Brake load at 1000 rpm", 0, round(6e3 * meta["displacement"], 1), 0.1, "Nm")
            add("spark", "Injection shift" if diesel else "Ignition shift", -30, 45, 0.5, "deg", "more")
            add("lambda", "Air/fuel ratio (lambda)", 0.7, 2.0 if diesel else 1.4, 0.01, "", "more")
            add("limit", "Rev limiter", 1000, round(meta["redline"] * 1.2, -2), 50, "rpm", "more")
            for k, label in (("ign", "Ignition"), ("fuel", "Fuel"), ("starter", "Starter")):
                add(k, label, 0, 1, 1, "switch", "more")
        wired = {f"{k[0]}.{k[1]}" for k in self.project.built.program.source} if self.project.built.program else set()
        inner = tuple(f"{p.id}.{k}" for p in self.project.built.model.parts.values() if p.type.id == "vehicle" for k in ("clutch", "ratio"))
        for k, d in s.net.controls.items():
            if k in wired or k in inner:
                continue
            part = self.project.built.model.parts.get(k.split(".")[0])
            kind = part.type.id if part else ""
            unit = "switch" if kind == "tone_hole" or k.endswith(".tall") else d["unit"]
            span = abs(d["hi"] - d["lo"])
            step = 1 if unit == "switch" or k.endswith(".gear") else 1 if unit == "deg" else 0.01 if span <= 10 else round(span / 200, 2)
            add(k, d["label"], d["lo"], d["hi"], step, unit, "more" if kind == "camshaft" else "main", d.get("scale", 1.0))
        self.send({"type": "controls", "items": items, "mode": "free" if self.project.kind == "engine" and m.crank[0, L.X_MODE] > 0.5 else "dyno"})

    # --- real-time loop -----------------------------------------------------------------------------
    def _tick(self):
        s = self.session
        now = time.monotonic()
        if self.t0 is None:
            self.t0, self.sent = now, 0.0
        ahead = self.sent - (now - self.t0)
        if ahead > self.lead:
            time.sleep(min(ahead - self.lead, 0.004))
            return
        if ahead < -0.5:  # too slow for a long time: do not try to catch up
            self.t0, self.sent = now, 0.0
        t = time.perf_counter()
        record, capture, figures = self._capture(now)
        n = record.crank.shape[0]
        self.sent += n / s.rate
        self.beside.put(self._finish, s, record, capture, figures)
        el = time.perf_counter() - t
        self.work[0] = 0.995 * self.work[0] + el
        self.work[1] = 0.995 * self.work[1] + n / s.rate
        if now >= self.next_status:
            self.next_status = now + 0.25
            self._status()

    def _finish(self, s, record, capture, figures):
        """Second thread: sound and pictures from what the solver has just calculated."""
        s.listener.only = self._microphone()
        block = s.listen(record)
        self._stream(block, figures)
        if capture is not None:
            self._collect(capture, block)

    def _stream(self, block, e):
        """Everything the graphs and the loudspeaker need from one block."""
        s, x = self.session, self._listened(block)
        raw = self.zero(x, s.rate)
        y = self.level(self.resample(raw)[0]).astype("<f4")
        D = max(1, math.ceil(s.rate / 50000))  # the graphs never need more than 50,000 samples per second
        n = len(x) // D * D

        def thin(a):
            return (a if D == 1 else a[:n].reshape(-1, D).mean(1)).astype("<f4")

        head = {"na": int(y.size), "n": n // D, "rate": s.rate / D, "gen": self.gen, "t": round(float(block.t[-1]), 4),
                "ids": [p["id"] for p in s.net.probes], "np": len(s.net.probes)}
        parts = [y, thin(raw)]
        if e:
            period = float(s.net.meta["period"])
            head |= {"angle": 1, "period": period, "v": [None if not math.isfinite(e[k]) else float(f"{e[k]:.6g}") for k in FIGURES]}
            angle = ((block.crank[:n:D, 0] - s.net.meta["phases"][0]) % period).astype("<f4")
            angle[angle >= period] = 0.0  # 719.99999 is 720 in single precision
            parts.append(angle)
        for p in s.net.probes:
            if p["kind"] == "sound":
                v = self.zeros.setdefault(p["id"], Zero())(block.probes[p["id"]][:, 0], s.rate)
            else:
                v = s.probe_signal(block, p["id"])[0]
            parts.append(thin(v))
        self.send(packed(MSG_STREAM, head, *parts))

    def _listened(self, block):
        kind, id = self.listen
        if kind == "probe" and id in block.probes:
            k = next(p["kind"] for p in self.session.net.probes if p["id"] == id)
            return self.session.probe_signal(block, id, "pressure" if k == "sound" else k)[0]
        if len(self.session.mics) == 0:
            pr = next(iter(block.probes), None)
            return block.probes[pr][:, 0] - self.session.net.p if pr else np.zeros(len(block.t))
        return block.mics[self._microphone()]

    def _microphone(self):
        """Index of the microphone the user listens to; -1 while listening to a probe."""
        kind, id = self.listen
        if kind == "probe" or not self.session.mics:
            return -1
        i = id if isinstance(id, int) else next((k for k, m in enumerate(self.session.mics) if m.id == id), 0)
        return min(i, len(self.session.mics) - 1)

    def _capture(self, now):
        """The next block. While a cycle is being captured for the machine view it also stores
        snapshots; the capture is spread over many blocks so that the stream never stumbles."""
        s = self.session
        frames = max(int(round(BLOCK * s.rate)), 1)
        if self.cap is None and now >= self.next_capture:
            if self.project.kind == "engine":
                n = int(s.rate * 60 * s.net.meta["nrev"] / max(s.sim.rpm, 60.0))
            else:
                n = int(s.rate * self.window)
            n = min(max(n, 32), int(0.5 * s.rate))
            self.cap = {"n": n, "every": max(1, round(n / 90)), "got": 0, "done": 0, "cells": [], "nodes": [], "crank": [], "lifts": [], "angles": []}
            self.next_capture = now + MAP_EVERY
        c = self.cap
        if c is None:
            record = s.advance(frames)
        else:
            frames = max(1, round(frames / c["every"])) * c["every"]
            record = s.advance(frames, c["every"])
            c["got"] += frames
            if c["got"] >= c["n"]:
                self.cap = None
        return record, c, s.engine()

    def _collect(self, c, block):
        c["cells"].append(block.snaps[0])
        c["nodes"].append(block.snaps[1])
        c["lifts"].append(block.snaps[2])
        c["angles"].append(block.snaps[3])
        c["crank"].append(block.crank[:: c["every"], 0])
        c["done"] += len(block.t)
        if c["done"] >= c["n"]:
            self._send_capture(c)

    def _send_capture(self, c):
        s = self.session
        k = max(1, round(c["n"] / c["every"]))
        cells, nodes, crank, lifts, angles = (np.concatenate(c[q])[:k] for q in ("cells", "nodes", "crank", "lifts", "angles"))
        gaps = s.sim.model.G[L.G_IV] <= 0.0  # padding between the pipes, not gas
        if gaps.any():
            cells[:, :, gaps] = cells[:, :, [int(np.argmin(gaps))]]
        # 16-bit quantised fields keep a capture small
        lo = cells.min(axis=(0, 2)).astype(float)
        hi = np.maximum(cells.max(axis=(0, 2)).astype(float), lo + 1e-6 * (1 + np.abs(lo)))  # gas at rest has no range
        q = ((cells - lo[None, :, None]) / (hi - lo)[None, :, None] * 65535).astype("<u2")
        engine = self.project.kind == "engine"
        head = {"engine": engine, "frames": k * c["every"], "every": c["every"], "rate": s.rate, "snaps": int(cells.shape[0]), "cells": int(cells.shape[2]),
                "nodes": int(nodes.shape[2]), "lo": lo.tolist(), "hi": hi.tolist(), "crank": np.round(crank, 2).tolist() if engine else [], "rpm": s.sim.rpm, "t": s.sim.time,
                "fields": ["p", "T", "u", "y", "k"], "valves": int(lifts.shape[1]), "rotors": int(angles.shape[1])}
        parts = [q]
        if q.size % 4:
            parts.append(np.zeros(4 - q.size % 4, "<u2"))
        self.last_capture = packed(MSG_CAPTURE, head, *parts, nodes.astype("<f4"), lifts.astype("<f4"), angles.astype("<f4"))
        self.send(self.last_capture)

    def _status(self):
        s = self.session
        speed = self.work[1] / max(self.work[0], 1e-9)
        self.send({"type": "status", "speed": speed, "rate": s.rate, "t": s.sim.time, "floors": float(s.sim.model.diag[0])})
        now = time.monotonic()
        if speed < 1.0:
            self.slow_since = self.slow_since or now
            if self.detail == "auto" and now - self.slow_since > 2.0 and s.rate > RATES[0]:
                self.beside.wait()
                lower = min(nearest(s.rate * (0.9 * speed) ** 0.75), [r for r in RATES if r < s.rate][-1])
                self.send({"type": "busy", "text": "This computer needs a coarser grid for live sound; adjusting"})
                self.project = build_project(copy.deepcopy(self.good), self.project.name)
                self._build(self.project, float(lower), s)
                self._announce()
        else:
            self.slow_since = None


def same_target(a, b):
    """Do two commands set the same thing, so that the first one is out of date?"""
    keys = {"param": ("id", "key"), "set": ("name",), "window": (), "probe_move": ("id",)}.get(a.get("cmd"))
    return keys is not None and a["cmd"] == b.get("cmd") and all(a.get(k) == b.get(k) for k in keys)


def nearest(rate):
    """The next lower level of detail on offer."""
    return float(max([r for r in RATES if r <= min(rate, 48000)], default=RATES[0]))


def carry_over(old: Session, new: Session):
    """After an edit the machine should not start again from rest: pipes, nodes, cylinders and controls
    that still exist keep their state."""
    a, b = old.sim.model, new.sim.model
    pa = {p.id: p for p in old.net.pipes}
    for q in new.net.pipes:
        p = pa.get(q.id)
        if p is None:
            continue
        x, y = (np.arange(q.n) + 0.5) / q.n, (np.arange(p.n) + 0.5) / p.n
        for A, B in ((a.S, b.S), (a.Z, b.Z)):
            if A.shape[0] == B.shape[0]:
                for r in range(A.shape[0]):
                    B[r, q.start:q.start + q.n] = np.interp(x, y, A[r, p.start:p.start + p.n])
        b.G[[L.G_TW, L.G_U2, L.G_K2], q.start:q.start + q.n] = [np.interp(x, y, a.G[r, p.start:p.start + p.n]) for r in (L.G_TW, L.G_U2, L.G_K2)]
        if q.wall_auto is None and q.wall_temperature is not None:
            b.G[L.G_TW, q.start:q.start + q.n] = q.wall_temperature
    names = {n: i for i, n in enumerate(old.sim.node_names)}
    cylinder = {c["node"] for c in new.net.cylinders}
    for j, n in enumerate(new.sim.node_names):
        i = names.get(n)
        if i is None or n in cylinder or a.nodes_i[i, L.NI_KIND] != b.nodes_i[j, L.NI_KIND] or b.nodes_i[j, L.NI_KIND] == L.N_ATMOSPHERE:
            continue
        va, vb = a.nodes_f[i, L.NF_V], b.nodes_f[j, L.NF_V]
        keep = [L.NF_T, L.NF_P, L.NF_PBAR, L.NF_Y1, L.NF_Y2, L.NF_R, L.NF_CP, L.NF_K]
        b.nodes_f[j, keep] = a.nodes_f[i, keep]
        if va > 0 and vb > 0:
            b.nodes_f[j, [L.NF_M, L.NF_E, L.NF_M1, L.NF_M2]] = a.nodes_f[i, [L.NF_M, L.NF_E, L.NF_M1, L.NF_M2]] * vb / va
    where = {c["node"]: k for k, c in enumerate(old.net.cylinders)}
    turn = float(a.crank[0, L.X_OMEGA])
    for k, c in enumerate(new.net.cylinders):
        i = where.get(c["node"])
        if i is not None and b.cyl_f[k, L.CF_CA50SET] > -900:
            b.cyl_f[k, [L.CF_SPARK, L.CF_RETARD]] = a.cyl_f[i, [L.CF_SPARK, L.CF_RETARD]]
    b.crank[0, L.X_OMEGA] = turn
    if old.sim.built["mode"] == new.sim.built["mode"]:
        b.crank[0, L.X_MODE] = a.crank[0, L.X_MODE]
    if b.crank.shape == a.crank.shape:
        b.crank[1:, L.X_OMEGA] = a.crank[1:, L.X_OMEGA]
    for k in range(L.U_USER):  # what somebody moved stays moved, unless the description itself was changed
        if k == L.U_SPARE or old.sim.built["ctrl"][k] == new.sim.built["ctrl"][k]:
            b.ctrl[k], b.ctrl_f[k] = a.ctrl[k], a.ctrl_f[k]
    base = {k: d["value"] for k, d in old.net.controls.items()}
    for k, d in new.net.controls.items():  # sliders the user moved stay moved, unless the setting itself was edited
        if k in base and d["value"] == base[k]:
            new.sim.set(k, old.sim.get(k), now=True)


def open_initial(live: Live, source):
    live.post({"cmd": "file", "source": source or "i4_2.0"})


__all__ = ["Live", "load", "open_initial"]
