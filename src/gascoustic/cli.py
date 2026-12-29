"""Command line: open the GUI, or simulate to WAV and CSV files without one."""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np

from .progress import Progress
from .units import ConfigError, parse


def _say(*a):
    print(*a, flush=True)


def _compile_notice():
    from ._jit import FIRST_RUN

    if FIRST_RUN:
        _say("First run: compiling the solver for this computer (about 20-60 s, only once)...")


def _set(session, items):
    for it in items or []:
        if "=" not in it:
            raise ConfigError(f"--set expects name=value, got '{it}'")
        k, v = it.split("=", 1)
        try:
            session.sim.set(k.strip(), parse(v, "number", k), now=True)
        except ValueError as e:
            raise ConfigError(str(e)) from None


def _add_probes(project, items):
    for it in items or []:
        # pipe:position[:quantity] or node[:quantity]
        parts = it.split(":")
        net = project.net
        if parts[0] in net.nodes:
            net.probe(it, node=parts[0], kind=parts[1] if len(parts) > 1 else "pressure")
        else:
            try:
                p = net.get_pipe(parts[0])
            except ValueError as e:
                raise ConfigError(str(e)) from None
            x = parts[1] if len(parts) > 1 else "50%"
            pos = p.length * float(x.rstrip("%")) / 100 if x.endswith("%") else parse(x, "length", it)
            net.probe(it, pipe=p.id, x=pos, kind=parts[2] if len(parts) > 2 else "pressure")


def engine_table(e):
    return (f"  speed      {e['rpm']:8.0f} rpm      torque  {e['torque']:8.1f} Nm     power {e['power'] / 1e3:7.1f} kW ({e['power'] / 735.5:.0f} PS)\n"
            f"  BMEP       {e['bmep'] / 1e5:8.2f} bar      IMEP    {e['imep'] / 1e5:8.2f} bar    friction {e['fmep'] / 1e5:.2f} bar\n"
            f"  vol. eff.  {e['ve'] * 100:8.1f} %        residual {e['residual'] * 100:7.1f} %      exhaust valve opening {e['t_exhaust']:.0f} K\n"
            f"  peak p     {e['pmax'] / 1e5:8.1f} bar      peak T  {e['tmax']:8.0f} K      CA50 {e['ca50']:.1f} deg, ignition {e['spark']:.1f} deg BTDC\n"
            f"  fuel       {e['fuel_kg_h']:8.2f} kg/h     BSFC    {e['bsfc']:8.0f} g/kWh  misfires {e['misfires']}, knock index {e['knock']:.2f}"
            + ("  << knocks" if e["knock"] >= 1 else ""))


def _write_outputs(session, block, out: Path, args):
    from .audio.signal import Resampler, spl, spl_a, write_wav

    out.mkdir(parents=True, exist_ok=True)
    fs = args.wav_rate
    for i, m in enumerate(session.mics):
        x = Resampler(block.rate, fs)(block.mics[i])
        f = out / f"{m.id}.wav"
        scale = write_wav(f, x, fs, args.full_scale, args.bits)
        _say(f"  {f}   {spl(block.mics[i]):.1f} dB, {spl_a(block.mics[i], block.rate):.1f} dB(A) at the microphone ({m.label}); full scale = {scale:.3g} Pa")
    if session.net.probes:
        cols, names = [block.t], ["time_s"]
        if len(session.sim.model.cyl_i):
            cols += [block.crank[:, 0], block.crank[:, 1]]
            names += ["crank_deg", "rpm"]
        for p in session.net.probes:
            y, u = session.probe_signal(block, p["id"])
            cols.append(y)
            names.append(f"{p['id']}.{p['kind']}" + (f"[{u}]" if u else ""))
            if p["kind"] in ("pressure", "sound"):
                write_wav(out / f"probe_{p['id'].replace(':', '_').replace('%', '')}.wav", Resampler(block.rate, fs)(y - y.mean()), fs)
        f = out / "probes.csv"
        step = max(int(args.csv_every), 1)
        np.savetxt(f, np.column_stack(cols)[::step], delimiter=",", header=",".join(names), comments="", fmt="%.7g", encoding="utf-8")
        _say(f"  {f}   {len(names)} columns; pressure probes also as probe_*.wav")


