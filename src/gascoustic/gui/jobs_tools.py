"""The professional tools behind the window: studies, optimiser, calibration, analysis, reports.

`start_tool(live, tool, **args)` is the only entry point. Every tool runs in a thread of its own and
answers with messages {"type": "tool", "tool": id, "state": "running" | "done" | "failed" | "cancelled",
"progress": 0..1, "text": ..., "partial": {...}, "result": {...}, "run": number}. Heavy tools pause the
live simulation, so that they get the whole processor, and let it go on afterwards.
"""
from __future__ import annotations

import base64
import itertools
import math
import tempfile
import threading
import time
import traceback
from pathlib import Path

import numpy as np

from ..config import preset_names
from ..net.simulation import SimulationError
from ..studio.evaluate import Cancelled, Output, chambers, description, simulate, verify
from ..units import ConfigError

COUNT = itertools.count(1)


# --- plumbing -----------------------------------------------------------------------------------------------
def plain(v):
    """Anything -> what JSON can carry: arrays as lists, six significant digits, no NaN."""
    if isinstance(v, dict):
        return {str(k): plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    if isinstance(v, np.ndarray):
        return matrix(v) if v.ndim == 2 and v.size > 4000 else plain(v.tolist())
    if isinstance(v, (float, np.floating)):
        return float(f"{v:.6g}") if math.isfinite(v) else None
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.bool_):
        return bool(v)
    return v if v is None or isinstance(v, (str, int, bool)) else str(v)


def matrix(a) -> dict:
    """A large table as 16-bit numbers in base64: {"shape", "lo", "hi", "b64"}; 65535 stands for missing."""
    a = np.asarray(a, float)
    g = np.isfinite(a)
    lo, hi = (float(a[g].min()), float(a[g].max())) if g.any() else (0.0, 1.0)
    q = np.where(g, np.round((np.nan_to_num(a) - lo) / ((hi - lo) or 1.0) * 65534), 65535).astype("<u2")
    return {"shape": list(a.shape), "lo": lo, "hi": hi, "b64": base64.b64encode(q.tobytes()).decode()}


class ToolJob(threading.Thread):
    def __init__(self, live, tool, fn, args, heavy):
        super().__init__(daemon=True, name=f"tool {tool}")
        self.live, self.tool, self.fn, self.args, self.heavy = live, tool, fn, args, heavy
        self.cancel, self.resume, self.id, self.last = False, False, next(COUNT), 0.0

    def stop(self):
        return self.cancel or self.live.quit

    def send(self, state, **kw):
        self.live.send({"type": "tool", "tool": self.tool, "run": self.id, "state": state, **kw})

    def tell(self, fraction, text="", **partial):
        now = time.monotonic()
        if partial or now - self.last > 0.08:
            self.last = now
            self.send("running", progress=round(float(fraction), 4), text=text, **({"partial": plain(partial)} if partial else {}))

    def run(self):
        try:
            self.send("running", progress=0.0, text="")
            r = self.fn(self, **self.args)
            if self.stop():
                raise Cancelled
            self.send("done", result=plain(r))
        except Cancelled:
            self.send("cancelled")
        except (ConfigError, SimulationError, ValueError) as e:
            self.send("failed", text=str(e))
        except TypeError as e:  # a request with missing or unknown arguments
            traceback.print_exc()
            self.send("failed", text=f"The request was incomplete: {e}")
        except Exception as e:  # noqa: BLE001  tell the user, keep the program alive
            traceback.print_exc()
            self.send("failed", text=f"Unexpected problem: {e}. Details are in the terminal.")
        finally:
            if self.resume and not self.live.quit:
                self.live.post({"cmd": "pause", "value": False})

    # --- what the user is looking at ---------------------------------------------------------------------
    @property
    def raw(self):
        return description(self.live.text)[0]

    def point(self, at=None, engine=True) -> dict:
        """The controls as they stand in the window (throttle, mixture, ignition, cams...), then `at` on top."""
        out = {}
        s = self.live.session
        if s is not None:
            fixed = {"rpm", "load", "starter", "limit", "idle", "ign", "fuel", "wastegate"}
            fresh = {k: d["value"] for k, d in s.net.controls.items()}
            out = {k: v for k, v in self.live._control_values().items() if k not in fixed and v == v and v != fresh.get(k)}
        out |= {k: v for k, v in (at or {}).items() if v not in (None, "")}
        return out


