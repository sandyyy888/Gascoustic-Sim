"""Commands for the professional tools: study, optimise, calibrate, analyse, muffler, map, import-pipe,
report, compare. `add_commands` is called once from the main command line."""
from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np

from ..progress import Progress
from ..units import ConfigError


def _say(*a):
    print(*a, flush=True)


def _notice():
    from .._jit import FIRST_RUN

    if FIRST_RUN:
        _say("First run: compiling the solver for this computer (about 20-60 s, only once)...")


def _pairs(items) -> dict:
    out = {}
    for it in items or []:
        k, eq, v = it.partition("=")
        if not eq:
            raise ConfigError(f"expected NAME=VALUE, got '{it}'")
        try:
            out[k.strip()] = float(v)
        except ValueError:
            out[k.strip()] = v.strip()
    return out


def _speeds(text, default) -> list[float]:
    from .studies import Factor

    return Factor.of(f"rpm={text or default}").values


def _out(file):
    p = Path(file)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _write_csv(file, head, rows):
    with open(_out(file), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        w.writerows([[f"{v:.7g}" if isinstance(v, (float, np.floating)) else v for v in r] for r in rows])
    _say(f"  written to {file}")


def _save_text(raw_text, overrides, file):
    from .settings import patched

    _out(file).write_text(patched(raw_text, overrides), encoding="utf-8")
    _say(f"  written to {file}")


# --- commands ------------------------------------------------------------------------------------------------
def cmd_study(a):
    from .evaluate import description
    from .studies import Study, around

    raw, _, name = description(a.config)
    factors = list(a.vary or [])
    if a.plan == "one":
        factors = [around(raw, f, a.change) if "=" not in f else f for f in factors]
    s = Study(raw, factors, a.read, a.plan, a.points, _pairs(a.at), a.rate, title=name)
    _notice()
    _say(f"{name}: {len(s.plan)} simulations" + (f", stored in {a.store}" if a.store else ""))
    p = Progress()
    t = s.run(a.store, a.jobs, None, lambda d, n, r: p(d / n, f"{d} of {n}" + (f"   problem: {r['error']}" if r.get("error") else "")))
    p.done()
    _say(t.text())
    e = t.effects()
    if e and len(t.rows) > 2:
        _say("\nChange of the result when a factor goes from the lowest to the highest value (straight-line estimate):")
        for o, q in e.items():
            _say(f"  {o}: " + ", ".join(f"{n} {v:+.3g}" for n, v in q["effects"]) + f"   (explains {100 * max(q['fit'], 0):.0f} % of the variation)")
    if a.out:
        t.save_csv(_out(a.out))
        _say(f"  written to {a.out}")


def cmd_optimise(a):
    from .evaluate import description
    from .optimise import Optimiser

    raw, text, name = description(a.config)
    opt = Optimiser(raw, a.vary, a.goal, a.rate)
    _notice()
    _say(f"{name}: up to {a.budget} designs at {len(opt.points)} operating point(s)")
    p = Progress()
    last = [None]

    def tell(d, n, best):
        last[0] = best
        p(d / n, f"{d:4d} of {n}   best so far: " + ", ".join(f"{f.name.split('.')[-1]} {v:g}" for f, v in zip(opt.factors, best.values)))

    try:
        b = opt.run(a.budget, a.jobs, None, tell)
    except KeyboardInterrupt:
        p.done()
        _say("stopped")
        return 130
    p.done()
    _say(b.text())
    if a.history:
        _write_csv(a.history, [f.label for f in b.factors] + [g.text for g in b.goals] + ["limits missed by", "problem"],
                   [[*t.values, *(t.results.get(g.text, math.nan) * g.output.factor for g in b.goals), t.broken, t.error] for t in b.history])
    if a.out:
        _save_text(text, b.overrides, a.out)


def cmd_calibrate(a):
    from .calibrate import calibrate, compare, read_measurement
    from .evaluate import description

    raw, text, name = description(a.config)
    point = _pairs(a.at)
    names = dict(it.split("=", 1) for it in a.column or [])
    data = [read_measurement(f, columns=names, rpm=point.get("rpm"), place=a.place or "", **{k: v for k, v in point.items() if k != "rpm"}) for f in a.data]
    for m in data:
        if a.uncertainty:
            m.error = {k: a.uncertainty / 100 * float(np.nanmax(np.abs(v))) for k, v in m.y.items()}
        _say(f"  {m.name}: {m.kind}, {len(m.x)} rows of {', '.join(m.y)}")
    _notice()
    if not a.fit:
        c = compare(raw, data, None, a.rate, a.jobs)
        _say(c.text())
    else:
        p = Progress()
        fit = calibrate(raw, data, a.fit, a.rate, a.jobs, None, lambda k, n, q: p(k / n, f"step {k}, mean squared difference {q:.3f} (1 = as uncertain as the data)"))
        p.done()
        _say(fit.text())
        c = fit.after
        if a.out:
            _save_text(text, fit.overrides, a.out)
    if a.table:
        rows = [(m.name, m.what, x, y * m.output.factor, s * m.output.factor) for m in c.matches for x, y, s in zip(m.x, m.measured, m.simulated)]
        _write_csv(a.table, ["measurement", "quantity", "x", "measured", "simulated"], rows)


def cmd_analyse(a):
    from .analysis import analyse_cylinder
    from .evaluate import description, record_cycle, simulate

    raw, _, name = description(a.config)
    _notice()
    point = {**_pairs(a.at), **({"rpm": a.rpm} if a.rpm else {})}
    r = simulate(raw, None, point, (), a.rate)
    cyc = record_cycle(r.session, a.cycles)
    measured = None
    if a.trace:
        from .calibrate import read_measurement

        m = read_measurement(a.trace, rpm=a.rpm)
        if m.kind != "cycle":
            raise ConfigError("the trace needs a column with the crank angle and one with the pressure")
        measured = (m.x, m.y["pressure"])
    q = analyse_cylinder(r.session, a.cylinder or "", cyc=cyc, measured=measured)
    f, c = r.figures, q["imep"]
    _say(f"{name}, {q['name']} at {q['rpm']:.0f} rpm" + (" (measured pressure)" if measured is not None else ""))
    _say(f"  work        net {c['net'] / 1e5:.2f} bar, power strokes {c['gross'] / 1e5:.2f} bar, gas exchange {c['pumping'] / 1e5:+.2f} bar, friction {f['fmep'] / 1e5:.2f} bar")
    if q.get("note"):
        _say("  " + q["note"])
    if "burn" in q:
        b, e = q["burn"], q["balance"]
        _say(f"  burning     10 % at {b['ca10']:.1f}, 50 % at {b['ca50']:.1f}, 90 % at {b['ca90']:.1f} deg after TDC; {100 * b['total']:.1f} % of the burnable fuel")
        _say(f"  polytropes  compression {b['n_compression']:.3f}, expansion {b['n_expansion']:.3f}")
        _say(f"  energy      shaft {100 * e['work']:.1f} %, friction {100 * e['friction']:.1f} %, coolant {100 * e['coolant']:.1f} %, exhaust {100 * e['exhaust']:.1f} %, unburned {100 * e['unburned']:.1f} %")
        if q.get("gas"):
            g = q["gas"]
            _say("  exhaust     " + (f"CO2 {g['CO2']:.1f} %, CO {g['CO']:.2f} %, O2 {g['O2']:.2f} %, NO {g['NO_ppm']:.0f} ppm (dry, before the catalyst; NO within a factor of about 1.5)" if g["CO"] == g["CO"]
                                   else f"CO2 {g['CO2']:.1f} %, O2 {g['O2']:.1f} % (dry)"))
    if a.out:
        i = q["indicator"]
        cols = {"crank angle [deg]": i["theta"], "pressure [bar]": i["p"] / 1e5, "volume [cm3]": i["V"] * 1e6, "temperature [K]": i["T"], "burned gas share": i["burned"]}
        if "burn" in q:
            b = q["burn"]
            for k, v in (("fuel burned", b["burned"]), ("heat release [J/deg]", b["rate"]), ("wall heat [W]", b["wall"])):
                cols[k] = np.interp(i["theta"], b["theta"], v, left=math.nan, right=math.nan)
        _write_csv(a.out, list(cols), np.column_stack(list(cols.values())).tolist())


def cmd_noise(a):
    from .acoustics import speed_scan
    from .evaluate import description

    raw, _, name = description(a.config)
    _notice()
    p = Progress()
    s = speed_scan(raw, _speeds(a.rpm, "1000:6000:500"), a.mic or "", None, _pairs(a.at), a.rate, n=a.jobs, progress=lambda d, n, r: p(d / n, f"{d} of {n} speeds"))
    p.done()
    top = np.argsort(-s["orders"].max(0))[:5]
    top.sort()
    _say(f"{name}\n    rpm    dB(A)     dB   sone" + "".join(f"  order {s['order'][i]:<4g}" for i in top))
    for k, r in enumerate(s["rpm"]):
        _say(f"  {r:5.0f}   {s['dba'][k]:6.1f} {s['spl'][k]:6.1f} {s['sone'][k]:6.0f}" + "".join(f"  {s['orders'][k, i]:9.1f} " for i in top))
    if a.out:
        if str(a.out).lower().endswith(".csv"):
            _write_csv(a.out, ["rpm", "dB(A)", "dB", "sone", *(f"order {o:g} [dB]" for o in s["order"]), *(f"{b:g} Hz [dB]" for b in s["bands"])],
                       np.column_stack([s["rpm"], s["dba"], s["spl"], s["sone"], s["orders"], s["thirds"]]).tolist())
        else:
            from .charts import heat_map

            t = s["spectrum"].max()
            _out(a.out).write_text(heat_map(s["spectrum"], s["f"], s["rpm"], "Frequency, Hz", "Engine speed, rpm", f"{name}: spectrum over engine speed", "dB", limits=(t - 60, t), xlog=True, w=900, h=520).replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1), encoding="utf-8")
            _say(f"  written to {a.out}")


