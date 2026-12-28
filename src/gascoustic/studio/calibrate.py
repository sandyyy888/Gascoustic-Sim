"""Compare a simulation with measurements, and fit uncertain settings to them.

    data = read_measurement("dyno.csv")                       # rpm, torque, power... any order and unit
    print(compare(raw, [data]).text())
    fit = calibrate(raw, [data], ["engine.friction.constant=0.2:0.7 bar", "engine.combustion.efficiency=0.85:1"])
    print(fit.text())

Measurements that can be used, also several together:

* curves over engine speed (torque, power, mean pressure, volumetric efficiency, consumption, noise...),
* cylinder or pipe pressure over crank angle at one speed,
* any probe over time,
* a sound recording (WAV) with its engine speed: the levels of the engine orders are compared.

Fitting is a Levenberg-Marquardt least-squares search with bounds and a robust loss, so that single bad
readings do not pull the result away. The report says how certain each value is, and which settings the
data cannot tell apart. A good fit proves that the model *can* reproduce the data, not that it is right:
keep some measurements back and check against them.
"""
from __future__ import annotations

import csv
import io
import math
import re
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..net.simulation import SimulationError
from ..units import UNITS as DIMS
from ..units import ConfigError, parse
from . import settings
from .evaluate import RATE, Output, check, evaluate, parallel, place_id, record_cycle, start, verify
from .studies import Factor, _short

# column names people use -> (what it is, kind of unit, unit if none is given)
COLUMNS = [
    (r"^(engine ?)?(speed|rpm|n|revs|drehzahl)$|^engine speed", "rpm", "rpm", "rpm"),
    (r"^(brake ?|corrected ?|engine ?)*(torque|tq|trq|drehmoment|md)$", "torque", "torque", "nm"),
    (r"^(brake ?|corrected ?|engine ?|wheel ?)*(power|leistung|pe|bhp|hp|kw)$", "power", "power", "kw"),
    (r"^(bmep|brake mean effective pressure|pme)$", "bmep", "pressure", "bar"),
    (r"^(imep|pmi)$", "imep", "pressure", "bar"),
    (r"^(fmep|pmr)$", "fmep", "pressure", "bar"),
    (r"^(ve|vol\.? ?eff\.?|volumetric efficiency|liefergrad)$", "ve", "number", "%"),
    (r"^(bsfc|be|specific consumption|fuel per kwh)$", "bsfc", "bsfc", "g/kwh"),
    (r"^(fuel|fuel flow|fuel mass flow)$", "fuel_kg_h", "fuel", "kg/h"),
    (r"^(pmax|peak (cylinder )?pressure|p ?max)$", "pmax", "pressure", "bar"),
    (r"^(ca50|mfb50|50 ?% burned)$", "ca50", "angle", "deg"),
    (r"^(spark|ignition|ignition timing|spark advance|zuendwinkel)$", "spark", "angle", "deg"),
    (r"^(noise|level|dba|db\(a\)|sound level|laeq)$", "dba", "level", "db"),
    (r"^(crank|crank ?angle|ca|angle|theta|deg|kurbelwinkel)$", "angle", "angle", "deg"),
    (r"^(time|t|zeit)$", "time", "time", "s"),
    (r"^(cyl(inder)? ?\d* ?(pressure|p)|pcyl\d*|p_?cyl\d*|p|pressure|druck)$", "pressure", "pressure", "bar"),
]
LOOSE = {"bsfc": {"g/kwh": 1.0, "g/kw-h": 1.0, "lb/hp-h": 608.2774, "lb/hph": 608.2774, "lb/bhp-hr": 608.2774}, "fuel": {"kg/h": 1.0, "g/s": 3.6, "lb/h": 0.45359237},
         "level": {"db": 1.0, "dba": 1.0, "db(a)": 1.0}}
SI = {"power": 1.0, "ve": 1.0}