TOOLS = {}


def tool(name, heavy=True):
    def keep(fn):
        TOOLS[name] = (fn, heavy)
        return fn

    return keep


def start_tool(live, tool, **args):
    """Start a tool, or stop the running one with tool="cancel"."""
    if tool == "cancel":
        if getattr(live, "job", None):
            live.job.cancel = True
        return
    if tool not in TOOLS:
        raise ValueError(f"unknown tool '{tool}'")
    if not live.text:
        raise ValueError("open a model first")
    fn, heavy = TOOLS[tool]
    if heavy and live.job and live.job.is_alive():
        raise ValueError("a calculation is already running; stop it first or wait until it is done")
    job = ToolJob(live, tool, fn, args, heavy)
    if heavy:
        live.job, job.resume = job, not live.paused
        live.paused = True
        live.send({"type": "paused", "value": True})
    job.start()


ENDINGS = (".csv", ".txt", ".tsv", ".dat", ".wav", ".stl", ".obj")
MAX_FILE, MAX_FILES = 3_000_000, 12  # bytes each; a message to the server may be 4 MB long


def _file(item, folder) -> Path:
    """Store a file sent by the browser: {"name": ..., "text": ...} or {"name": ..., "b64": ...}.

    The name it was given is only ever shown, never used as a path: the file gets a name of our own in
    the temporary folder, and just the ending is kept, if it is one of ENDINGS."""
    if not isinstance(item, dict):
        raise ConfigError("no file was sent")
    name = str(item.get("name") or "")
    end = next((e for e in ENDINGS if name.lower().endswith(e)), None)
    if end is None:
        raise ConfigError(f"'{_label(item)}' is not a file this tool can read (use {', '.join(ENDINGS)})")
    text = item.get("b64") if "b64" in item else item.get("text", "")
    if not isinstance(text, str) or len(text) > MAX_FILE * (4 / 3 if "b64" in item else 1) + 4:
        raise ConfigError(f"'{_label(item)}' is too large (at most {MAX_FILE // 1_000_000} MB; the command line has no limit)")
    try:
        data = base64.b64decode(text, validate=True) if "b64" in item else text.encode("utf-8", "replace")
    except ValueError:
        raise ConfigError(f"'{_label(item)}' arrived damaged") from None
    if len(data) > MAX_FILE:
        raise ConfigError(f"'{_label(item)}' is too large (at most {MAX_FILE // 1_000_000} MB; the command line has no limit)")
    folder = Path(folder)
    f = folder / f"upload_{len(list(folder.iterdir()))}{end}"
    f.write_bytes(data)
    return f


def _files(items) -> list:
    if not isinstance(items, (list, tuple)):
        raise ConfigError("no files were sent")
    if len(items) > MAX_FILES:
        raise ConfigError(f"at most {MAX_FILES} files at a time")
    return list(items)


def _label(item) -> str:
    """The name of a sent file for people to read, without its folder and its ending."""
    name = "".join(c for c in str(item.get("name") or "file") if c.isprintable()).replace("\\", "/").rstrip("/").split("/")[-1]
    return name.rsplit(".", 1)[0][:60] or "file"


def _speeds(v, default):
    from ..studio.studies import Factor

    return Factor.of(f"rpm={v or default}").values


