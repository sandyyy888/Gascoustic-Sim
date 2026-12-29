"""A printable report of an engine or a pipe network: one HTML file that needs nothing else.

    make_report("my_engine.yaml", "report.html")

It contains the description, the main dimensions, curves over engine speed, one operating point in
detail (pressure, burn rate, energy balance, exhaust gas, waves in the exhaust, noise), a plausibility
check, and how far the numbers can be trusted.
"""
from __future__ import annotations

import base64
import datetime
import html
import math
from importlib import metadata, resources
from pathlib import Path

import numpy as np

from ..units import ConfigError
from . import settings
from .acoustics import silencer_ends, speed_scan, transmission_loss, wave_diagram, way_out
from .analysis import analyse_cylinder
from .charts import SERIES, bar_chart, heat_map, line_chart
from .evaluate import RATE, Output, chamber, chambers, description, evaluate, parallel, record_cycle, shaft, simulate, verify
from .sound import CENTRES, orders, phon, sharpness, spectrum_db, third_octaves
from .studies import _short

CURVE = ("torque", "power", "bmep", "ve", "bsfc", "pmax", "knock", "spark", "dba")


# --- plausibility ---------------------------------------------------------------------------------------------
def plausibility(session, figures, rows=()) -> list[tuple[str, str, str]]:
    """What an engineer checks first: [(verdict, what, explanation), ...]; verdict is "ok", "look" or "warning"."""
    out, m, meta = [], session.sim.model, session.net.meta
    add = lambda bad, what, good, text: out.append((("ok" if not bad else bad), what, text if bad else good))  # noqa: E731
    if len(m.cyl_i):
        from ..net import layout as L

        c = chamber(session, chambers(session)[0])
        stroke = float(shaft(m)[L.X_STROKE])
        top = max([r["rpm"] for r in rows] or [figures["rpm"]])
        two, diesel, rotary = c["period"] == 360, meta.get("fuel") == "diesel", c["period"] == 1080
        if not rotary:
            v = top / 30 * stroke
            add("warning" if v > 27 else "look" if v > 22 else "", "Mean piston speed", f"{v:.1f} m/s at {top:.0f} rpm: usual for road engines is up to about 20, for racing up to 25.",
                f"{v:.1f} m/s at {top:.0f} rpm is beyond " + ("anything that has run for long." if v > 27 else "road engines; racing parts reach about 25."))
        b = max([r["bmep"] for r in rows] or [figures["bmep"]]) / 1e5
        limit = 14.5 if not two else 12.0
        boosted = bool(meta.get("boost")) or diesel or any(k["kind"] not in ("plain", "jet") for k in session.net.necks)
        add("warning" if b > limit * 1.12 and not boosted else "look" if b > limit and not boosted else "", "Mean effective pressure", f"highest value {b:.1f} bar"
            + ("." if boosted else ": within what naturally aspirated engines reach (10 to 12 for road, 13 to 15 for racing)."),
            f"{b:.1f} bar without a compressor is more than the best racing engines reach. Something in the description is too good: valve flow (cd), burn rate or friction.")
        k = max([r["knock"] for r in rows] or [figures["knock"]])
        if not diesel:
            add("warning" if k >= 1 else "look" if k > 0.8 else "", "Knock", f"index {k:.2f}: below 1, the mixture burns before it ignites by itself.",
                f"index {k:.2f}: " + ("the mixture would ignite by itself. Use less ignition advance, a lower compression ratio or a higher octane fuel." if k >= 1 else "close to the limit of 1."))
        ve = max([r["ve"] for r in rows] or [figures["ve"]])
        add("look" if ve > 1.2 and not boosted else "", "Filling", f"volumetric efficiency up to {100 * ve:.0f} %.", f"{100 * ve:.0f} % without a compressor is only possible with very well tuned pipes in a narrow band.")
        s = [r["bsfc"] for r in rows if r["bsfc"] == r["bsfc"]] or [figures["bsfc"]]
        lo = {"diesel": 185, "hydrogen": 65, "methane": 170, "e85": 290, "ethanol": 320, "methanol": 430}.get(str(meta.get("fuel")), 215)
        add("warning" if min(s) < lo * 0.92 else "look" if min(s) < lo else "", "Fuel consumption", f"lowest value {min(s):.0f} g/kWh.", f"{min(s):.0f} g/kWh is better than the best engines with this fuel (about {lo}).")
        if figures.get("misfires"):
            out.append(("warning", "Ignition", f"{figures['misfires']:.0f} cylinder(s) did not fire at the operating point shown."))
        if c["pmax"] > (220e5 if diesel else 130e5):
            out.append(("look", "Peak pressure", f"{c['pmax'] / 1e5:.0f} bar needs a specially strong engine."))
    floor = float(m.diag[0])
    add("warning" if floor > 0 else "", "Solver", "no value had to be limited.", f"{floor:.0f} cell values came close to a vacuum and were limited; treat the results with care.")
    return out