def cmd_render(args):
    from .config import load
    from .session import Session

    project = load(args.config)
    if project.kind == "field":
        from .field2d.cli import render_field

        return render_field(project, args)
    _add_probes(project, args.probe)
    _compile_notice()
    s = Session(project, args.rate)
    for n in s.net.notes:
        _say("  note:", n)
    if args.rpm:
        a = [float(x) for x in args.rpm.split(":")]
        s.sim.set("rpm", a[0], now=True)
        from .net import layout as L

        s.sim.model.crank[0, L.X_OMEGA] = a[0] * math.pi / 30
    if args.throttle is not None:
        s.sim.set("throttle", args.throttle, now=True)
    _set(s, args.set)
    _say(f"{project.name}: {s.sim.model.S.shape[1]} cells, solver rate {s.rate / 1e3:g} kHz")
    s.sim.run(frames=1)
    t0 = time.time()
    w = s.warm_up()
    secs = args.seconds or project.settings["duration"] or 3.0
    blocks, done = [], 0.0
    sweep = args.rpm and ":" in args.rpm
    show = Progress()
    while done < secs - 1e-9:
        dt = min(0.05, secs - done)
        if sweep:
            f = (done + dt) / secs
            s.sim.set("rpm", a[0] + (a[1] - a[0]) * f)
        blocks.append(s.run(dt))
        done += dt
        el = time.time() - t0
        show(done / secs, f"{done:5.2f} / {secs:g} s   ({(w + done) / el:.2f} x real time)")
    show.done()
    from .session import Block

    b = Block.join(blocks)
    e = s.engine()
    if e:
        _say(engine_table(e))
    _write_outputs(s, b, Path(args.out), args)
    if s.sim.model.diag[0] > 0:
        _say(f"  warning: {int(s.sim.model.diag[0])} cell values had to be limited (near-vacuum states); treat the results with care")
    return 0


def cmd_sweep(args):
    """Full-load (or part-load) curve: torque, power and noise against speed."""
    from concurrent.futures import ThreadPoolExecutor

    from .audio.signal import spl_a
    from .config import load
    from .net import layout as L
    from .session import Session

    a = [float(x) for x in args.rpm.split(":")]
    if len(a) != 3 or a[2] <= 0:
        raise ConfigError("--rpm for a sweep is start:stop:step, for example 1000:7000:500")
    speeds = np.arange(a[0], a[1] + 1e-6, a[2])
    project = load(args.config)
    if project.kind != "engine":
        raise ConfigError("sweep needs an engine")
    _compile_notice()
    Session(load(args.config), args.rate).sim.run(frames=1)

    def one(rpm):
        s = Session(load(args.config), args.rate)
        s.sim.set("rpm", rpm, now=True)
        s.sim.model.crank[0, L.X_OMEGA] = rpm * math.pi / 30
        if args.throttle is not None:
            s.sim.set("throttle", args.throttle, now=True)
        _set(s, args.set)
        s.warm_up()
        b = s.run(max(0.25, 4 * 120 / rpm))
        e = s.engine()
        e["dba"] = spl_a(b.mics[0], s.rate) if len(s.mics) else float("nan")
        return e

    _say(f"{project.name}\n    rpm   torque    power    BMEP  vol.eff  peak p   BSFC   {'noise':>6}")
    rows = []
    with ThreadPoolExecutor(args.jobs) as ex:
        for rpm, e in zip(speeds, ex.map(one, speeds)):
            rows.append(e)
            _say(f"  {rpm:5.0f}  {e['torque']:6.1f}Nm {e['power'] / 1e3:6.1f}kW {e['bmep'] / 1e5:6.2f}bar {e['ve'] * 100:6.1f}% {e['pmax'] / 1e5:6.1f}bar {e['bsfc']:6.0f}  {e['dba']:6.1f} dB(A)")
    if args.out:
        f = Path(args.out)
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        _say(f"  written to {f}")
    return 0


def cmd_presets(args):
    from .config import load, preset_names

    for n in preset_names():
        p = load(n)
        _say(f"{n:18s} {p.name}")
        if args.long and p.description:
            _say(f"{'':18s}   {p.description}")
    return 0


def cmd_new(args):
    from .config import read_text

    if len(args.names) > 2:
        raise ConfigError("write: gascoustic new [EXAMPLE] FILE")
    args.file = args.names[-1]
    args.preset = args.names[0] if len(args.names) == 2 else args.preset
    spec = {k: getattr(args, k) for k in ("kind", "cylinders", "layout", "bore", "stroke", "fuel", "induction", "exhaust", "redline") if getattr(args, k)}
    if spec:
        from .parts.text import to_yaml, wizard

        text = to_yaml(wizard({"name": Path(args.file).stem, **spec}))
    else:
        text, _ = read_text(args.preset)
    f = Path(args.file)
    if f.exists() and not args.force:
        raise ConfigError(f"{f} already exists (use --force to overwrite)")
    f.write_text(text, encoding="utf-8")
    _say(f"wrote {f}. Edit it, then: gascoustic gui {f}")
    return 0