# --- quick helpers --------------------------------------------------------------------------------------------
@tool("context", heavy=False)
def _context(job):
    """Everything the forms offer for choosing."""
    from ..studio import settings
    from ..studio.acoustics import silencer_ends
    from ..studio.evaluate import FIGURES, SOUNDS

    raw = job.raw
    p = verify(raw)
    net, engine = p.net, p.kind == "engine"
    system = settings.get(raw, "exhaust.system")
    skip = ("simulation.", "microphones", "probes", "run.")
    ends = ("", "")
    try:
        ends = silencer_ends(net)
    except (ConfigError, IndexError):
        pass
    return {"engine": engine, "name": p.name, "numbers": [n for n in settings.numbers(raw) if not n["path"].startswith(skip)],
            "controls": sorted({*net.controls, *(("throttle", "spark", "lambda", "load") if engine else ())}),
            "cylinders": [n for n, d in net.nodes.items() if d.get("cyl") is not None], "pipes": [q.id for q in net.pipes], "mics": _mics(p),
            "elements": [next(iter(i)) for i in system if isinstance(i, dict)] if isinstance(system, list) else [], "ends": ends,
            "outputs": [{"id": k, "label": v[0], "unit": v[1]} for k, v in FIGURES.items() if engine and k != "rpm"] + [{"id": k, "label": v[0], "unit": v[1]} for k, v in SOUNDS.items() if k != "pitch" or not engine],
            "presets": preset_names(), "redline": float(net.meta.get("redline", 7000)), "idle": float(net.meta.get("idle", 1000)), "rpm": float(job.live.session.sim.rpm) if job.live.session is not None and engine else 0.0}


def _mics(project):
    s = project.net.build(12000.0)
    return [{"id": m.id, "label": m.label} for m in project.microphones(s.sources)]


@tool("volumes", heavy=False)
def _volumes(job):
    """Volume of every cylinder over the crank angle, for the live pressure-volume diagram."""
    from ..session import Session
    from ..studio.analysis import geometry_of, indicator
    from ..studio.evaluate import hold, record_cycle

    p = verify(job.raw)
    if p.kind != "engine":
        raise ConfigError("this needs an engine")
    s = Session(p, 12000.0)
    hold(s, 3000.0)
    s.sim.set("ign", 0.0, now=True)
    cyc = record_cycle(s, 2)
    out = []
    for n in chambers(s):
        c = geometry_of(s, n)
        out.append({"id": n, "V": indicator(cyc, n, 1.0)["V"], "vdisp": c["vdisp"], "period": c["period"], "phase": c["phase"]})
    return {"cylinders": out, "first_phase": float(s.net.meta["phases"][0]), "probes": job.live._probe_items() if job.live.session is not None else []}