def cmd_muffler(a):
    from .acoustics import insertion_loss, transmission_loss
    from .evaluate import description

    raw, _, name = description(a.config)
    f = np.array([31.5, 63, 125, 250, 500, 1000, 2000, 4000.0])
    running = {**_pairs(a.at), "rpm": a.rpm} if a.rpm else None
    fine = np.geomspace(20, 5000, 600)
    t = transmission_loss(raw, a.inlet or "", a.outlet or "", fine, running=running)
    _say(f"{name}: transmission loss from the end of '{t['inlet']}' to the start of '{t['outlet']}'" + (f", gas as at {a.rpm:.0f} rpm" if running else ""))
    _say("  Hz " + "".join(f"{v:8g}" for v in f))
    _say("  dB " + "".join(f"{np.interp(v, fine, t['tl']):8.1f}" if v <= t["limit"] else "       -" for v in f))
    _say(f"  (valid up to {t['limit']:.0f} Hz, where sound stops travelling as a plane wave)")
    if a.out:
        _write_csv(a.out, ["frequency [Hz]", "transmission loss [dB]"], zip(t["f"].tolist(), t["tl"].tolist()))
    if a.without:
        _notice()
        i = insertion_loss(raw, a.without, _speeds(str(a.speeds) if a.speeds else None, "2000,3000,4000,5000"), a.mic or "", None, _pairs(a.at), n=a.jobs)
        _say(f"\n  with '{a.without}' against plain pipe in its place, at the microphone:\n     rpm   with   without   difference      torque with / without")
        for k, r in enumerate(i["rpm"]):
            x, y = i["dba"]["with"][k], i["dba"]["without"][k]
            _say(f"   {r:5.0f}  {x:6.1f}   {y:6.1f}   {y - x:+6.1f} dB(A)     {i['torque']['with'][k]:.1f} / {i['torque']['without'][k]:.1f} Nm")


