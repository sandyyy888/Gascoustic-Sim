"""Parameter studies: change any settings or live controls systematically and collect the results.

    study = Study(raw, ["engine.bore=82:90:2 mm", "rpm=2000,4000,6000"], ["torque", "dba"])
    table = study.run(file="bore.json", progress=print)
    table.save_csv("bore.csv")

Three plans: "grid" runs every combination, "one" changes one thing at a time around the present
values (what matters most?), "random" spreads a chosen number of points evenly over the whole space
(Latin hypercube). A study that was interrupted continues where it stopped when it is given the same
file again.
"""
from __future__ import annotations

import csv
import hashlib
import itertools
import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..net.simulation import SimulationError
from ..units import ConfigError
from . import settings
from .evaluate import RATE, Output, check, evaluate, parallel, verify

LIMIT = 20000  # points; more is a typing mistake


# --- factors -------------------------------------------------------------------------------------------
@dataclass
class Factor:
    """Something that is varied, with the values it takes (numbers in the unit it is written in)."""

    name: str
    values: list
    unit: str = ""
    span: tuple | None = None  # (lowest, highest) for random plans

    @staticmethod
    def of(text) -> "Factor":
        """"engine.bore=82:90:2 mm" (from:to:step), "engine.bore=82:90/5 mm" (five values),
        "rpm=2000,4000,6000" or "engine.fuel=gasoline,e85"."""
        if isinstance(text, Factor):
            return text
        name, eq, spec = str(text).partition("=")
        name, spec = name.strip(), spec.strip()
        if not eq or not name or not spec:
            raise ConfigError(f"'{text}': write what to vary as NAME=FROM:TO:STEP UNIT, for example engine.bore=82:90:2 mm, or NAME=A,B,C")
        num = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
        m = re.match(rf"^({num})\s*:\s*({num})(?:\s*:\s*({num})|\s*/\s*(\d+))?\s*([^\d\s:/,][^:,]*)?$", spec)
        if m:
            a, b, unit = float(m.group(1)), float(m.group(2)), (m.group(5) or "").strip()
            if m.group(4):
                v = np.linspace(a, b, max(int(m.group(4)), 1))
            elif m.group(3):
                step = abs(float(m.group(3))) * (1 if b >= a else -1)
                if step == 0 or abs((b - a) / step) > LIMIT:
                    raise ConfigError(f"'{text}': the step does not fit the range")
                v = a + step * np.arange(int(math.floor((b - a) / step + 1e-9)) + 1)
            else:
                v = np.array([a, b])
            return Factor(name, [float(f"{x:.10g}") for x in v], unit, (min(a, b), max(a, b)))
        parts = [p.strip() for p in spec.split(",") if p.strip()]
        got = [settings.amount(p) for p in parts]
        if all(g is not None for g in got):
            unit = next((g[1] for g in reversed(got) if g[1]), "")
            if any(g[1] not in ("", unit) for g in got):
                raise ConfigError(f"'{text}': use one unit for all values")
            v = [g[0] for g in got]
            return Factor(name, v, unit, (min(v), max(v)))
        return Factor(name, parts)

    @property
    def label(self):
        return f"{self.name} [{self.unit}]" if self.unit else self.name

    def write(self, value):
        """The way a value goes into the description."""
        return settings.written(value, self.unit) if isinstance(value, (int, float)) else value


def around(raw, name, change=0.1) -> Factor:
    """A factor that goes from a little below to a little above the present value of a setting."""
    v = settings.amount(settings.get(raw, name))
    if v is None:
        raise ConfigError(f"'{name}' has no number in the description to vary" + settings.hint(raw, name))
    d = abs(v[0]) * change or change
    return Factor(name, [v[0] - d, v[0], v[0] + d], v[1], (v[0] - d, v[0] + d))