@tool("read_data", heavy=False)
def _read_data(job, files=(), rpm=None, columns=None):
    """Look into measured files: what was recognised?"""
    from ..studio.calibrate import read_measurement, read_table

    out = []
    with tempfile.TemporaryDirectory() as d:
        for it in _files(files):
            q = {"name": str(it.get("name"))[:120] if isinstance(it, dict) else ""}
            try:
                f = _file(it, d)
                if f.suffix.lower() != ".wav":
                    head, data = read_table(f)
                    q |= {"columns": head, "rows": len(data), "sample": data[:6]}
                m = read_measurement(f, _label(it), rpm=it.get("rpm") or rpm or (3000 if f.suffix.lower() == ".wav" else None), columns=it.get("columns") or columns)
                q |= {"kind": m.kind, "x": m.x if len(m.x) < 400 else m.x[:: len(m.x) // 400], "found": [_shown(m, k) for k in m.y], "needs_speed": m.kind in ("cycle", "time", "sound") and not (it.get("rpm") or rpm or m.point.get("rpm"))}
            except ConfigError as e:
                q["problem"] = str(e)
            out.append(q)
    return {"files": out}


def _shown(m, what):
    from ..studio.calibrate import Match

    o = Match(m.name, what, m.x, m.y[what], m.y[what], m.kind).output
    return {"what": what, "label": o.label, "unit": o.unit}


@tool("transmission", heavy=False)
def _transmission(job, inlet="", outlet="", rpm=None):
    from ..studio.acoustics import transmission_loss

    return transmission_loss(job.raw, inlet, outlet, np.geomspace(20, 5000, 480), running={**job.point(), "rpm": float(rpm)} if rpm else None)


@tool("import_pipe", heavy=False)
def _import_pipe(job, file=None, unit="mm"):
    from ..studio.geometry import pipe_from_file

    with tempfile.TemporaryDirectory() as d:
        s = pipe_from_file(_file(file, d), unit)
        s.name = _label(file)
    return {"name": s.name, "length": s.length, "volume": s.volume, "bend": s.bend, "s": s.s, "diameter": s.diameter, "centre": s.centre, "yaml": s.yaml(), "note": s.note, "profile": s.profile()}


@tool("use_pipe", heavy=False)
def _use_pipe(job, path="", profile=()):
    """The description with an imported shape in place of the length and diameter of a pipe."""
    from ..studio import settings

    raw = job.raw
    now = settings.get(raw, path)
    if not isinstance(now, dict):
        raise ConfigError(f"the description has no pipe '{path}'")
    new = {k: v for k, v in now.items() if k not in ("length", "diameter", "profile")}
    new["profile"] = [[f"{x * 1e3:.1f} mm", f"{d * 1e3:.2f} mm"] for x, d in profile]
    settings.put(raw, path, new)
    verify(raw)
    return {"text": settings.patched(job.live.text, {path: new})}


# --- calculations ----------------------------------------------------------------------------------------------
@tool("study")
def _study(job, factors=(), outputs=("torque", "power"), plan="grid", points=40, at=None, rate=22000.0):
    from ..studio.studies import Study, around

    raw = job.raw
    S = Study(raw, [around(raw, f) if "=" not in str(f) else f for f in factors], outputs, plan, points, job.point(at), rate)
    head = {"factors": [{"name": f.name, "unit": f.unit, "values": f.values, "span": f.span} for f in S.factors], "outputs": [{"id": o.text, "label": o.label, "unit": o.unit} for o in S.outputs], "total": len(S.plan)}
    job.tell(0, f"{len(S.plan)} simulations", head=head)

    def progress(done, total, row):
        y = [None if v is None else v * o.factor for v, o in zip(row["y"], S.outputs)]
        job.tell(done / total, f"{done} of {total}", row={"x": row["x"], "y": y, "error": row.get("error", "")})

    t = S.run(None, None, job.stop, progress)
    units = [{"id": o.text, "label": o.label, "unit": o.unit} for o in S.outputs]  # units of probes are known only now
    return {**head, "outputs": units, "rows": [{"x": r["x"], "y": [None if v is None else v * o.factor for v, o in zip(r["y"], S.outputs)], "error": r.get("error", "")} for r in t.rows], "effects": t.effects()}


@tool("optimise")
def _optimise(job, factors=(), goals=(), budget=80, at=None, rate=20000.0):
    from ..studio.optimise import Goal, Optimiser
    from ..studio.settings import patched

    raw, base = job.raw, job.point(at)
    G = [Goal.of(g) for g in goals]
    for g in G:
        g.points = [{**base, **p} for p in g.points]
    opt = Optimiser(raw, factors, G, rate)
    sent = [0]
    head = {"factors": [{"name": f.name, "unit": f.unit, "span": f.span} for f in opt.factors], "goals": [{"text": g.text, "kind": g.kind, "unit": g.output.unit, "limit": g.value * g.output.factor} for g in opt.goals], "budget": budget}
    job.tell(0, "the present design", head=head)

    def progress(done, total, best):
        new = opt.history[sent[0]:]
        sent[0] = len(opt.history)
        job.tell(done / total, f"{done} of {total} designs", trials=[_trial(opt, t) for t in new], best=_trial(opt, best))

    b = opt.run(int(budget), None, job.stop, progress)
    edge = [min(abs(v - f.span[0]), abs(v - f.span[1])) < 0.01 * (f.span[1] - f.span[0]) for f, v in zip(b.factors, b.after.values)]
    return {**head, "before": _trial(opt, b.before), "after": _trial(opt, b.after), "edge": edge, "trials": [_trial(opt, t) for t in b.history], "overrides": b.overrides, "text": patched(job.live.text, _written(raw, b.overrides))}


def _trial(opt, t):
    return {"values": t.values, "results": [t.results[g.text] * g.output.factor if g.text in t.results else None for g in opt.goals], "broken": t.broken if t.broken < 1e8 else None, "score": t.score if t.score < 1e8 else None, "error": t.error}


def _written(raw, overrides):
    """Only what belongs into the description; live controls are set separately."""
    from ..studio.evaluate import split

    return split(raw, overrides)[0]


@tool("calibrate")
def _calibrate(job, files=(), fit=(), at=None, uncertainty=2.0, rate=22000.0):
    from ..studio.calibrate import calibrate, compare, read_measurement
    from ..studio.settings import patched

    raw, base, data = job.raw, job.point(at), []
    with tempfile.TemporaryDirectory() as d:
        for it in _files(files):
            m = read_measurement(_file(it, d), _label(it), rpm=it.get("rpm") or None, place=it.get("place", ""), columns=it.get("columns"))
            m.point = {**base, **m.point}
            if m.kind != "sound":
                m.error = {k: float(uncertainty) / 100 * float(np.nanmax(np.abs(v))) for k, v in m.y.items()}
            data.append(m)
    if not data:
        raise ConfigError("drop at least one measured file here first")
    show = lambda c: [{"name": m.name, "what": m.what, "label": m.output.label, "unit": m.output.unit, "kind": m.kind, "x": m.x, "measured": m.measured * m.output.factor, "simulated": m.simulated * m.output.factor, **m.numbers()} for m in c.matches]  # noqa: E731
    if not fit:
        job.tell(0.1, "simulating what was measured")
        return {"matches": show(compare(raw, data, None, rate, None, job.stop))}
    f = calibrate(raw, data, fit, rate, None, job.stop, lambda k, n, c: job.tell((k - 1) / n, f"step {k}", cost=c))
    return {"matches": show(f.after), "before": show(f.before), "factors": [{"name": q.name, "unit": q.unit, "span": q.span, "start": a, "value": b, "interval": c if math.isfinite(c) else None} for q, a, b, c in zip(f.factors, f.start, f.values, f.interval)],
            "correlation": f.correlation, "cost": f.cost, "warnings": f.warnings, "steps": f.steps, "text": patched(job.live.text, _written(raw, f.overrides))}


@tool("analyse")
def _analyse(job, rpm=3000.0, cylinder="", at=None, trace=None, rate=32000.0):
    from ..studio.analysis import analyse_cylinder
    from ..studio.evaluate import record_cycle

    measured = None
    if trace:
        from ..studio.calibrate import read_measurement

        with tempfile.TemporaryDirectory() as d:
            m = read_measurement(_file(trace, d), rpm=rpm)
        if m.kind != "cycle":
            raise ConfigError("the file needs one column with the crank angle and one with the pressure")
        measured = (m.x, m.y["pressure"])
    job.tell(0.2, "simulating")
    r = simulate(job.raw, None, job.point({**(at or {}), "rpm": rpm}), (), rate, cancel=job.stop)
    job.tell(0.7, "analysing")
    a = analyse_cylinder(r.session, cylinder, cyc=record_cycle(r.session, 3), measured=measured)
    return {**a, "figures": r.figures, "cylinders": chambers(r.session)}


@tool("waves")
def _waves(job, rpm=3000.0, start="", quantity="p", at=None, rate=32000.0):
    from ..studio.acoustics import wave_diagram, way_out
    from ..studio.evaluate import record_cycle

    job.tell(0.2, "simulating")
    r = simulate(job.raw, None, job.point({**(at or {}), **({"rpm": rpm} if rpm else {})}), (), rate, cancel=job.stop)
    names = chambers(r.session)
    way = way_out(r.session.net, start or (names[0] if names else r.session.net.pipes[0].id))
    w = wave_diagram(record_cycle(r.session, 2), way, nx=320, nt=360, quantity=quantity)
    return {**w, "ambient": r.session.net.p if quantity == "p" else None, "way": way, "rpm": r.figures.get("rpm"), "gamma_c": None}


@tool("noise")
def _noise(job, speeds="", mic="", at=None, rate=24000.0):
    from ..studio.acoustics import speed_scan

    v = _speeds(speeds, "1000:6000:250")
    s = speed_scan(job.raw, v, mic, None, job.point(at), rate, cancel=job.stop, progress=lambda i, n, r: job.tell(i / n, f"{i} of {n} speeds", point={"rpm": r["rpm"], "dba": r["dba"], "sone": r["sone"]}))
    return {**s, "spectrum": matrix(s["spectrum"])}


@tool("insertion")
def _insertion(job, element="muffler", speeds="", mic="", at=None):
    from ..studio.acoustics import insertion_loss

    job.tell(0.05, "running the engine with and without it")
    return insertion_loss(job.raw, element, _speeds(speeds, "2000:6000:1000"), mic, None, job.point(at), cancel=job.stop)


@tool("map")
def _map(job, speeds="", loads="", output="bsfc", at=None, rate=20000.0):
    from ..studio.acoustics import contours, performance_map
    from ..studio.charts import nice

    o = Output.of(output)
    point = {k: v for k, v in job.point(at).items() if k != "throttle"}
    m = performance_map(job.raw, _speeds(speeds, "1500:6000:750"), _speeds(loads, "0.15,0.25,0.35,0.5,0.7,1"), None, point, [output], rate, None, job.stop, lambda i, n, r: job.tell(i / n, f"{i} of {n} points"))
    G, y = m["grid"][output] * o.factor, m["bmep"] / 1e5
    g = m["points"][output][np.isfinite(m["points"][output])] * o.factor
    lo, hi = (float(g.min()), float(np.quantile(g, 0.85)) if output == "bsfc" else float(g.max())) if g.size else (0.0, 1.0)
    return {"rpm": m["rpm"], "throttle": m["throttle"], "bmep": y, "grid": matrix(G), "lo": lo, "hi": hi, "label": o.label, "unit": o.unit, "contours": contours(m["rpm"], y, G, nice(lo, hi, 8)), "region": {"x": m["rpm"], "top": m["region"]["top"] / 1e5, "bottom": m["region"]["bottom"] / 1e5},
            "points": {"bmep": m["points"]["bmep"] / 1e5, "value": m["points"][output] * o.factor, "power": m["points"]["power"] / 1e3}}


@tool("report")
def _report(job, rpm=None, at=None, notes=""):
    from ..studio.report import make_report
    from .jobs import RenderJob

    d, url = RenderJob.new_folder()
    make_report(job.live.text, d / "report.html", float(rpm) if rpm else None, None, job.point(at), cancel=job.stop, progress=job.tell, notes=str(notes)[:2000])
    return {"url": f"{url}/report.html", "name": "report.html"}


@tool("compare")
def _compare(job, other="", other_text="", speeds="", outputs=("torque", "bsfc", "dba"), at=None, rate=22000.0):
    """The open model (B) against another description (A)."""
    from ..studio.evaluate import evaluate, parallel
    from ..studio.settings import numbers

    if not other_text and other not in preset_names():  # the window may name examples, not files on the disk
        raise ConfigError(f"there is no built-in example '{str(other)[:60]}'")
    a, b = description(other_text + "\n" if other_text else other)[0], job.raw
    v, point = _speeds(speeds, "2000:6000:1000"), job.point(at)
    n = [{q["path"]: str(q["value"]) for q in numbers(d)} for d in (a, b)]
    jobs = [(d, s) for s in v for d in (a, b)]
    for d in (a, b):
        verify(d, None, {"rpm": v[0]})
    known = [{k for k in point if k in verify(d).net.controls or k in ("throttle", "spark", "lambda")} for d in (a, b)]
    got, done = [None] * len(jobs), 0
    for i, r in parallel(lambda j: evaluate(j[0], None, {**{k: q for k, q in point.items() if k in known[0 if j[0] is a else 1]}, "rpm": j[1]}, outputs, rate, cancel=job.stop), jobs, None, job.stop):
        if isinstance(r, Exception):
            raise r
        got[i], done = r, done + 1
        job.tell(done / len(jobs), f"{done} of {len(jobs)}")
    O = [Output.of(o) for o in outputs]
    return {"names": [str(a.get("name", "A")), str(b.get("name", "B"))], "rpm": v, "different": [[k, n[0].get(k, ""), n[1].get(k, "")] for k in dict.fromkeys([*n[0], *n[1]]) if n[0].get(k) != n[1].get(k)],
            "outputs": [{"id": o.text, "label": o.label, "unit": o.unit, "a": [g[o.text] * o.factor for g in got[::2]], "b": [g[o.text] * o.factor for g in got[1::2]]} for o in O]}
