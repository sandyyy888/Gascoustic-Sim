"""Find the settings that serve a goal best.

    best = optimise(raw, ["exhaust.headers.primary.length=300:900 mm", "engine.intake_valves.closes=35:70 deg"],
                    ["max torque at rpm=3000:6000:1000", "dba <= 95 at rpm=4000", "knock <= 1"])

Goals: ``max X``, ``min X`` (the mean over the listed points counts; ``worst`` in front of X takes the
worst point instead), limits: ``X <= 95``, ``X >= 100 kW`` (kept at every listed point), and a target:
``X ~ 120 Nm``. ``* 2`` at the end gives a goal more weight. Nothing here needs derivatives, so noise,
jumps and failed simulations are tolerated:

* CMA-ES (Hansen 2001) searches the whole range. Its cloud of trial points learns which settings
  belong together. Limits are ranked first: a design that keeps them always beats one that does not.
* Nelder-Mead polishes the best one found.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field

import numpy as np

from ..net.simulation import SimulationError
from ..units import ConfigError, parse
from .evaluate import RATE, Cancelled, Output, check, evaluate, parallel, verify
from .studies import Factor

BAD = 1e9


# --- goals ----------------------------------------------------------------------------------------------
@dataclass
class Goal:
    text: str
    kind: str  # "max", "min", "<=", ">=", "~"
    output: Output
    value: float = 0.0  # SI, for limits and targets
    points: list = field(default_factory=lambda: [{}])  # operating points
    worst: bool = False
    weight: float = 1.0

    @staticmethod
    def of(text) -> "Goal":
        if isinstance(text, Goal):
            return text
        t = str(text).strip()
        body, _, at = t.partition(" at ")
        weight = 1.0
        m = re.search(r"\*\s*([\d.]+)\s*$", at or body)
        if m:
            weight = float(m.group(1))
            at, body = (at[: m.start()], body) if at else ("", body[: m.start()])
        points = [{}]
        for item in filter(None, (q.strip() for q in re.split(r"[;]|,(?=\s*[A-Za-z_]\w*\s*=)", at))):
            f = Factor.of(item)
            points = [{**p, f.name: f.write(v)} for p in points for v in f.values]
        m = re.match(r"^(max|min|maximise|minimise|maximize|minimize)\s+(worst\s+)?(\S+)$", body.strip())
        if m:
            return Goal(t, m.group(1)[:3], Output.of(m.group(3)), 0.0, points, bool(m.group(2)), weight)
        m = re.match(r"^(\S+)\s*(<=|>=|~|<|>)\s*(.+)$", body.strip())
        if m:
            o = Output.of(m.group(1))
            return Goal(t, {"<": "<=", ">": ">="}.get(m.group(2), m.group(2)), o, _value(o, m.group(3)), points, False, weight)
        raise ConfigError(f"cannot read the goal '{t}'. Write for example: max torque at rpm=3000:6000:1000, dba <= 95, power >= 100 kW at rpm=6000")

    def scale(self, base):
        """Size of one natural step, so that goals with different units can be added up."""
        o = self.output
        if o.kind in ("sound", "order") and o.unit.startswith("dB"):
            return 3.0
        return max(abs(self.value) if self.kind not in ("max", "min") else abs(base), 1e-12)


def _value(o, text):
    m = re.match(r"^\s*([-+]?[\d.]+(?:[eE][-+]?\d+)?)\s*(.*?)\s*$", text)
    if not m:
        raise ConfigError(f"cannot read '{text}' as a value for {o.text}")
    if not m.group(2) or m.group(2) in (o.unit, "dB(A)", "dBA"):
        return float(m.group(1)) / (o.factor or 1.0)  # a bare number means the unit that is shown
    for dim in ("torque", "power", "pressure", "temperature", "speed", "angle", "flow", "rpm", "number", "time"):
        try:
            return parse(text, dim)
        except ConfigError:
            continue
    raise ConfigError(f"unknown unit '{m.group(2)}' for {o.text}")


# --- the two search methods -------------------------------------------------------------------------------
def cma_es(evaluate_many, n, start=None, sigma=0.25, budget=300, seed=1, population=0, tol=1e-3, tell=None):
    """Minimise over the unit cube [0, 1]^n. evaluate_many(list of x) returns sortable values: numbers,
    or (broken limits, objective) pairs. When the search has settled and there is budget left, it starts
    again elsewhere with twice as many trial points, to escape a merely local optimum (Auger & Hansen
    2005). Returns (x, value, evaluations)."""
    best, used, lam, k = None, 0, population or 4 + int(3 * math.log(n)), 0
    while used < budget and (k == 0 or budget - used >= 4 * lam):
        begin = start if k == 0 else np.random.default_rng([seed, k]).random(n)
        x, v, m = _cma_once(evaluate_many, n, begin, sigma, budget - used, seed + k, lam, tol,
                            (lambda b, u, s, base=used: tell(b, base + u, s)) if tell else None, k == 0 and start is not None)
        used, k, lam = used + m, k + 1, 2 * lam
        if best is None or v < best[1]:
            best = (x, v)
    return best[0], best[1], used


def _cma_once(evaluate_many, n, start, sigma, budget, seed, lam, tol, tell, first):
    rng = np.random.default_rng(seed)
    mu = lam // 2
    w = math.log(mu + 0.5) - np.log(np.arange(1, mu + 1))
    w /= w.sum()
    mue = 1 / np.sum(w**2)
    cs, ds = (mue + 2) / (n + mue + 5), 1 + 2 * max(0.0, math.sqrt((mue - 1) / (n + 1)) - 1) + (mue + 2) / (n + mue + 5)
    cc = (4 + mue / n) / (n + 4 + 2 * mue / n)
    c1 = 2 / ((n + 1.3) ** 2 + mue)
    cmu = min(1 - c1, 2 * (mue - 2 + 1 / mue) / ((n + 2) ** 2 + mue))
    chi = math.sqrt(n) * (1 - 1 / (4 * n) + 1 / (21 * n * n))
    m, C, ps, pc = (np.full(n, 0.5) if start is None else np.clip(start, 0, 1)), np.eye(n), np.zeros(n), np.zeros(n)
    best, used, gen = None, 0, 0
    while used < budget:
        d, B = np.linalg.eigh(C)
        d = np.sqrt(np.maximum(d, 1e-20))
        X = m + sigma * (rng.standard_normal((lam, n)) * d) @ B.T
        X = 1 - np.abs(1 - np.abs(X) % 2)  # reflect at the borders
        if first:
            X[0], first = m, False  # the present design takes part
        f = evaluate_many(list(X))
        used += len(X)
        order = sorted(range(lam), key=lambda i: f[i])
        if best is None or f[order[0]] < best[1]:
            best = (X[order[0]].copy(), f[order[0]])
        old, m = m, w @ X[order[:mu]]
        y = (m - old) / sigma
        ps = (1 - cs) * ps + math.sqrt(cs * (2 - cs) * mue) * (B @ (B.T @ y / d))
        gen += 1
        h = np.linalg.norm(ps) / math.sqrt(1 - (1 - cs) ** (2 * gen)) < (1.4 + 2 / (n + 1)) * chi
        pc = (1 - cc) * pc + h * math.sqrt(cc * (2 - cc) * mue) * y
        Y = (X[order[:mu]] - old) / sigma
        C = (1 - c1 - cmu) * C + c1 * (np.outer(pc, pc) + (1 - h) * cc * (2 - cc) * C) + cmu * (Y.T * w) @ Y
        C = (C + C.T) / 2
        sigma *= math.exp((cs / ds) * (np.linalg.norm(ps) / chi - 1))
        sigma = min(sigma, 0.6)
        if tell:
            tell(best, used, sigma)
        if sigma * math.sqrt(np.max(np.diag(C))) < tol:
            break
    return best[0], best[1], used


def nelder_mead(evaluate_many, x0, step=0.04, budget=60, tol=2e-4, tell=None):
    """Local polish inside the unit cube (Nelder & Mead 1965)."""
    n = len(x0)
    P = [np.array(x0, float)]
    for i in range(n):
        q = P[0].copy()
        q[i] += step if q[i] + step <= 1 else -step
        P.append(q)
    F = list(evaluate_many(P))
    used = len(P)
    while used < budget:
        o = sorted(range(n + 1), key=lambda i: F[i])
        P, F = [P[i] for i in o], [F[i] for i in o]
        if max(np.abs(P[i] - P[0]).max() for i in range(1, n + 1)) < tol:
            break
        c = np.mean(P[:-1], 0)
        tries = [np.clip(c + a * (c - P[-1]), 0, 1) for a in (1.0, 2.0, 0.5, -0.5)]  # reflect, stretch, shorten outside and inside: all at once
        G = evaluate_many(tries)
        used += len(tries)
        k = min(range(4), key=lambda i: G[i])
        if G[k] < F[-1]:
            P[-1], F[-1] = tries[k], G[k]
        else:
            P = [P[0]] + [P[0] + 0.5 * (q - P[0]) for q in P[1:]]
            F = [F[0], *evaluate_many(P[1:])]
            used += n
        if tell:
            tell((P[int(np.argmin([0]))], min(F)), used, max(np.abs(q - P[0]).max() for q in P))
    k = min(range(n + 1), key=lambda i: F[i])
    return P[k], F[k], used


# --- the optimiser ------------------------------------------------------------------------------------------
@dataclass
class Trial:
    values: list  # in the unit the factor is written in
    results: dict = field(default_factory=dict)  # goal text -> SI value (mean or worst over its points)
    broken: float = 0.0  # how far limits are missed, relative
    score: float = 0.0  # lower is better
    error: str = ""


@dataclass
class Best:
    factors: list
    goals: list
    before: Trial
    after: Trial
    history: list  # every trial in the order it was tried
    raw: dict

    @property
    def overrides(self):
        return {f.name: f.write(v) for f, v in zip(self.factors, self.after.values)}

    def text(self):
        from .studies import _short

        out = [f"  {'setting':40s} {'before':>12s} {'after':>12s}"]
        for f, a, b in zip(self.factors, self.before.values, self.after.values):
            edge = "   at the edge of its range" if min(abs(b - f.span[0]), abs(b - f.span[1])) < 0.01 * (f.span[1] - f.span[0]) else ""
            out.append(f"  {f.name:40s} {_short(a):>12s} {_short(b):>12s} {f.unit}{edge}")
        out.append("")
        for g in self.goals:
            a, b = (t.results.get(g.text) for t in (self.before, self.after))
            show = lambda v: "-" if v is None else _short(v * g.output.factor)  # noqa: E731
            out.append(f"  {g.text:40s} {show(a):>12s} {show(b):>12s} {g.output.unit}")
        if self.after.broken > 1e-9:
            out.append("  No setting inside the ranges keeps all limits; this one comes closest.")
        return "\n".join(out)


class Optimiser:
    def __init__(self, raw, factors, goals, rate=RATE, seed=1):
        self.raw, self.rate, self.seed = raw, float(rate), seed
        self.factors, self.goals = [Factor.of(f) for f in factors], [Goal.of(g) for g in goals]
        if not self.factors or not self.goals:
            raise ConfigError("an optimisation needs settings to change (NAME=FROM:TO UNIT) and at least one goal")
        for f in self.factors:
            if f.span is None or f.span[0] >= f.span[1]:
                raise ConfigError(f"'{f.name}' needs a range from:to")
        self.points = []  # every operating point once, with everything that has to be read there
        for g in self.goals:
            for p in g.points:
                k = json.dumps(p, sort_keys=True, default=str)
                q = next((q for q in self.points if q[0] == k), None)
                if q is None:
                    self.points.append(q := (k, p, []))
                if g.output.text not in q[2]:
                    q[2].append(g.output.text)
        for edge in (0, 1):
            for _, p, _ in self.points:
                verify(raw, {f.name: f.write(f.span[edge]) for f in self.factors}, p)
        self.history, self.memory, self.base = [], {}, None

    def value(self, u):  # from the unit cube to numbers with four significant digits of the range
        out = []
        for x, f in zip(u, self.factors):
            w = f.span[1] - f.span[0]
            v = f.span[0] + float(min(max(x, 0.0), 1.0)) * w
            out.append(float(f"{v:.{max(1, 5 + max(0, math.ceil(math.log10(max(abs(v), 1e-30) / w))))}g}"))
        return out

    def judge(self, t: Trial, got):
        """Turn the readings of one design into limits kept and a score."""
        t.score = 0.0
        for g in self.goals:
            y = [got[json.dumps(p, sort_keys=True, default=str)][g.output.text] for p in g.points]
            if any(v is None or v != v for v in y):
                t.broken, t.score, t.error = BAD, BAD, t.error or f"{g.output.text} has no value"
                return t
            if g.kind in ("max", "min"):
                v = (min(y) if g.kind == "max" else max(y)) if g.worst else float(np.mean(y))
                t.score += g.weight * (-v if g.kind == "max" else v) / g.scale(self.base.results[g.text] if self.base else v)
            elif g.kind == "~":
                v = float(np.mean(y))
                t.score += g.weight * float(np.mean([((q - g.value) / g.scale(0)) ** 2 for q in y]))
            else:
                v = max(y) if g.kind == "<=" else min(y)
                miss = (v - g.value if g.kind == "<=" else g.value - v) / g.scale(0)
                t.broken += max(miss, 0.0) * g.weight
            t.results[g.text] = v
        return t

    def many(self, designs, workers=None, cancel=None, tell=None):
        """Simulate several designs side by side; returns their Trials."""
        new = [d for d in dict.fromkeys(map(tuple, designs)) if d not in self.memory]
        jobs = [(d, p) for d in new for p in self.points]
        got, bad = {d: {} for d in new}, {}

        def work(job):
            d, (k, p, outputs) = job
            if d in bad:
                return None
            try:
                return evaluate(self.raw, {f.name: f.write(v) for f, v in zip(self.factors, d)}, p, outputs, self.rate, smooth=True, cancel=cancel)
            except (ConfigError, SimulationError, ValueError) as e:
                bad[d] = str(e)
                return None

        for i, r in parallel(work, jobs, workers, cancel):
            if isinstance(r, Exception):
                raise r
            got[jobs[i][0]][jobs[i][1][0]] = r
            if tell:
                tell()
        for d in new:
            t = Trial(list(d))
            if d in bad:
                t.broken, t.score, t.error = BAD, BAD, bad[d]
            else:
                self.judge(t, got[d])
            self.memory[d] = t
            self.history.append(t)
        return [self.memory[tuple(d)] for d in designs]

    def run(self, budget=120, workers=None, cancel=None, progress=None, polish=True) -> Best:
        """budget: number of designs to simulate. progress(done, budget, best trial so far)."""
        from . import settings

        now = []
        for f in self.factors:  # the present design; a setting that is not written down starts in the middle
            v = settings.amount(settings.get(self.raw, f.name)) if any(c in f.name for c in ".[") else None
            unit_ok = v is not None and (v[1] == f.unit or not v[1] or not f.unit)
            if v is not None and not unit_ok:
                v = (_convert(v[0], v[1], f.unit), f.unit)
            now.append(v[0] if v is not None else 0.5 * (f.span[0] + f.span[1]))
        self.base = None
        before = self.many([now], workers, cancel)[0]
        if before.error:
            raise ConfigError(f"the present design cannot be simulated: {before.error}")
        self.base, self.memory, self.history = before, {}, []
        self.judge(before, self._reread(before))
        self.memory[tuple(now)] = before
        self.history = [before]
        u0 = np.array([(v - f.span[0]) / (f.span[1] - f.span[0]) for v, f in zip(now, self.factors)])

        def best():
            return min(self.history, key=lambda t: (t.broken, t.score))

        def many(us):
            r = self.many([self.value(u) for u in us], workers, cancel)
            if progress:
                progress(min(len(self.history), budget), budget, best())
            return [(t.broken, t.score) for t in r]

        n = len(self.factors)
        local = min(max(8 * n, 12), budget // 3) if polish else 0
        try:
            size = max(4 + int(3 * math.log(n)), min(2 * _cores(workers), 4 * n + 4))
            cma_es(many, n, np.clip(u0, 0, 1), 0.3, max(budget - local - len(self.history), size), self.seed, size, 2e-3)
            if polish:
                b = best()
                nelder_mead(many, np.array([(v - f.span[0]) / (f.span[1] - f.span[0]) for v, f in zip(b.values, self.factors)]), 0.03, local, 1e-3)
        except Cancelled:
            if len(self.history) < 2:
                raise
        check(None)
        return Best(self.factors, self.goals, before, best(), self.history, self.raw)

    def _reread(self, t):
        """Readings of the present design again, now that the scales are known."""
        got = {k: {} for k, _, _ in self.points}
        for g in self.goals:
            for p in g.points:
                got[json.dumps(p, sort_keys=True, default=str)][g.output.text] = t.results[g.text]
        t.broken, t.score = 0.0, 0.0
        return got


def _cores(workers):
    from .evaluate import workers as count

    return count(workers)


def _convert(x, a, b):
    from ..units import UNITS

    for dim, table in UNITS.items():
        if a.lower() in table and b.lower() in table:
            return parse(f"{x} {a}", dim) / parse(f"1 {b}", dim) if not isinstance(table[b.lower()], tuple) else x
    return x


def optimise(raw, factors, goals, budget=120, workers=None, rate=RATE, seed=1, cancel=None, progress=None, polish=True) -> Best:
    return Optimiser(raw, factors, goals, rate, seed).run(budget, workers, cancel, progress, polish)