def cmd_map(a):
    from .acoustics import contours, performance_map
    from .charts import heat_map, nice
    from .evaluate import Output, description
    from .studies import _short

    raw, _, name = description(a.config)
    _notice()
    p = Progress()
    m = performance_map(raw, _speeds(a.rpm, "1500:6000:750"), _speeds(a.throttle, "0.15,0.25,0.35,0.5,0.7,1"), None, _pairs(a.at), a.read, a.rate, a.jobs, None, lambda d, n, r: p(d / n, f"{d} of {n} points"))
    p.done()
    _say(f"{name}: rows are throttle positions\n  throttle  " + "".join(f"{r:9.0f}" for r in m["rpm"]) + "  rpm")
    for k in ["bmep", *a.read]:
        o = Output.of(k)
        _say(f"  {o.label}" + (f", {o.unit}" if o.unit else ""))
        for j, t in enumerate(m["throttle"]):
            _say(f"    {t:6.2f}  " + "".join(f"{_short(v * o.factor):>9s}" for v in m["points"][k][:, j]))
    if a.out:
        k = a.read[0]
        o = Output.of(k)
        G, y = m["grid"][k] * o.factor, m["bmep"] / 1e5
        if str(a.out).lower().endswith(".csv"):
            _write_csv(a.out, ["rpm", "throttle", *(f"{Output.of(q).label} [{Output.of(q).unit}]" for q in m["points"])],
                       [[r, t, *(m["points"][q][i, j] * Output.of(q).factor for q in m["points"])] for i, r in enumerate(m["rpm"]) for j, t in enumerate(m["throttle"])])
        else:
            g = m["points"][k][np.isfinite(m["points"][k])] * o.factor
            lo, hi = float(g.min()), float(np.quantile(g, 0.85) if k == "bsfc" else g.max())
            region = {**m["region"], "top": m["region"]["top"] / 1e5, "bottom": m["region"]["bottom"] / 1e5}
            svg = heat_map(G.T, m["rpm"], y, "Engine speed, rpm", "Mean effective pressure, bar", f"{name}: {o.label[:1].lower() + o.label[1:]}", o.unit, limits=(lo, hi), w=900, h=560, lines=contours(m["rpm"], y, G, nice(lo, hi, 8)), region=region)
            _out(a.out).write_text(svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1), encoding="utf-8")
            _say(f"  written to {a.out}")