# --- the document -----------------------------------------------------------------------------------------------
CSS = """
:root{--ink:#16191a;--ink2:#545c5e;--line:#d4d9d8;--paper:#f8f9f8}
*{box-sizing:border-box}body{margin:0;background:#e2e5e5;color:var(--ink);font:400 16px/1.45 "Barlow SC","Arial Narrow",system-ui,sans-serif}
main{max-width:1120px;margin:24px auto;background:var(--paper);padding:44px 52px}
h1{font-size:30px;line-height:1.15;margin:0 0 6px;font-weight:600}h2{font-size:20px;font-weight:600;margin:38px 0 10px;padding-top:12px;border-top:2px solid var(--ink)}
p{max-width:74ch;margin:8px 0}.quiet{color:var(--ink2)}.pair{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,400px),1fr));gap:16px 26px;margin:12px 0}
figure{margin:0;break-inside:avoid}figcaption{color:var(--ink2);font-size:14px;margin-top:3px;max-width:64ch}svg{width:100%;height:auto;display:block}
svg text{font-family:"Barlow SC","Arial Narrow",system-ui,sans-serif}
table{border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:15px;margin:8px 0}th,td{padding:3px 14px 3px 0;text-align:right;border-bottom:1px solid var(--line);white-space:nowrap}
th{font-weight:500;color:var(--ink2);vertical-align:bottom;white-space:normal}td:first-child,th:first-child,th.t{text-align:left}td.t{text-align:left;white-space:normal}
.big{display:flex;flex-wrap:wrap;gap:10px 42px;margin:20px 0 4px}.big div b{display:block;font-size:27px;font-weight:600;line-height:1.1}.big div span{color:var(--ink2);font-size:14px}
.w{font-weight:600}pre{white-space:pre-wrap;font:13px/1.45 ui-monospace,Menlo,Consolas,monospace;background:#eef1f0;padding:14px 16px;overflow-wrap:anywhere}
details{margin:10px 0}summary{cursor:pointer}
@media print{body{background:none}main{margin:0;padding:0;max-width:none}h2{break-after:avoid}details:not([open]){display:none}}
"""


def _fonts():
    out = []
    for w in (400, 600):
        try:
            b = resources.files("gascoustic").joinpath("gui", "static", "fonts", f"barlow-semi-condensed-latin-{w}-normal.woff2").read_bytes()
            out.append(f'@font-face{{font-family:"Barlow SC";font-weight:{w};src:url(data:font/woff2;base64,{base64.b64encode(b).decode()}) format("woff2")}}')
        except OSError:
            pass
    return "".join(out)


def _table(head, rows, text=()):
    e = html.escape
    cell = lambda i, v: f'<td class="t">{e(str(v))}</td>' if i in text else f"<td>{e(v if isinstance(v, str) else _short(v))}</td>"  # noqa: E731
    return "<table><thead><tr>" + "".join(f"<th{' class=t' if i in text else ''}>{e(h)}</th>" for i, h in enumerate(head)) + "</tr></thead><tbody>" + "".join("<tr>" + "".join(cell(i, v) for i, v in enumerate(r)) + "</tr>" for r in rows) + "</tbody></table>"


def _fig(svg, caption=""):
    return f"<figure>{svg}" + (f"<figcaption>{html.escape(caption)}</figcaption>" if caption else "") + "</figure>"


def _dimensions(raw):
    """The numbers of the description, grouped by block."""
    groups = {}
    for n in settings.numbers(raw):
        k = n["path"].split(".")
        if k[0] in ("simulation", "microphones", "probes", "notes", "score", "variables"):
            continue
        groups.setdefault(".".join(k[:-1]) or "general", []).append((k[-1].replace("_", " "), str(n["value"])))
    return [(g, "; ".join(f"{a} {b}" for a, b in v)) for g, v in groups.items()]