def cmd_parts(args):
    """The sidebar as text: all parts, or everything about one."""
    from .parts.library import CATEGORIES, TYPES, describe

    if args.part:
        import difflib

        if args.part not in TYPES:
            near = difflib.get_close_matches(args.part, TYPES, 1)
            raise ConfigError(f"there is no part '{args.part}'" + (f". Did you mean '{near[0]}'?" if near else ""))
        _say(describe(TYPES[args.part]))
        return 0
    for id, title in CATEGORIES:
        _say(f"\n{title}")
        for t in TYPES.values():
            if t.category == id:
                _say(f"  {t.id:17s} {t.title:32s} {t.summary.split('. ')[0].rstrip('.')}")
    _say("\nAll settings of one part: gascoustic parts cylinder")
    return 0


def cmd_check(args):
    """Look for mistakes without simulating."""
    from .config import build_project, read_text

    text, stem = read_text(args.config)
    import yaml

    from .config import _Loader

    raw = yaml.load(text, Loader=_Loader)
    p = build_project(raw, stem, strict=False)
    issues = p.built.model.issues if p.built else []
    for i in issues:
        _say(f"  {i.level:8s}{i.id + ': ' if i.id else ''}{i.text}")
    bad = sum(i.level == "error" for i in issues)
    _say(f"{p.name}: " + (f"{bad} error{'s' if bad > 1 else ''}" if bad else "no errors"))
    return 1 if bad else 0


def cmd_unfold(args):
    """Write a short engine description as parts, pipes and links."""
    from .config import load
    from .parts.text import to_yaml

    p = load(args.config)
    if p.built is None:
        raise ConfigError("this is a 2D field; there is nothing to unfold")
    text = to_yaml(p.raw)
    if args.out:
        f = Path(args.out)
        if f.exists() and not args.force:
            raise ConfigError(f"{f} already exists (use --force to overwrite)")
        f.write_text(text, encoding="utf-8")
        _say(f"wrote {f}")
    else:
        _say(text)
    return 0


def cmd_info(args):
    """Print the network a config expands to: every pipe, node, control and probe name."""
    from .config import load

    p = load(args.config)
    if p.kind == "field":
        _say(json.dumps(p.raw, indent=1, default=str))
        return 0
    s = p.net.build(args.rate or p.settings["sim_rate"])
    _say(f"{p.name} ({p.kind}), solver rate {s.rate / 1e3:g} kHz, {s.model.S.shape[1]} cells")
    _say("pipes:")
    for q in p.net.pipes:
        ds = sorted({round(d * 1e3, 1) for _, d in q.profile})
        _say(f"  {q.id:20s} {q.a.node:>16s} -> {q.b.node:16s} {q.length * 1e3:7.0f} mm  d {'-'.join(f'{d:g}' for d in (ds[0], ds[-1])) if len(ds) > 1 else f'{ds[0]:g}'} mm"
             + (f" x{q.channels}" if q.channels > 1 else "") + f"  {q.n} cells of {q.h * 1e3:.1f} mm")
    kinds = {0: "wall", 1: "volume", 2: "junction", 3: "atmosphere"}
    _say("nodes:    " + ", ".join(f"{n} ({kinds[d['kind']]})" for n, d in p.net.nodes.items()))
    if p.net.necks:
        _say("holes:    " + ", ".join(k["id"] for k in p.net.necks))
    _say("controls: " + ", ".join(sorted(s.controls)))
    _say("probes:   " + ", ".join(q["id"] for q in p.net.probes))
    _say("sources:  " + ", ".join(q["label"] for q in s.sources))
    for n in p.net.notes:
        _say("note:", n)
    return 0


def cmd_bench(args):
    """How fast is this computer? Suggests a solver rate for live play."""
    from .config import load
    from .session import Session

    _compile_notice()
    for name in ("single_450", "i4_2.0", "v8_crossplane"):
        s = Session(load(name), 24000)
        s.run(0.3)
        t = time.perf_counter()
        s.run(0.5)
        x = 0.5 / (time.perf_counter() - t)
        live = 24000 * math.sqrt(0.70 * x)  # the headroom the live view uses; cost grows with the square of the rate
        _say(f"  {name:15s} {x:5.2f} x real time at 24 kHz  -> live up to about {live / 1e3:.0f} kHz solver rate")
    return 0


def cmd_validate(args):
    from .validate import run_all

    _compile_notice()
    return run_all(args.only, args.markdown)


def cmd_gui(args):
    from .gui.server import serve

    return serve(args.config, host=args.host, port=args.port, open_browser=not args.no_browser)