def cmd_import_pipe(a):
    from .geometry import pipe_from_file

    s = pipe_from_file(a.file, a.unit)
    _say(s.yaml())
    if s.note:
        _say("  note: " + s.note)
    if a.out:
        _write_csv(a.out, ["distance [mm]", "area [mm2]", "diameter [mm]", "x [mm]", "y [mm]", "z [mm]"],
                   np.column_stack([s.s * 1e3, s.area * 1e6, s.diameter * 1e3, s.centre * 1e3]).tolist())


def cmd_report(a):
    from .report import make_report

    _notice()
    p = Progress()
    f = make_report(a.config, a.out or f"{Path(a.config).stem}_report.html", a.rpm, _speeds(a.speeds, "") if a.speeds else None, _pairs(a.at), a.rate, a.jobs, None, lambda q, t: p(q, t), a.notes or "")
    p.done()
    _say(f"  written to {f} (open it in a browser; print it from there for a PDF)")


def cmd_compare(a):
    from .evaluate import Output, description, evaluate, parallel
    from .settings import numbers
    from .studies import _short

    both = [description(x) for x in (a.first, a.second)]
    n = [{q["path"]: q["value"] for q in numbers(d[0])} for d in both]
    _say(f"A: {both[0][2]}\nB: {both[1][2]}\n")
    diff = [(k, n[0].get(k, "-"), n[1].get(k, "-")) for k in dict.fromkeys([*n[0], *n[1]]) if str(n[0].get(k)) != str(n[1].get(k))]
    if diff:
        _say("  different settings")
        for k, x, y in diff[:60]:
            _say(f"    {k:46s} {x!s:>14s}  {y!s:>14s}")
        if len(diff) > 60:
            _say(f"    ... and {len(diff) - 60} more")
    _notice()
    speeds, read = _speeds(a.rpm, "2000,3000,4000,5000,6000"), a.read
    jobs = [(d[0], v) for v in speeds for d in both]
    got = [None] * len(jobs)
    for i, r in parallel(lambda j: evaluate(j[0], None, {**_pairs(a.at), "rpm": j[1]}, read, a.rate), jobs, a.jobs):
        if isinstance(r, Exception):
            raise r
        got[i] = r
    for k in read:
        o = Output.of(k)
        _say(f"\n  {o.label}" + (f", {o.unit}" if o.unit else "") + f"\n    {'rpm':>6s} {'A':>10s} {'B':>10s} {'B - A':>10s}")
        for i, v in enumerate(speeds):
            x, y = got[2 * i][k] * o.factor, got[2 * i + 1][k] * o.factor
            _say(f"    {v:6.0f} {_short(x):>10s} {_short(y):>10s} {y - x:>+10.3g}" + (f"  ({100 * (y / x - 1):+.1f} %)" if x and not o.unit.startswith("dB") else ""))