@dataclass
class Measurement:
    """What was measured: `x` against one or more columns `y` (all SI)."""

    kind: str  # "curve" over rpm, "cycle" over crank angle, "time", "sound"
    x: np.ndarray
    y: dict  # what -> values
    name: str = ""
    point: dict = field(default_factory=dict)  # operating point for cycle/time/sound, extra controls for curves
    place: str = ""  # probe or microphone for cycle/time/sound
    error: dict = field(default_factory=dict)  # what -> standard deviation (SI); default 2 % of the largest value
    absolute: bool = True  # False: a pressure without a reliable zero, or a sound without a calibrated level
    weight: float = 1.0

    def sigma(self, what):
        if what in self.error:
            return max(self.error[what], 1e-12)
        if self.kind == "sound":
            return 3.0  # dB
        v = self.y[what]
        return max(0.02 * float(np.nanmax(np.abs(v))), 1e-12)


# --- reading files ------------------------------------------------------------------------------------------
def _unit_of(text):
    m = re.search(r"[\[(]\s*([^\])]*?)\s*[\])]\s*$", text)
    if m and m.group(1).lower() not in ("a",):
        return text[: m.start()].strip(), m.group(1).strip()
    m = re.match(r"^(.*?)[,_/ ]+(nm|kw|hp|ps|bar|kpa|rpm|deg|lb-?ft|psi|ms|s|g/kwh|%|1/min)$", text.strip(), re.I)
    return (m.group(1).strip(), m.group(2)) if m and m.group(1) else (text.strip(), "")


def _known(name, unit):
    n = re.sub(r"[_\-]+", " ", name.strip().lower())
    for pattern, what, dim, default in COLUMNS:
        if re.search(pattern, n):
            if what == "power" and not unit and n.split()[-1] in ("bhp", "hp", "kw"):
                unit = n.split()[-1]
            return what, dim, unit or default
    return None


def _si(values, dim, unit, where):
    u = unit.lower().replace(" ", "").replace("²", "2").replace("³", "3")
    if dim in LOOSE:
        if u not in LOOSE[dim]:
            raise ConfigError(f"{where}: unknown unit '{unit}' (use {', '.join(LOOSE[dim])})")
        return values * LOOSE[dim][u]
    if dim == "number":
        return values * (0.01 if u == "%" else 1.0)
    if u not in DIMS[dim]:
        raise ConfigError(f"{where}: unknown unit '{unit}' (use {', '.join(DIMS[dim])})")
    f = DIMS[dim][u]
    return values * f[0] + f[1] if isinstance(f, tuple) else values * f