def make_report(source, file, rpm=None, speeds=None, point=None, rate=RATE, workers=None, cancel=None, progress=None, notes="") -> Path:
    """Simulate everything that is needed and write the report. progress(fraction, text)."""
    raw, text, name = description(source)
    project = verify(raw)
    net, engine = project.net, project.kind == "engine"
    tell = progress or (lambda f, t: None)
    say = html.escape
    body, live = [], dict(point or {})
    if engine:
        red = float(net.meta.get("redline", 7000))
        if speeds is None:
            lo = max(1000.0, 0.15 * red)
            speeds = np.unique(np.round(np.linspace(lo, red, 12) / 100) * 100)
        speeds = [float(v) for v in speeds]
        rows, done = [None] * len(speeds), 0
        for i, r in parallel(lambda v: {**evaluate(raw, None, {**live, "rpm": v}, CURVE, rate, cancel=cancel), "rpm": v}, speeds, workers, cancel):
            if isinstance(r, Exception):
                raise r
            rows[i], done = r, done + 1
            tell(0.45 * done / len(speeds), f"full-load curve, {done} of {len(speeds)} speeds")
        best_t, best_p = max(rows, key=lambda r: r["torque"]), max(rows, key=lambda r: r["power"])
        rpm = float(rpm or best_t["rpm"])
        tell(0.5, f"operating point at {rpm:.0f} rpm")
        run = simulate(raw, None, {**live, "rpm": rpm}, (), max(rate, 32000.0), 4, 0.5, cancel=cancel)
    else:
        tell(0.2, "simulating")
        rows, run = [], simulate(raw, None, live, (), max(rate, 32000.0), 4, 0.6, cancel=cancel)
    s, f = run.session, run.figures

    if engine:
        body.append('<div class="big">' + "".join(f"<div><b>{a}</b><span>{b}</span></div>" for a, b in (
            (f"{best_t['torque']:.0f} Nm", f"highest torque, at {best_t['rpm']:.0f} rpm"), (f"{best_p['power'] / 1e3:.0f} kW", f"highest power ({best_p['power'] / 735.5:.0f} PS), at {best_p['rpm']:.0f} rpm"),
            (f"{min((r['bsfc'] for r in rows if r['bsfc'] == r['bsfc']), default=math.nan):.0f} g/kWh", "lowest fuel consumption at full load"), (f"{net.meta['displacement'] * 1e6:.0f} cc" if net.meta.get("displacement") else "", "displacement"))) + "</div>")
        col = lambda k, q=1.0: [r[k] * q if r[k] == r[k] else math.nan for r in rows]  # noqa: E731
        ch = [line_chart([{"x": speeds, "y": col(k, q)}], "Engine speed, rpm", u, t, marks=True, zero=z) for k, q, u, t, z in (
            ("torque", 1, "Nm", "Torque", False), ("power", 1e-3, "kW", "Power", True), ("bmep", 1e-5, "bar", "Mean effective pressure", False), ("ve", 100, "%", "Volumetric efficiency", False),
            ("bsfc", 1, "g/kWh", "Fuel consumption", False), ("dba", 1, "dB(A)", "Noise at the first microphone", False)) if np.isfinite(col(k, q)).any()]
        body.append("<h2>Over engine speed</h2><div class='pair'>" + "".join(_fig(c) for c in ch) + "</div><details><summary>These curves as a table</summary>"
                    + _table(["Speed, rpm"] + [f"{Output.of(k).label}, {Output.of(k).unit}".rstrip(", ") for k in CURVE], [[r["rpm"], *(r[k] * Output.of(k).factor for k in CURVE)] for r in rows]) + "</details>")
    body.append("<h2>Plausibility</h2>" + _table(["Check", "Verdict", "Explanation"], [(a, {"ok": "in order", "look": "have a look", "warning": "warning"}[v], t) for v, a, t in plausibility(s, f, rows)], (1, 2)))

    tell(0.6, "cylinder and waves")
    if engine:
        cyc = record_cycle(s, 3)
        a = analyse_cylinder(s, cyc=cyc)
        ind, th = a["indicator"], a["indicator"]["theta"]
        V, p = np.append(ind["V"], ind["V"][0]), np.append(ind["p"], ind["p"][0])
        body.append(f"<h2>In the cylinder at {f['rpm']:.0f} rpm</h2><div class='pair'>"
                    + _fig(line_chart([{"x": V * 1e6, "y": p / 1e5}], "Volume, cm\u00b3", "bar", "Pressure and volume", zero=True), "The enclosed area is the work of one cycle.")
                    + _fig(line_chart([{"x": V * 1e6, "y": p / 1e5}], "Volume, cm\u00b3", "bar", "The same on logarithmic scales", xlog=True, ylog=True), "Straight flanks mean clean compression and expansion; the lower loop is the gas exchange."))
        if "burn" in a:
            b = a["burn"]
            g = (b["theta"] > -45) & (b["theta"] < 90)
            q = (th > -90) & (th < 120)
            body.append(_fig(line_chart([{"x": th[q], "y": ind["p"][q] / 1e5}], "Crank angle after firing dead centre, degrees", "bar", "Cylinder pressure", zero=True))
                        + _fig(line_chart([{"x": b["theta"][g], "y": np.maximum(b["rate"][g], 0)}], "Crank angle after firing dead centre, degrees", "J per degree", "Heat released by the flame", zero=True),
                               f"10 % burned at {b['ca10']:.0f}, half at {b['ca50']:.0f}, 90 % at {b['ca90']:.0f} degrees after dead centre, worked out from the pressure alone."))
        body.append("</div>")
        c = a["imep"]
        facts = [("Net indicated mean pressure", f"{c['net'] / 1e5:.2f} bar"), ("of which gas exchange", f"{c['pumping'] / 1e5:.2f} bar"), ("Friction", f"{f['fmep'] / 1e5:.2f} bar"), ("Brake mean effective pressure", f"{f['bmep'] / 1e5:.2f} bar"),
                 ("Trapped mass per cycle", f"{a.get('mass', math.nan) * 1e6:.0f} mg"), ("Residual gas", f"{100 * f['residual']:.1f} %"), ("Ignition", f"{f['spark']:.0f} degrees before dead centre"), ("Peak gas temperature (mean over the cylinder)", f"{f['tmax']:.0f} K")]
        body.append(_table(["Quantity", "Value"], facts, (1,)))
        if "balance" in a:
            e = a["balance"]
            body.append("<div class='pair'>" + _fig(bar_chart([(n, 100 * e[k]) for n, k in (("Work at the shaft", "work"), ("Friction", "friction"), ("Heat to the coolant", "coolant"), ("Hot exhaust", "exhaust"), ("Unburned fuel", "unburned"))], "%", "Where the energy of the fuel goes")))
            if a.get("gas"):
                x = a["gas"]
                body.append("<div>" + _table(["Exhaust gas before the catalyst (estimate)", "Dry share", "Per kWh"], [
                    ("Carbon dioxide", f"{x['CO2']:.1f} %", f"{x['CO2_g_kWh']:.0f} g"), ("Carbon monoxide", f"{x['CO']:.2f} %", f"{x['CO_g_kWh']:.0f} g"), ("Oxygen", f"{x['O2']:.2f} %", ""),
                    ("Nitrogen oxides", f"{x['NO_ppm']:.0f} ppm", f"{x['NO_g_kWh']:.1f} g"), ("Hydrocarbons (rough)", f"{x['HC_ppmC']:.0f} ppm C", f"{x['HC_g_kWh']:.1f} g")] if x["CO"] == x["CO"] else [
                    ("Carbon dioxide", f"{x['CO2']:.1f} %", f"{x['CO2_g_kWh']:.0f} g"), ("Oxygen", f"{x['O2']:.2f} %", "")]) + "<p class='quiet'>Trends are reliable, absolute NO within a factor of about 1.5.</p></div>")
            body.append("</div>")
    else:
        cyc = record_cycle(s, 2)
    try:
        start = chambers(s)[0] if engine else net.pipes[0].id
        w = wave_diagram(cyc, way_out(net, start))
        z = (w["z"] - s.net.p) / 1e3
        body.append("<h2>Waves on the way out</h2>" + _fig(heat_map(z, w["x"], w["t"], "Distance along the pipes, m", "Crank angle, degrees" if engine else "Time, ms", "Pressure against the surroundings", "kPa", middle=0.0, w=1040, h=400,
                                                                          marks=[(q["from"], q["to"], q["pipe"]) for q in w["pipes"]]), "Slanted stripes are waves: rising to the right they travel outwards, to the left they come back as echoes. Red is above, blue below the surrounding pressure."))
    except ConfigError:
        pass

    tell(0.75, "noise")
    if len(s.mics):
        parts = []
        x = run.sound()
        fr, db = spectrum_db(x, run.rate)
        parts.append(_fig(line_chart([{"x": fr, "y": db, "width": 1.3}], "Frequency, Hz", "dB", f"Spectrum, {s.mics[0].label}", xlog=True, yrange=(max(db.max() - 80, -20), db.max() + 5), notes=[(f["rpm"] / 60 * net.meta["cylinders"] * 360 / net.meta["period"], "firing")] if engine and net.meta.get("cylinders") else ()), "Each line is a tone; the level is its true sound pressure at that place."))
        t = third_octaves(x, run.rate)
        ok = CENTRES < 0.45 * run.rate
        parts.append(_fig(line_chart([{"x": CENTRES[ok], "y": t[ok]}], "Frequency, Hz", "dB", "Third octaves", xlog=True, marks=True)))
        from .sound import loudness

        N, spec = loudness(x, run.rate)
        facts = [(m.label, f"{run.value(f'spl@{m.id}'):.1f} dB", f"{run.value(f'dba@{m.id}'):.1f} dB(A)") for m in s.mics]
        body.append(f"<h2>Noise{' at ' + format(f['rpm'], '.0f') + ' rpm' if engine else ''}</h2><div class='pair'>" + "".join(parts) + "</div>" + _table(["Microphone", "Level", "A-weighted"], facts)
                    + f"<p>At the first microphone the loudness is {N:.0f} sone ({phon(N):.0f} phon) and the sharpness {sharpness(N, spec):.1f} acum.</p>")
        if engine:
            o, od = orders(x, run.rate, f["rpm"], 10.0)
            k = np.argsort(-od)[:8]
            body.append(_table(["Strongest engine orders", *[f"{o[i]:g}" for i in sorted(k)]], [["Level, dB", *[f"{od[i]:.0f}" for i in sorted(k)]]]))
            try:
                a1, a2 = silencer_ends(net)
                q = transmission_loss(raw, a1, a2, running={**live, "rpm": rpm}, f=np.geomspace(25, 4000, 420))
                keep = q["f"] <= min(q["limit"], 4000)
                body.append("<div class='pair'>" + _fig(line_chart([{"x": q["f"][keep], "y": q["tl"][keep]}], "Frequency, Hz", "dB", "What the exhaust system keeps back", xlog=True, zero=True), f"Transmission loss from the end of '{a1}' to the start of '{a2}', with the gas temperatures and flow at this speed. Beyond {q['limit']:.0f} Hz sound no longer travels as a plane wave and the value would be meaningless.") + "</div>")
            except (ConfigError, np.linalg.LinAlgError):
                pass
    if engine and len(s.mics):
        tell(0.8, "noise over engine speed")
        scan = speed_scan(raw, np.linspace(speeds[0], speeds[-1], 18), point=live, rate=rate, n=workers, cancel=cancel, progress=lambda i, n, r: tell(0.8 + 0.17 * i / n, "noise over engine speed"))
        top = scan["spectrum"].max()
        dom = np.argsort(-scan["orders"].max(0))[:4]
        body.append("<div class='pair'>" + _fig(heat_map(scan["spectrum"], scan["f"], scan["rpm"], "Frequency, Hz", "Engine speed, rpm", "Spectrum over engine speed", "dB", limits=(top - 60, top), xlog=True), "Lines that lean to the right are engine orders, upright ones are resonances of the pipes.")
                    + _fig(line_chart([{"x": scan["rpm"], "y": scan["dba"], "name": "total, dB(A)", "colour": "#16191a", "width": 2.4}] + [{"x": scan["rpm"], "y": scan["orders"][:, i], "name": f"order {scan['order'][i]:g}", "colour": SERIES[n]} for n, i in enumerate(sorted(dom))], "Engine speed, rpm", "dB", "Level and strongest orders")) + "</div>")
    body.append("<h2>Dimensions</h2>" + _table(["Part", "Values"], _dimensions(raw), (1,)))
    body.append("<details><summary>The complete description this report was made from</summary><pre>" + say(text) + "</pre></details>")
    body.append(f"<h2>How far to trust this</h2><p>The gas flow is computed from first principles in one dimension along the pipes, at {s.rate / 1e3:.0f} kHz with {s.sim.model.S.shape[1]} cells. Shock tubes, resonances, wall friction, silencers and "
                "blowdown agree with exact solutions to within a few per cent or better; <code>gascoustic validate</code> repeats these checks on your computer. Combustion, wall heat, friction and turbulence noise use established empirical models. "
                "Without measurements from your engine, expect torque within about 5 to 10 %, levels within a few dB, and much better accuracy for the <em>difference</em> between two versions. Mechanical noise and room echo are not included.</p>")
    try:
        ver = metadata.version("gascoustic")
    except metadata.PackageNotFoundError:
        ver = ""
    page = (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'><title>{say(name)}: simulation report</title><style>{_fonts()}{CSS}</style></head><body><main>"
            f"<h1>{say(name)}</h1><p class='quiet'>Simulation report, {datetime.date.today():%d %B %Y}, Gascoustic {ver}</p>" + (f"<p>{say(project.description)}</p>" if project.description else "")
            + (f"<p>{say(notes)}</p>" if notes else "") + (f"<p class='quiet'>Operating condition: {', '.join(f'{k} {v}' for k, v in live.items())}.</p>" if live else "") + "".join(body) + "</main></body></html>")
    out = Path(file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    tell(1.0, "done")
    return out