# --- results --------------------------------------------------------------------------------------------
@dataclass
class Table:
    """Results of a study: one row per simulated point."""

    factors: list
    outputs: list
    rows: list = field(default_factory=list)  # {"x": [...], "y": [... SI], "error": text}
    title: str = ""

    def column(self, name) -> np.ndarray:
        """All values of a factor (as varied) or an output (in the unit shown)."""
        for i, f in enumerate(self.factors):
            if f.name == name:
                return np.array([r["x"][i] for r in self.rows])
        o = Output.of(name)
        for i, q in enumerate(self.outputs):
            if q.text == o.text:
                return np.array([math.nan if r.get("error") or r["y"][i] is None else r["y"][i] * q.factor for r in self.rows], float)
        raise KeyError(name)

    def best(self, output, highest=True) -> dict | None:
        y = self.column(output)
        if not np.isfinite(y).any():
            return None
        return self.rows[int(np.nanargmax(y) if highest else np.nanargmin(y))]

    def head(self):
        return [f.label for f in self.factors] + [f"{o.label} [{o.unit}]" if o.unit else o.label for o in self.outputs]

    def lines(self):
        for r in self.rows:
            y = [math.nan] * len(self.outputs) if r.get("error") else [math.nan if v is None else v * o.factor for v, o in zip(r["y"], self.outputs)]
            yield [*r["x"], *y]

    def save_csv(self, file):
        failed = any(r.get("error") for r in self.rows)
        with open(file, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(self.head() + (["problem"] if failed else []))
            for r, ln in zip(self.rows, self.lines()):
                w.writerow([f"{v:.7g}" if isinstance(v, float) else v for v in ln] + ([r.get("error", "")] if failed else []))

    def text(self) -> str:
        """A table for the terminal."""
        rows = [self.head()] + [[_short(v) for v in ln] for ln in self.lines()]
        w = [max(len(str(r[i])) for r in rows) for i in range(len(rows[0]))]
        return "\n".join("  " + "  ".join(str(v).rjust(k) for v, k in zip(r, w)) for r in rows)

    # --- what matters? ---------------------------------------------------------------------------------
    def effects(self) -> dict:
        """For every output: how much each factor changes it over its whole range, and how well a
        straight-line model explains all points (1 = perfectly)."""
        num = [i for i, f in enumerate(self.factors) if f.span and f.span[1] > f.span[0]]
        ok = [r for r in self.rows if not r.get("error")]
        out = {}
        if not num or len(ok) < len(num) + 1:
            return out
        X = np.array([[(r["x"][i] - self.factors[i].span[0]) / (self.factors[i].span[1] - self.factors[i].span[0]) - 0.5 for i in num] for r in ok], float)
        A = np.column_stack([np.ones(len(X)), X])
        for k, o in enumerate(self.outputs):
            y = np.array([math.nan if r["y"][k] is None else r["y"][k] * o.factor for r in ok], float)
            g = np.isfinite(y)
            if g.sum() < len(num) + 1:
                continue
            c, *_ = np.linalg.lstsq(A[g], y[g], rcond=None)
            res, tot = np.sum((y[g] - A[g] @ c) ** 2), np.sum((y[g] - y[g].mean()) ** 2)
            out[o.text] = {"mean": float(c[0]), "fit": float(1 - res / tot) if tot > 1e-12 * max(c[0] ** 2, 1e-300) else 1.0,
                           "effects": sorted(((self.factors[i].name, float(e)) for i, e in zip(num, c[1:])), key=lambda q: -abs(q[1]))}
        return out


def _short(v):
    if isinstance(v, str):
        return v
    if v != v:
        return "-"
    a = abs(v)
    return f"{v:.0f}" if a >= 1000 else f"{v:.1f}" if a >= 100 else f"{v:.2f}" if a >= 1 else f"{v:.4g}"


# --- plans ----------------------------------------------------------------------------------------------
def grid(factors) -> list[list]:
    n = math.prod(len(f.values) for f in factors)
    if n > LIMIT:
        raise ConfigError(f"that would be {n:,} simulations; reduce the number of values or use a random plan")
    return [list(p) for p in itertools.product(*(f.values for f in factors))]


def one_at_a_time(factors) -> list[list]:
    """The middle of everything, then each factor through its values with the others in the middle."""
    mid = [f.values[len(f.values) // 2] for f in factors]
    out = [mid]
    for i, f in enumerate(factors):
        out += [[*mid[:i], v, *mid[i + 1:]] for v in f.values if v != mid[i]]
    return out


def latin_hypercube(factors, n, seed=1, tries=60) -> list[list]:
    """n points, evenly spread: along every single factor each n-th of the range is used once. Of
    several random arrangements the one with the most distant neighbours is taken."""
    rng, d, best = np.random.default_rng(seed), len(factors), None
    if any(f.span is None for f in factors):
        raise ConfigError("a random plan needs ranges, for example engine.bore=80:90 mm")
    for _ in range(tries if n <= 400 else 1):
        u = (np.argsort(rng.random((d, n)), axis=1).T + rng.random((n, d))) / n
        gap = min((np.sort(np.sum((u - p) ** 2, 1))[1] for p in u), default=0) if n > 1 and n <= 400 else 0
        if best is None or gap > best[0]:
            best = (gap, u)
    return [[f.span[0] + float(x) * (f.span[1] - f.span[0]) for f, x in zip(factors, row)] for row in best[1]]


PLANS = ("grid", "one", "random")


# --- running them ---------------------------------------------------------------------------------------
class Study:
    def __init__(self, raw, factors, outputs=("torque", "power"), plan="grid", points=50, at=None, rate=RATE, seed=1, title=""):
        self.raw, self.rate, self.at, self.title = raw, float(rate), dict(at or {}), title or str(raw.get("name", ""))
        self.factors = [Factor.of(f) for f in factors]
        self.outputs = [Output.of(o) for o in outputs]
        if not self.factors or not self.outputs:
            raise ConfigError("a study needs something to vary and something to read")
        names = [f.name for f in self.factors]
        if len(set(names)) < len(names):
            raise ConfigError("the same setting is varied twice")
        for i in (0, -1):  # a clear message now instead of after an hour
            verify(raw, {f.name: f.write(f.values[i]) for f in self.factors}, self.at)
        if plan not in PLANS:
            raise ConfigError(f"unknown plan '{plan}' (use {', '.join(PLANS)})")
        self.plan = grid(self.factors) if plan == "grid" else one_at_a_time(self.factors) if plan == "one" else latin_hypercube(self.factors, min(max(int(points), 2), LIMIT), seed)
        self.key = hashlib.sha256(json.dumps([raw, names, [f.unit for f in self.factors], [o.text for o in self.outputs], self.at, self.rate],
                                             sort_keys=True, default=str).encode()).hexdigest()[:16]

    def table(self, rows) -> Table:
        return Table(self.factors, self.outputs, rows, self.title)

    def one(self, x, cancel=None) -> dict:
        change = {f.name: f.write(v) for f, v in zip(self.factors, x)}
        try:
            r = evaluate(self.raw, change, self.at, self.outputs, self.rate, cancel=cancel)
            return {"x": x, "y": [None if v != v else v for v in (r[o.text] for o in self.outputs)]}
        except (ConfigError, SimulationError, ValueError) as e:  # one impossible point must not end the study
            return {"x": x, "y": [], "error": str(e)}

    def run(self, file=None, workers=None, cancel=None, progress=None) -> Table:
        """Simulate all points. `file` (.json) stores each result at once and lets an interrupted study
        continue. progress(done, total, row) is called after every point."""
        have = {}
        if file and Path(file).exists():
            old = json.loads(Path(file).read_text(encoding="utf-8"))
            if old.get("key") == self.key:
                have = {json.dumps(r["x"]): r for r in old["rows"]}
            else:
                raise ConfigError(f"{file} belongs to a different study; choose another file name")
        rows = [have.get(json.dumps(x)) for x in self.plan]
        todo = [i for i, r in enumerate(rows) if r is None]
        done = len(rows) - len(todo)
        for k, r in parallel(lambda i: self.one(self.plan[i], cancel), todo, workers, cancel):
            if isinstance(r, Exception):
                raise r
            rows[todo[k]] = r
            done += 1
            if file:
                self.save(file, [q for q in rows if q])
            if progress:
                progress(done, len(rows), r)
        check(cancel)
        return self.table(rows)

    def save(self, file, rows):
        d = {"format": "gascoustic study 1", "key": self.key, "title": self.title, "at": self.at,
             "factors": [{"name": f.name, "unit": f.unit, "values": f.values, "span": f.span} for f in self.factors],
             "outputs": [{"name": o.text, "label": o.label, "unit": o.unit, "factor": o.factor} for o in self.outputs], "rows": rows}
        tmp = Path(f"{file}.part")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        os.replace(tmp, file)  # never leaves a half-written file behind


def load_table(file) -> Table:
    d = json.loads(Path(file).read_text(encoding="utf-8"))
    if not str(d.get("format", "")).startswith("gascoustic study"):
        raise ConfigError(f"{file} is not a stored study")
    out = [Output.of(o["name"]) for o in d["outputs"]]
    for o, q in zip(out, d["outputs"]):
        o.label, o.unit, o.factor = q["label"], q["unit"], q["factor"]
    return Table([Factor(f["name"], f["values"], f["unit"], tuple(f["span"]) if f["span"] else None) for f in d["factors"]], out, d["rows"], d["title"])