def read_table(source) -> tuple[list[str], np.ndarray]:
    """(column names, numbers) of a CSV or text table. Understands comma, semicolon, tab or blanks between
    the columns, decimal commas, lines of comments in front and a separate line of units."""
    text = Path(source).read_text(encoding="utf-8-sig", errors="replace") if "\n" not in str(source) else str(source)
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith(("#", "//", "%"))]
    if not lines:
        raise ConfigError("the file is empty")
    body = lines[len(lines) // 2:][:20]
    sep = next((s for s in ("\t", ";") if all(s in ln for ln in body)), None)
    comma = sep is not None and any(re.search(r"\d,\d", ln) for ln in lines) and not any(re.search(r"\d\.\d", ln) for ln in body)
    if sep is None:
        sep = "," if all("," in ln for ln in body) else None

    def cells(ln):
        c = next(csv.reader(io.StringIO(ln), delimiter=sep)) if sep else ln.split()
        return [q.strip() for q in c]

    def number(q):
        try:
            return float(q.replace(",", ".") if comma else q)
        except ValueError:
            return math.nan

    rows = [cells(ln) for ln in lines]
    first = next((i for i, r in enumerate(rows) if sum(number(q) == number(q) for q in r) >= max(1, len(r) / 2) and len(r) == len(rows[-1])), None)
    if first is None:
        raise ConfigError("no rows of numbers found in the file")
    head = [f"column {i + 1}" for i in range(len(rows[first]))]
    above = [r for r in rows[:first] if len(r) == len(head)]
    if above:
        head = list(above[-1])
        if len(above) > 1 and sum(_known(*_unit_of(q)) is not None for q in above[-2]) > sum(_known(*_unit_of(q)) is not None for q in above[-1]):
            head = [f"{a} [{b.strip('[]() ')}]" if b.strip("[]() ") else a for a, b in zip(above[-2], above[-1])]  # names, then a line of units
    data = np.array([[number(q) for q in r] for r in rows[first:] if len(r) == len(head)], float)
    return head, data


def read_measurement(source, name="", columns=None, rpm=None, place="", error=None, **point) -> Measurement:
    """Read a file. `columns` can say what a column means if its name does not: {"T3": "exhaust1:30mm:temperature [degC]"}.
    `rpm` (and other live controls) give the operating point of a pressure trace or a recording."""
    if str(source).lower().endswith(".wav"):
        return read_sound(source, rpm, place, name, **point)
    head, data = read_table(source)
    got = {}
    for i, h in enumerate(head):
        label, unit = _unit_of((columns or {}).get(h, h))
        known = _known(label, unit)
        if known:
            what, dim, u = known
            values = _si(data[:, i], dim, u, h)
        elif columns and h in columns or ":" in label:
            o = Output.of(label if label.rpartition(":")[2] in ("mean", "min", "max", "swing", "rms") else label + ":mean")
            q = o.place.split(":")[-1]
            dim = {"temperature": "temperature", "velocity": "speed", "mass_flow": "flow", "density": "number", "mach": "number"}.get(q, "pressure")
            what, values = o.text, _si(data[:, i], dim, unit or {"temperature": "k", "speed": "m/s", "flow": "kg/s", "pressure": "bar"}.get(dim, ""), h)
        else:
            continue
        got.setdefault(what, values)
    title = name or (Path(source).stem if "\n" not in str(source) else "measurement")
    live = {**({"rpm": rpm} if rpm is not None else {}), **point}
    for axis, kind in (("rpm", "curve"), ("angle", "cycle"), ("time", "time")):
        if axis in got and len(got) > 1 and not (axis == "rpm" and ("angle" in got or "time" in got)):
            if kind != "curve" and "rpm" not in live and "rpm" in got:
                live["rpm"] = float(np.nanmean(got["rpm"]))
            x, y = got[axis], {k: v for k, v in got.items() if k not in ("rpm", "angle", "time")}
            keep = np.isfinite(x)
            if not y:
                break
            return Measurement(kind, x[keep], {k: v[keep] for k, v in y.items()}, title, live, place, dict(error or {}))
    raise ConfigError(f"{title}: found the columns {', '.join(head)}, but not what is needed: engine speed, crank angle or time, and at least one "
                      "measured quantity such as 'Torque [Nm]' or 'Pressure [bar]'")


def read_wav(file):
    """(samples of the first channel as fractions of full scale, rate)."""
    data = Path(file).read_bytes()
    try:
        with wave.open(str(file)) as w:
            n, b, r, raw = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.readframes(w.getnframes())
        if b == 3:
            q = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
            x = ((q[:, 0] << 8) | (q[:, 1] << 16) | (q[:, 2] << 24)) / 2147483648.0
        else:
            x = np.frombuffer(raw, {1: "u1", 2: "<i2", 4: "<i4"}[b]).astype(float)
            x = (x - 128) / 128 if b == 1 else x / 2.0 ** (8 * b - 1)
        return x.reshape(-1, n)[:, 0], r
    except wave.Error:  # 32-bit float files, as written by "render --bits 32"
        at, fmt = 12, None
        while at + 8 <= len(data):
            k, size = data[at: at + 4], int.from_bytes(data[at + 4: at + 8], "little")
            if k == b"fmt ":
                fmt = np.frombuffer(data[at + 8: at + 24], "<u2")
            if k == b"data" and fmt is not None and fmt[0] == 3:
                return np.frombuffer(data[at + 8: at + 8 + size], "<f4").reshape(-1, int(fmt[1]))[:, 0].astype(float), int(fmt[2])
            at += 8 + size + size % 2
        raise ConfigError(f"{file}: this kind of WAV file is not supported (use 16, 24 or 32 bit PCM)") from None


ORDERS = np.arange(0.5, 20.01, 0.5)


def read_sound(file, rpm, place="", name="", pascal=None, **point) -> Measurement:
    """A recording at constant engine speed. `pascal`: sound pressure of digital full scale, if known;
    without it only the shape of the spectrum is compared, not the level."""
    if rpm is None:
        raise ConfigError("a sound recording needs its engine speed (rpm)")
    from .sound import orders

    x, rate = read_wav(file)
    rpm = float(parse(rpm, "rpm", "rpm"))
    o, db = orders(x * (pascal or 1.0), rate, rpm, ORDERS[-1])
    return Measurement("sound", o, {"orders": db}, name or Path(file).stem, {"rpm": rpm, **point}, place, {}, pascal is not None)


# --- simulating what was measured -----------------------------------------------------------------------------
def simulate_like(raw, overrides, m: Measurement, rate=RATE, cancel=None, job=None):
    """The simulated counterpart of a measurement: {what: values at m.x}. `job` limits a curve to one speed."""
    if m.kind == "curve":
        what = list(m.y)
        idx = range(len(m.x)) if job is None else [job]
        out = {k: np.full(len(m.x), math.nan) for k in what}
        for i in idx:
            r = evaluate(raw, overrides, {**m.point, "rpm": float(m.x[i])}, what, rate, smooth=True, cancel=cancel)
            for k in what:
                out[k][i] = r[k]
        return out
    if m.kind == "sound":
        from .evaluate import simulate
        from .sound import orders

        run = simulate(raw, overrides, m.point, (), rate, 4, 0.4, True, cancel)
        return {"orders": orders(run.sound(m.place), run.rate, run.rpm, ORDERS[-1])[1]}
    from .evaluate import chambers

    project, s = start(raw, overrides, m.point, (), rate, True)
    s.warm_up()
    check(cancel)
    cyl = m.place or (chambers(s)[0] if project.kind == "engine" else "")
    if not cyl:
        raise ConfigError(f"{m.name}: say where this was measured (a probe, PIPE:X or a node)")
    if m.kind == "cycle":
        c = record_cycle(s, 2, () if cyl in chambers(s) else (cyl,))
        ref = cyl if cyl in chambers(s) else chambers(s)[0]
        P = s.net.meta["period"]
        th, y = c.theta(ref) % P, s.probe_signal(c.block, place_id(s.net, cyl))[0]
        o = np.argsort(th)
        th, y = np.concatenate([th[o] - P, th[o], th[o] + P]), np.tile(y[o], 3)
        k = max(1, len(o) // 1440)
        kernel = np.ones(k) / k
        return {w: np.interp(m.x % P, th, np.convolve(y, kernel, "same")) for w in m.y}
    place_id(s.net, cyl)
    s.sim.set_probes()
    b = s.run(float(m.x.max() - m.x.min()) + 2 / rate)
    y = s.probe_signal(b, cyl)[0]
    return {w: np.interp(m.x - m.x.min(), np.arange(len(y)) / rate, y) for w in m.y}


def residuals(m: Measurement, sim: dict) -> np.ndarray:
    """(simulated - measured) / uncertainty for every reading."""
    out = []
    for what, y in m.y.items():
        d = np.asarray(sim[what], float) - y
        if not m.absolute:  # only the shape counts
            loud = y > np.nanmax(y) - 40 if m.kind == "sound" else np.ones(len(y), bool)
            d = d - np.nanmedian(d[loud])
        if m.kind == "sound":
            d = np.where(y > np.nanmax(y) - 40, d, math.nan)  # orders 40 dB below the loudest are masked by other noise
        w = math.sqrt(m.weight / max(np.isfinite(d).sum(), 1)) * math.sqrt(min(np.isfinite(d).sum(), 60))  # a trace of a thousand points counts like sixty
        out.append(np.nan_to_num(d / m.sigma(what), nan=0.0) * w)
    return np.concatenate(out)


def residuals_tags(data) -> list:
    """Which reading each residual belongs to: (measurement, quantity, index)."""
    return [(m, what, i) for m in data for what, y in m.y.items() for i in range(len(y))]


# --- comparing --------------------------------------------------------------------------------------------------
@dataclass
class Match:
    """How well one measured quantity is met."""

    name: str
    what: str
    x: np.ndarray
    measured: np.ndarray
    simulated: np.ndarray
    kind: str
    absolute: bool = True

    @property
    def output(self):
        if self.kind == "curve":
            return Output.of(self.what)
        return Output(self.what, "", self.what, label="Level of engine orders" if self.kind == "sound" else "Pressure" if self.what == "pressure" else self.what,
                      unit="dB" if self.kind == "sound" else "bar", factor=1.0 if self.kind == "sound" else 1e-5)

    def numbers(self):
        """bias and scatter in the unit shown, rms error in % of the measured mean, R squared."""
        g = np.isfinite(self.measured) & np.isfinite(self.simulated)
        a, b = self.measured[g] * self.output.factor, self.simulated[g] * self.output.factor
        if self.kind == "sound":
            k = a > a.max() - 40
            a, b = a[k], b[k] - (0 if self.absolute else np.median(b[k] - a[k]))
        d = b - a
        var = np.sum((a - a.mean()) ** 2)
        mean = np.mean(np.abs(a))
        return {"bias": float(d.mean()), "rms": float(np.sqrt(np.mean(d**2))), "percent": float(100 * np.sqrt(np.mean(d**2)) / mean) if mean else math.nan,
                "worst": float(d[np.argmax(np.abs(d))]), "r2": float(1 - np.sum(d**2) / var) if var > 0 else math.nan, "n": int(g.sum())}


@dataclass
class Comparison:
    matches: list

    def text(self):
        out = [f"  {'measurement':22s} {'quantity':34s} {'mean error':>12s} {'rms error':>11s} {'rms':>7s} {'worst':>10s} {'R2':>6s}"]
        for m in self.matches:
            q, u = m.numbers(), m.output.unit
            pc = "" if u.startswith("dB") else f"{q['percent']:.1f}%"
            out.append(f"  {m.name[:22]:22s} {m.output.label[:34]:34s} {q['bias']:>+9.2f} {u:<3s}{q['rms']:>8.2f} {u:<3s}{pc:>7s} {q['worst']:>+10.2f} {q['r2']:>6.3f}")
        return "\n".join(out)


def _jobs(data):
    """Independent pieces of work: every speed of a curve, every other measurement as a whole."""
    return [(k, i) for k, m in enumerate(data) for i in (range(len(m.x)) if m.kind == "curve" else [None])]


def _simulate_all(raw, sets, data, rate, workers, cancel, tell=None):
    """Simulate all measurements for several sets of overrides at once: list of [sim per measurement] or an error text."""
    jobs = [(s, k, i) for s in range(len(sets)) for k, i in _jobs(data)]
    out = [[{w: np.full(len(m.x), math.nan) for w in m.y} for m in data] for _ in sets]
    bad = {}

    def work(j):
        s, k, i = j
        if s in bad:
            return None
        try:
            return simulate_like(raw, sets[s], data[k], rate, cancel, i)
        except (ConfigError, SimulationError, ValueError) as e:
            bad[s] = str(e)
            return None

    for n, r in parallel(work, jobs, workers, cancel):
        if isinstance(r, Exception):
            raise r
        s, k, i = jobs[n]
        if r is not None:
            for w, v in r.items():
                if i is None:
                    out[s][k][w] = v
                else:
                    out[s][k][w][i] = v[i]
        if tell:
            tell()
    return [bad.get(s, out[s]) for s in range(len(sets))]


def compare(raw, data, overrides=None, rate=RATE, workers=None, cancel=None) -> Comparison:
    for m in data:
        verify(raw, overrides, {**m.point, **({"rpm": float(m.x[0])} if m.kind == "curve" else {})})
    r = _simulate_all(raw, [overrides or {}], data, rate, workers, cancel)[0]
    if isinstance(r, str):
        raise ConfigError(r)
    return Comparison([Match(m.name, w, m.x, m.y[w], s[w], m.kind, m.absolute) for m, s in zip(data, r) for w in m.y])


# --- fitting ----------------------------------------------------------------------------------------------------
@dataclass
class Fit:
    factors: list
    start: list
    values: list
    interval: list  # half width of the 95 % confidence interval; inf = the data say nothing about it
    correlation: np.ndarray
    cost: tuple  # (before, after): mean squared residual in units of the uncertainty
    before: Comparison
    after: Comparison
    steps: int
    runs: int
    warnings: list

    @property
    def overrides(self):
        return {f.name: f.write(v) for f, v in zip(self.factors, self.values)}

    def text(self):
        out = [f"  {'setting':44s} {'start':>10s} {'fitted':>10s} {'95 % interval':>18s}"]
        for f, a, b, c in zip(self.factors, self.start, self.values, self.interval):
            out.append(f"  {f.name:44s} {_short(a):>10s} {_short(b):>10s} {('+-' + _short(c)) if math.isfinite(c) else 'not determined':>18s} {f.unit}")
        out += ["", "  before", self.before.text(), "  after", self.after.text()]
        out += [f"  note: {w}" for w in self.warnings]
        return "\n".join(out)


def _scatter(J, r, w, tags, n):
    """Middle part of the covariance: every measured quantity brings its own scatter, because a clean
    pressure trace says nothing about how good the torque readings are."""
    groups = {}
    for i, (m, what, _) in enumerate(tags):
        if w[i] > 0:
            groups.setdefault((id(m), what), []).append(i)
    total, M = sum(map(len, groups.values())), np.zeros((n, n))
    for g in groups.values():
        k = len(g)
        s2 = float(np.sum(w[g] * r[g] ** 2)) / max(k * (1 - n / max(total, n + 1)), 1.0) * max(k / 60, 1.0)  # neighbours in a trace are not independent
        M += s2 * J[g].T @ (w[g, None] * J[g])
    return M


def _t95(n):
    """Two-sided 95 % point of Student's t distribution (within 0.5 %)."""
    n = max(n, 1)
    return {1: 12.71, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571}.get(n, 1.96 + 2.42 / n + 2.7 / n**2)


def calibrate(raw, data, factors, rate=RATE, workers=None, cancel=None, progress=None, robust=2.5, steps=12) -> Fit:
    """Fit settings (ranges as in studies: "engine.friction.constant=0.2:0.7 bar") to measurements.

    robust: residuals beyond this many uncertainties count linearly instead of squared.
    progress(step, steps, mean squared residual)."""
    F, data = [Factor.of(f) for f in factors], list(data)
    if not F or not data:
        raise ConfigError("fitting needs at least one measurement and one setting with a range")
    for f in F:
        if f.span is None or f.span[0] >= f.span[1]:
            raise ConfigError(f"'{f.name}' needs a range, for example {f.name}=1:2")
    n = len(F)
    points = sum(int(np.isfinite(v).sum()) for m in data for v in m.y.values())
    if points <= n:
        raise ConfigError(f"{points} readings cannot determine {n} settings")
    x0 = []
    for f in F:
        v = settings.amount(settings.get(raw, f.name)) if any(c in f.name for c in ".[") else None
        if v is not None and v[1] != f.unit and v[1] and f.unit:
            from .optimise import _convert

            v = (_convert(v[0], v[1], f.unit), f.unit)
        x0.append(min(max(v[0], f.span[0]), f.span[1]) if v is not None else 0.5 * sum(f.span))
    lo, hi = np.array([f.span[0] for f in F]), np.array([f.span[1] for f in F])
    for edge in (lo, hi):
        for m in data:
            verify(raw, {f.name: f.write(float(v)) for f, v in zip(F, edge)}, {**m.point, **({"rpm": float(m.x[0])} if m.kind == "curve" else {})})
    to = lambda u: {f.name: f.write(float(a + (b - a) * v)) for f, v, a, b in zip(F, u, lo, hi)}  # noqa: E731
    runs = 0

    def many(us):
        nonlocal runs
        r = _simulate_all(raw, [to(u) for u in us], data, rate, workers, cancel)
        runs += len(us)
        return [None if isinstance(q, str) else (np.concatenate([residuals(m, s) for m, s in zip(data, q)]), q) for q in r], [q for q in r if isinstance(q, str)]

    tags = residuals_tags(data)
    use = np.ones(len(tags), bool)  # readings that take part; single ones that contradict all others are dropped

    def loss(r):  # Huber: squared near zero, linear beyond
        a = np.abs(r[use])
        return float(np.mean(np.where(a <= robust, a**2, 2 * robust * a - robust**2)))

    def weights(r):
        return np.where(np.abs(r) <= robust, 1.0, robust / np.maximum(np.abs(r), 1e-12)) * use

    u = (np.array(x0) - lo) / (hi - lo)
    (got,), bad = many([u])
    if got is None:
        raise ConfigError(f"the starting point cannot be simulated: {bad[0]}")
    r, sim0 = got
    sim, first, damp, h, k = sim0, loss(r), 1e-2, 0.01, 0
    now, J, dropped = first, None, []
    for k in range(1, steps + 1):
        check(cancel)
        if progress:
            progress(k, steps, now)
        dir_ = np.where(u + h <= 1, 1.0, -1.0)  # forward differences, all settings side by side
        D, _ = many([u + h * dir_[i] * np.eye(n)[i] for i in range(n)])
        J = np.column_stack([np.zeros(len(r)) if d is None else (d[0] - r) / (h * dir_[i]) for i, d in enumerate(D)])
        w = weights(r)
        A, g = J.T @ (w[:, None] * J), J.T @ (w * r)
        free = ~((u <= 1e-9) & (g > 0) | (u >= 1 - 1e-9) & (g < 0))  # settings that push against their limit rest
        better = False
        while damp < 1e6:
            tries, lam = [], [damp, damp * 0.1, damp * 10]
            for q in lam:
                s = np.zeros(n)
                if free.any():
                    B = A[np.ix_(free, free)]
                    s[free] = np.linalg.solve(B + q * np.diag(np.maximum(np.diag(B), 1e-9 * np.trace(A) / n + 1e-300)), -g[free])
                tries.append(np.clip(u + np.clip(s, -0.4, 0.4), 0, 1))
            G, _ = many(tries)
            c = [math.inf if q is None else loss(q[0]) for q in G]
            i = int(np.argmin(c))
            if c[i] < now * (1 - 1e-6):
                step, gain = np.abs(tries[i] - u).max(), 1 - c[i] / now
                u, (r, sim), now, damp, better = tries[i], G[i], c[i], max(lam[i], 1e-7), True
                break
            damp *= 100
        if better and step > 1e-3 and gain > 3e-3:
            continue
        spread = max(1.4826 * float(np.median(np.abs(r[use]))), 0.25)
        odd = use & (np.abs(r) > 6 * spread) & (np.abs(r) > robust)
        if dropped or not odd.any() or odd.sum() > max(1, 0.1 * use.sum()):
            break
        use &= ~odd  # once: leave out what contradicts everything else, and say so
        dropped, now, damp = list(np.where(odd)[0]), loss(r) if use.sum() > n else now, 1e-2
    # certainty: covariance of the solution, scaled with the scatter that is left
    dof = max(points - len(dropped) - n, 1)
    w = weights(r)
    A = J.T @ (w[:, None] * J)
    e, V = np.linalg.eigh(A)
    weak = e < 1e-7 * max(e.max(), 1e-300)
    inv = (V[:, ~weak] / e[~weak]) @ V[:, ~weak].T if (~weak).any() else np.zeros((n, n))
    C = inv @ _scatter(J, r, w, tags, n) @ inv
    half = _t95(dof) * np.sqrt(np.maximum(np.diag(C), 0)) * (hi - lo)
    for q in np.where(weak)[0]:
        half[np.abs(V[:, q]) > 0.3] = math.inf
    sd = np.sqrt(np.maximum(np.diag(C), 1e-300))
    corr = C / np.outer(sd, sd)
    notes = []
    for i in dropped:
        m, what, q = tags[i]
        a, b = m.y[what][q], next(sm[what] for mm, sm in zip(data, sim) if mm is m)[q]
        where = f"{m.x[q]:.0f} rpm" if m.kind == "curve" else f"{m.x[q]:.4g}"
        notes.append(f"left out one reading that contradicts the others: {m.name}, {what} at {where} (measured {100 * (a / b - 1):+.0f} % against the fitted model). Check it")
    for i in range(n):
        if not math.isfinite(half[i]) or half[i] > 0.5 * (hi[i] - lo[i]):
            notes.append(f"these data say little or nothing about {F[i].name}; keep it fixed or measure something it changes")
        elif min(u[i], 1 - u[i]) < 1e-3:
            notes.append(f"{F[i].name} ended at the edge of its range; the true cause of the difference may be something else")
        for j in range(i):
            if math.isfinite(half[i]) and math.isfinite(half[j]) and abs(corr[i, j]) > 0.95:
                notes.append(f"{F[j].name} and {F[i].name} cannot be told apart with these data (correlation {corr[i, j]:+.2f}): many combinations fit equally well")
    if now > 4:
        notes.append(f"the remaining difference is {math.sqrt(now):.1f} times the stated uncertainty: something that matters is not among the fitted settings")
    pack = lambda q: Comparison([Match(m.name, w, m.x, m.y[w], s[w], m.kind, m.absolute) for m, s in zip(data, q) for w in m.y])  # noqa: E731
    return Fit(F, x0, [float(f"{v:.6g}") for v in lo + (hi - lo) * u], [float(v) for v in half], corr, (first, now), pack(sim0), pack(sim), k, runs, notes)