def build_parser():
    p = argparse.ArgumentParser(prog="gascoustic", description="First-principles gas dynamics and acoustics: engines, exhausts, instruments.",
                                epilog="Without a command the GUI opens.")
    sub = p.add_subparsers(dest="cmd")

    g = sub.add_parser("gui", help="open the interactive window in your browser")
    g.add_argument("config", nargs="?", default=None, help="YAML file or preset name")
    g.add_argument("--port", type=int, default=8765)
    g.add_argument("--host", default="127.0.0.1")
    g.add_argument("--no-browser", action="store_true", help="only start the server")
    g.set_defaults(fn=cmd_gui)

    r = sub.add_parser("render", help="simulate and write WAV and CSV files")
    r.add_argument("config")
    r.add_argument("-o", "--out", default="out", help="output folder (default: out)")
    r.add_argument("-s", "--seconds", type=float, default=0.0)
    r.add_argument("--rate", type=float, default=None, help="solver rate in Hz; higher = finer grid, more detail (cost ~ rate^2)")
    r.add_argument("--rpm", help="fixed speed, or start:stop for a sweep during the recording")
    r.add_argument("--throttle", type=float)
    r.add_argument("--set", action="append", metavar="NAME=VALUE", help="set any live control")
    r.add_argument("--probe", action="append", metavar="PIPE:X[:QUANTITY]", help="extra probe, e.g. exhaust1:30mm:temperature or cyl1")
    r.add_argument("--full-scale", type=float, default=None, help="pascal value that maps to digital full scale (default: normalise)")
    r.add_argument("--bits", type=int, default=16, choices=(16, 32), help="32 writes float samples in pascal")
    r.add_argument("--wav-rate", type=int, default=48000)
    r.add_argument("--csv-every", type=int, default=1, help="write every n-th sample to the CSV")
    r.set_defaults(fn=cmd_render)

    w = sub.add_parser("sweep", help="torque, power and noise over engine speed")
    w.add_argument("config")
    w.add_argument("--rpm", default="1000:7000:500", help="start:stop:step")
    w.add_argument("--throttle", type=float)
    w.add_argument("--rate", type=float, default=32000.0)
    w.add_argument("--set", action="append", metavar="NAME=VALUE")
    w.add_argument("--jobs", type=int, default=4, help="parallel runs")
    w.add_argument("-o", "--out", help="CSV file")
    w.set_defaults(fn=cmd_sweep)

    q = sub.add_parser("presets", help="list the built-in examples")
    q.add_argument("-l", "--long", action="store_true")
    q.set_defaults(fn=cmd_presets)

    n = sub.add_parser("new", help="write a file to start from: a complete engine from a few numbers, or a copy of an example")
    n.add_argument("names", nargs="+", metavar="[EXAMPLE] FILE", help="the file to write; with an example's name in front, a copy of it")
    n.add_argument("--from", dest="preset", default="i4_2.0", metavar="EXAMPLE", help="copy this example")
    for k, h in (("kind", "four-stroke, two-stroke or rotary"), ("cylinders", "number of cylinders"), ("layout", "inline, v or flat"), ("bore", 'for example "86 mm"'), ("stroke", 'for example "86 mm"'), ("fuel", "gasoline, diesel, ethanol..."),
                 ("induction", "natural, turbo or blower"), ("exhaust", "street, sport or open"), ("redline", 'for example "7000 rpm"')):
        n.add_argument(f"--{k}", help=h)
    n.add_argument("--force", action="store_true")
    n.set_defaults(fn=cmd_new)

    q = sub.add_parser("parts", help="list all parts, or every setting of one")
    q.add_argument("part", nargs="?")
    q.set_defaults(fn=cmd_parts)

    q = sub.add_parser("check", help="look for mistakes in a file without simulating")
    q.add_argument("config")
    q.set_defaults(fn=cmd_check)

    q = sub.add_parser("unfold", help="write a short engine description as parts, pipes and links")
    q.add_argument("config")
    q.add_argument("-o", "--out")
    q.add_argument("--force", action="store_true")
    q.set_defaults(fn=cmd_unfold)

    i = sub.add_parser("info", help="show the pipes, nodes, controls and probes of a config")
    i.add_argument("config")
    i.add_argument("--rate", type=float, default=None)
    i.set_defaults(fn=cmd_info)

    b = sub.add_parser("bench", help="measure this computer")
    b.set_defaults(fn=cmd_bench)

    v = sub.add_parser("validate", help="check the solver against exact solutions and theory")
    v.add_argument("only", nargs="*", help="names of single checks")
    v.add_argument("--markdown", metavar="FILE", help="also write the results as tables")
    v.set_defaults(fn=cmd_validate)

    from .studio.cli_tools import add_commands

    add_commands(sub)
    return p


def main(argv=None):
    for out in (sys.stdout, sys.stderr):  # an old Windows code page must not stop a result with a ° or a ³
        if hasattr(out, "reconfigure"):
            out.reconfigure(errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        argv = ["gui"]
    args = build_parser().parse_args(argv)
    if not getattr(args, "fn", None):
        build_parser().print_help()
        return 2
    try:
        return args.fn(args) or 0
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:  # the reader of a pipe has seen enough (for example `| head`)
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