# --- registering ------------------------------------------------------------------------------------------------
def add_commands(sub):
    """Add all commands of the tools to the parser of the main program."""
    def new(name, fn, text, config=True, rate=24000.0, example=""):
        p = sub.add_parser(name, help=text, description=text[:1].upper() + text[1:] + ".", epilog=f"Example: gascoustic {name} {example}" if example else None)
        if config:
            p.add_argument("config", help="YAML file or preset name")
        if rate:
            p.add_argument("--rate", type=float, default=rate, help=f"solver rate in Hz (default {rate:g}); higher is finer and slower")
            p.add_argument("--jobs", type=int, default=None, help="simulations side by side (default: all processor cores but one)")
            p.add_argument("--at", action="append", metavar="NAME=VALUE", help="operating point or live control, e.g. rpm=4000 or throttle=0.5")
        p.set_defaults(fn=fn)
        return p

    p = new("study", cmd_study, "change settings systematically and tabulate the results", example='i4_2.0 --vary "engine.bore=84:88:2 mm" --vary rpm=2000:6000:1000 --read torque dba -o study.csv')
    p.add_argument("--vary", action="append", required=True, metavar="NAME=FROM:TO:STEP UNIT", help="setting or live control and its values; also NAME=A,B,C or NAME=FROM:TO/COUNT")
    p.add_argument("--read", nargs="+", default=["torque", "power"], metavar="RESULT", help="torque power bmep bsfc ve pmax knock dba dba@MIC order2@MIC PLACE:max ...")
    p.add_argument("--plan", choices=("grid", "one", "random"), default="grid", help="every combination, one thing at a time, or evenly spread random points")
    p.add_argument("--points", type=int, default=50, help="number of points of a random plan")
    p.add_argument("--change", type=float, default=0.1, help="with --plan one, settings without values are changed by this share up and down (default 0.1)")
    p.add_argument("--store", metavar="FILE.json", help="store every result at once; the same command continues an interrupted study")
    p.add_argument("-o", "--out", help="CSV file")

    p = new("optimise", cmd_optimise, "find the settings that serve a goal best", rate=20000.0,
            example='i4_2.0 --vary "exhaust.headers.primary.length=250:900 mm" --goal "max torque at rpm=3000:6000:1000" --goal "knock <= 1" -o better.yaml')
    p.add_argument("--vary", action="append", required=True, metavar="NAME=FROM:TO UNIT")
    p.add_argument("--goal", action="append", required=True, metavar="GOAL", help='"max torque at rpm=3000:6000:1000", "min dba at rpm=4000", "power >= 100 kW at rpm=6000", "dba <= 95"')
    p.add_argument("--budget", type=int, default=120, help="number of designs to try (default 120)")
    p.add_argument("--history", metavar="FILE.csv", help="every design that was tried")
    p.add_argument("-o", "--out", metavar="FILE.yaml", help="the description with the best settings filled in")

    p = new("calibrate", cmd_calibrate, "compare with measured data and fit settings to it", example='mine.yaml --data dyno.csv --fit "engine.friction.constant=0.2:0.7 bar" --fit engine.intake_valves.cd=0.6:0.9 -o fitted.yaml')
    p.add_argument("--data", action="append", required=True, metavar="FILE", help="CSV (speed, torque, power...; or crank angle and pressure; or time) or WAV recording")
    p.add_argument("--fit", action="append", metavar="NAME=FROM:TO UNIT", help="setting to fit; without any the data are only compared")
    p.add_argument("--place", help="probe, PIPE:POSITION or microphone the data belong to")
    p.add_argument("--column", action="append", metavar="NAME=MEANING", help='meaning of a column, e.g. "T3=exhaust1:30mm:temperature [degC]"')
    p.add_argument("--uncertainty", type=float, help="uncertainty of the readings in %% of the largest one (default 2)")
    p.add_argument("--table", metavar="FILE.csv", help="measured and simulated values side by side")
    p.add_argument("-o", "--out", metavar="FILE.yaml", help="the description with the fitted settings filled in")

    p = new("analyse", cmd_analyse, "work, burn rate, energy balance and exhaust gas of a cylinder", example="i4_2.0 --rpm 3000 -o cylinder.csv")
    p.add_argument("--rpm", type=float)
    p.add_argument("--cylinder", help="for example cyl2 (default: the first)")
    p.add_argument("--cycles", type=int, default=4, help="cycles to average over")
    p.add_argument("--trace", metavar="FILE.csv", help="analyse a measured pressure (columns crank angle and pressure) instead of the simulated one")
    p.add_argument("-o", "--out", help="CSV file with everything over crank angle")

    p = new("noise", cmd_noise, "levels, loudness and engine orders over engine speed", example="v8_crossplane --rpm 1000:6500:250 -o waterfall.svg")
    p.add_argument("--rpm", help="speeds, e.g. 1000:6000:500")
    p.add_argument("--mic", help="microphone (default: the first)")
    p.add_argument("-o", "--out", help="CSV table, or SVG picture of the spectrum over speed")

    p = new("muffler", cmd_muffler, "what a silencer keeps back: transmission loss and difference at the microphone", rate=None, example="i4_2.0 --rpm 3000 --without muffler")
    p.add_argument("--inlet", help="pipe in front of the silencer (default: found by itself)")
    p.add_argument("--outlet", help="pipe behind it")
    p.add_argument("--rpm", type=float, help="use gas temperatures and flow of the engine at this speed")
    p.add_argument("--without", metavar="ELEMENT", help="also run the engine with plain pipe in place of this element of exhaust.system")
    p.add_argument("--speeds", help="speeds for --without, e.g. 2000:6000:1000")
    p.add_argument("--mic")
    p.add_argument("--jobs", type=int)
    p.add_argument("--at", action="append", metavar="NAME=VALUE")
    p.add_argument("-o", "--out", help="CSV file with the transmission loss")

    p = new("map", cmd_map, "part-load map, for example fuel consumption over speed and load", rate=20000.0, example="i4_2.0 --read bsfc ve -o map.svg")
    p.add_argument("--rpm", help="speeds, e.g. 1500:6000:750")
    p.add_argument("--throttle", help="throttle positions, e.g. 0.15,0.3,0.5,1")
    p.add_argument("--read", nargs="+", default=["bsfc"], metavar="RESULT")
    p.add_argument("-o", "--out", help="CSV table, or SVG picture with contour lines of the first result")

    p = new("import-pipe", cmd_import_pipe, "read length and diameters of a pipe from a CAD file (STL, OBJ) or a table", config=False, rate=None, example="primary.stl --unit mm")
    p.add_argument("file")
    p.add_argument("--unit", default="mm", choices=("mm", "cm", "m", "in"), help="unit of the drawing (default mm)")
    p.add_argument("-o", "--out", help="CSV file with the shape along the pipe")

    p = new("report", cmd_report, "a printable report with curves, waves, noise and a plausibility check", rate=24000.0, example="i4_2.0 -o report.html")
    p.add_argument("--rpm", type=float, help="speed for the detailed part (default: highest torque)")
    p.add_argument("--speeds", help="speeds of the curves, e.g. 1000:7000:500")
    p.add_argument("--notes", help="a remark for the first page")
    p.add_argument("-o", "--out", help="HTML file")

    p = sub.add_parser("compare", help="two descriptions side by side", description="Differences in the settings of two descriptions and in their results.", epilog="Example: gascoustic compare i4_2.0 mine.yaml --read torque dba")
    p.add_argument("first")
    p.add_argument("second")
    p.add_argument("--rpm", help="speeds, e.g. 2000:6000:1000")
    p.add_argument("--read", nargs="+", default=["torque", "bsfc", "dba"], metavar="RESULT")
    p.add_argument("--rate", type=float, default=24000.0)
    p.add_argument("--jobs", type=int)
    p.add_argument("--at", action="append", metavar="NAME=VALUE")
    p.set_defaults(fn=cmd_compare)
