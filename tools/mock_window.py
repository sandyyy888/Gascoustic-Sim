"""Development helper for the window: serves the static files with a make-believe simulation.

    python tools/mock_window.py [--port 8900] [--model i4|turbo|v8|empty]

It speaks the protocol of docs/ARCHITECTURE.md, so the workbench can be developed and tested without
the solver. The numbers are invented; nothing here is physics.
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import math
import struct
from pathlib import Path

import numpy as np
from aiohttp import WSMsgType, web

from gascoustic.parts.library import CATEGORIES, PIPE, TYPES, asdict
from gascoustic.units import UNITS, parse

STATIC = Path(__file__).parents[1] / "src" / "gascoustic" / "gui" / "static"
FREE = {}


def library():
    def clean(t):  # unlike a plain truth test this keeps zeros: "0" and "not given" are different things
        d = asdict(t)
        keep = lambda v: v is not None and v != "" and v is not False  # noqa: E731
        d["params"] = [{k: v for k, v in p.items() if keep(v) or (k == "default" and v is False)} for p in d["params"]]
        d["ports"] = [{k: v for k, v in p.items() if keep(v)} for p in d["ports"]]
        return d

    turbo = {"id": "turbocharger", "title": "Turbocharger", "category": "boost", "summary": "Compressor and turbine on one shaft, with a wastegate.",
             "model": {"parts": {"comp": {"type": "compressor", "at": [-60, 0]}, "turb": {"type": "turbine", "at": [60, 0]}, "gate": {"type": "relief_valve", "at": [60, -110], "watches": "sense"}},
                       "pipes": {}, "links": [["comp.shaft", "turb.shaft"]]}}
    return {"categories": [{"id": i, "title": t, "types": [k for k, v in TYPES.items() if v.category == i]} for i, t in CATEGORIES],
            "types": {k: clean(v) for k, v in TYPES.items()}, "pipe": clean(PIPE), "assemblies": [turbo],
            "units": {d: {u: list(f) if isinstance(f, tuple) else f for u, f in t.items()} for d, t in UNITS.items()}}


# --- sample models ------------------------------------------------------------------------------------
def engine(n=4, banks=1, turbo=False, name="Inline-four 2.0 L"):
    parts, pipes, links = {}, {}, []
    per = n // banks
    order = {4: [0, 540, 180, 360], 8: [0, 90, 270, 180, 450, 360, 540, 630], 1: [0]}[n]
    y0, dy = 160, 200
    XS = [700] if banks == 1 else [1000, 400]  # V engines: banks side by side, exhaust outside, plenum between them
    yc, H = y0 + (per - 1) * dy / 2 - 90, (per - 1) * dy + 60
    px, pw = (330, 90) if banks == 1 else (700, 120)
    parts["plenum"] = {"type": "volume", "at": [px, yc], "size": [pw, H], "volume": "2.5 L", "label": "Plenum"}
    P = 2 * (pw + H)
    for i in range(n):
        b, k = divmod(i, per)
        X, c, yy, s = XS[b], i + 1, y0 + k * dy, 1 if b == 0 else -1
        flip = {} if s > 0 else {"flip": True}
        parts[f"cyl{c}"] = {"type": "cylinder", "at": [X, yy], "bore": "86 mm", "stroke": "86 mm", "rod": "145 mm", "fires_at": f"{order[i]} deg"}
        parts[f"iv{c}"] = {"type": "valve", "at": [X - s * 24, yy - 82], **flip, "role": "intake", "count": 2, "diameter": "33 mm", "lift": "9.5 mm"}
        parts[f"ev{c}"] = {"type": "valve", "at": [X + s * 24, yy - 82], **({"flip": True} if s > 0 else {}), "role": "exhaust", "count": 2, "diameter": "28 mm", "lift": "9 mm", "opens": "50 deg", "closes": "14 deg"}
        parts[f"plug{c}"] = {"type": "spark_plug", "at": [X, yy - 80]}
        links += [[f"iv{c}.seat", f"cyl{c}.head:{0.5 - s * 0.3}"], [f"ev{c}.seat", f"cyl{c}.head:{0.5 + s * 0.3}"], [f"plug{c}.tip", f"cyl{c}.head:0.5"], [f"cyl{c}.crank", f"crank.pins:{0.5 if banks == 1 else 0.7 if s > 0 else 0.3}"]]
        yport = yy - 90
        t = (pw + (yport - (yc - H / 2))) / P if s > 0 else (2 * pw + H + (yc + H / 2 - yport)) / P
        pipes[f"runner{c}"] = {"from": f"plenum.port:{t:.4f}", "to": f"iv{c}.port", "length": "330 mm", "diameter": "40 mm"}
        parts[f"inj{c}"] = {"type": "injector", "at": [X - s * 100, yport - 27], "lambda": 0.9}
        links.append([f"inj{c}.tip", f"runner{c}@0.7"])
    ycr = y0 + (per - 1) * dy + 130
    xc = sum(XS) / banks
    parts["crank"] = {"type": "crankshaft", "at": [xc, ycr], "redline": "7000 rpm"}
    parts["dyno"] = {"type": "dyno", "at": [xc + 150, ycr]}
    links.append(["crank.out", "dyno.shaft"])
    if banks == 1:
        x0, yi = 190, yc
        pipes["duct"] = {"from": "throttle.out", "to": f"plenum.port:{(pw + H + pw + H / 2) / P:.4f}", "length": "120 mm", "diameter": "64 mm"}
    else:
        x0, yi = 560, yc - H / 2 - 90
        pipes["duct"] = {"from": "throttle.out", "to": f"plenum.port:{pw / 2 / P:.4f}", "length": "120 mm", "diameter": "80 mm"}
    parts["throttle"] = {"type": "throttle", "at": [x0, yi], "diameter": "60 mm"}
    parts["filter"] = {"type": "air_filter", "at": [x0 - 160, yi]}
    pipes["snorkel"] = {"from": [x0 - 300, yi], "to": "filter.in", "length": "200 mm", "diameter": "68 mm"}
    pipes["duct0"] = {"from": "filter.out", "to": "throttle.in", "length": "400 mm", "diameter": "68 mm"}
    for b in range(banks):
        s, flip = (1, {}) if b == 0 else (-1, {"flip": True})
        x, tag = XS[b] + s * 330, "" if banks == 1 else "RL"[b]
        parts[f"col{tag}"] = {"type": "collector", "at": [x, yc], **flip}
        for k in range(per):
            pipes[f"primary{b * per + k + 1}"] = {"from": f"ev{b * per + k + 1}.port", "to": f"col{tag}.in:{(k + 0.5) / per:.3f}", "length": "=primary", "diameter": "40 mm"}
        if turbo:
            parts["turb"] = {"type": "turbine", "at": [x + 170, yc + 130]}
            parts["comp"] = {"type": "compressor", "at": [x + 20, yc + 130], "flip": True}
            links.append(["comp.shaft", "turb.shaft"])
            pipes["down"] = {"from": "col.out", "to": "turb.in", "length": "150 mm", "diameter": "45 mm"}
            pipes["dump"] = {"from": "turb.out", "to": "cat.in", "length": "600 mm", "diameter": "63 mm"}
            parts["cat"] = {"type": "catalyst", "at": [x + 360, yc + 130]}
            y2, x2 = yc + 130, x + 520
        else:
            parts[f"cat{tag}"] = {"type": "catalyst", "at": [x + s * 170, yc], **flip}
            pipes[f"mid{tag}"] = {"from": f"col{tag}.out", "to": f"cat{tag}.in", "length": "250 mm", "diameter": "50 mm"}
            y2, x2 = yc, x + s * 380
        parts[f"muffler{tag}"] = {"type": "absorber" if b == 0 else "chamber_muffler", "at": [x2, y2], **flip}
        pipes[f"pipe{tag}"] = {"from": f"cat{tag}.out", "to": f"muffler{tag}.in", "length": "1.3 m", "diameter": "57 mm"}
        pipes[f"tail{tag}"] = {"from": f"muffler{tag}.out", "to": [x2 + s * 180, y2], "length": "500 mm", "diameter": "57 mm"}
    return {"name": name, "description": "A made-up engine to try the window with.", "ambient": {"pressure": "1.013 bar", "temperature": "25 degC"}, "fuel": "gasoline", "octane": 95,
            "variables": {"primary": "380 mm"}, "parts": parts, "pipes": pipes, "links": links,
            "probes": [{"id": "p1", "part": "cyl1", "quantity": "pressure", "label": "Cylinder 1"}, {"id": "p2", "pipe": "primary1", "x": 0.03, "quantity": "pressure", "label": "Exhaust port 1"},
                       {"id": "p3", "pipe": "runner1", "x": 0.3, "quantity": "pressure", "label": "Intake port 1"}],
            "microphones": [{"id": "rear", "distance": "0.5 m", "angle": "45 deg", "label": "0.5 m from the tailpipe, 45 deg"}], "run": {"rpm": "3000 rpm", "throttle": 1}}


MODELS = {"i4": lambda: engine(), "turbo": lambda: engine(turbo=True, name="Inline-four 2.0 L turbo"), "v8": lambda: engine(8, 2, name="V8 5.0 L cross-plane"),
          "single": lambda: engine(1, name="Single 450 cc"),
          "empty": lambda: {"name": "Untitled", "description": "", "fuel": "gasoline", "parts": {}, "pipes": {}, "links": [], "probes": []}}
PRESETS = [("i4", "Inline-four 2.0 L", "engine", "Naturally aspirated DOHC four with 4-2-1 headers, catalyst and an absorptive muffler."), ("turbo", "Inline-four 2.0 L, turbo", "engine", "Compressor and turbine on one shaft."),
           ("v8", "V8 5.0 L cross-plane", "engine", "Uneven pulses per bank make the burble."), ("single", "Single 450 cc", "engine", "One big cylinder.")]


# --- make-believe simulation -----------------------------------------------------------------------------
def si(v, dim, default):
    try:
        return parse(v, dim) if v is not None and not (isinstance(v, str) and v.startswith("=")) else default
    except ValueError:
        return default


def packed(kind, header, *arrays):
    h = json.dumps(header).encode()
    h += b" " * (-(len(h) + 8) % 8)
    return struct.pack("<II", kind, len(h)) + h + b"".join(np.ascontiguousarray(a).tobytes() for a in arrays)


class Mock:
    def __init__(self, model):
        self.model, self.saved, self.source, self.paused, self.listen, self.t = model, None, "i4", False, ["mic", 0], 0.0
        self.gen = 0
        self.ctl = {"rpm": 3000.0, "throttle": 1.0, "load": 0.0, "spark": 0.0, "lambda": 0.9}
        self.mode = "dyno"
        self.bind()

    def bind(self):
        m = self.model
        self.pipes, self.nodes, self.valves, self.rotors, self.parts, pos = {}, [], [], [], {}, 0
        for k, q in m.get("pipes", {}).items():
            L = si(q.get("length"), "length", 0.38)
            n = max(3, round(L / 0.03))
            d = si(q.get("diameter"), "length", 0.05)
            d1 = si(q.get("diameter_end"), "length", d)
            cut = n // 2 if k == "duct0" else n  # one pipe in two stretches, as with a branch
            self.pipes[k] = {"start": pos, "n": n, "cells": [[pos, cut], [pos + cut, n - cut]] if cut < n else [[pos, n]], "d": np.linspace(d, d1, 9).round(5).tolist(), "length": L, "channels": 1}
            pos += n
        for k, p in m.get("parts", {}).items():
            t, b = p.get("type"), {}
            if t in ("cylinder", "opposed_cylinder", "rotor", "volume", "junction", "collector", "air_filter", "supply", "mouth_hole", "x_pipe"):
                b["node"] = len(self.nodes)
                self.nodes.append(k)
            if t == "cylinder":
                s = si(p.get("stroke"), "length", 0.086)
                b.update(cyl=0, r=s / 2, l=si(p.get("rod"), "length", 1.7 * s), cr=10.5, period=720, phase=si(p.get("fires_at"), "angle", 0), rotor=0, ratio=1)
            if t == "rotor":
                b.update(cyl=0, period=1080, phase=si(p.get("fires_at"), "angle", 0), rotor=0, ratio=1, nodes=[b["node"]] * 3, e=0.015, r=0.105)
            if t in ("valve", "relief_valve", "reed_valve", "throttle", "flap"):
                b.update(valve=len(self.valves), lift=0.0095, area=8.2e-4)
                self.valves.append(k)
            if t in ("compressor", "turbine", "blower"):
                b.update(rotor=1, ratio=1)
            if t in ("crankshaft", "dyno", "load", "vehicle", "camshaft", "flywheel", "gear", "clutch", "motor"):
                b.update(rotor=0, ratio=1)
            roles = {"catalyst": ["in", "core", "out"], "filter_dpf": ["in", "core", "out"], "absorber": ["core", "shell"], "chamber_muffler": ["chamber1"], "cooler": ["in", "core", "out"], "resonator": ["in"], "quarter_wave": ["in", "tube"],
                     "box_muffler": ["shell"]}.get(t)
            if roles:
                b["cells"] = []
                for r in roles:
                    b["cells"].append([pos, 8, r])
                    pos += 8
            self.parts[k] = b
        self.gen += 1
        self.rotors = ["crank", "turbo"]
        self.cells = max(pos, 1)
        self.host = {}
        for a, b in m.get("links", []):
            for u, v in ((a, b), (b, a)):
                self.host.setdefault(u.split(".")[0], []).append(v.split(".")[0].split("@")[0].split(":")[0])

    def problems(self):
        out, m = [], self.model
        parts = m.get("parts", {})
        linked = {r.split(":")[0] for ln in m.get("links", []) for r in ln}
        for k, p in parts.items():
            t = TYPES.get(p.get("type"))
            if not t:
                out.append({"level": "error", "id": k, "key": "type", "text": f"there is no part type '{p.get('type')}'"})
                continue
            for q in t.params:
                v = p.get(q.id)
                if v is None or q.dim in ("choice", "switch", "text", "table", "signal", "count") or (isinstance(v, str) and v.startswith("=")):
                    continue
                try:
                    x = parse(v, q.dim, q.label)
                    if (q.lo is not None and x < q.lo) or (q.hi is not None and x > q.hi):
                        out.append({"level": "error", "id": k, "key": q.id, "text": f"{q.label} = {v} is outside the allowed range"})
                except ValueError as e:
                    out.append({"level": "error", "id": k, "key": q.id, "text": str(e)})
            if t.id == "cylinder":
                if f"{k}.crank" not in linked:
                    out.append({"level": "error", "id": k, "key": None, "text": f"{k} is not linked to a crankshaft, so its piston cannot move"})
                near = [parts[h]["type"] for h in self.host.get(k, []) if h in parts]
                if "spark_plug" not in near:
                    out.append({"level": "warning", "id": k, "key": None, "text": f"{k} has no spark plug and will not fire"})
            if t.id == "valve" and f"{k}.seat" not in linked:
                out.append({"level": "warning", "id": k, "key": None, "text": f"{k} is not on a cylinder; it opens to the air"})
        if parts and not any(p.get("type") in ("dyno", "load", "vehicle") for p in parts.values()) and any(p.get("type") == "crankshaft" for p in parts.values()):
            out.append({"level": "info", "id": "crank", "key": None, "text": "Nothing brakes the engine, so it revs freely"})
        return out

    def ang(self, t):
        return (self.ctl["rpm"] * 6 * t) % 2160

    def capture(self):
        nc, cyl = 120, [k for k, b in self.parts.items() if b.get("period")]
        T = 120 / max(self.ctl["rpm"], 100) if cyl else 0.02
        tt = np.linspace(0, T, nc, endpoint=False)
        ang = (self.ctl["rpm"] * 6 * tt) % 2160
        P, Tm, U, Y = (np.zeros((nc, self.cells)) for _ in range(4))
        P[:] = 101325
        Tm[:] = 300
        for k, b in self.pipes.items():
            q = self.model["pipes"][k]
            hot = any(w in k for w in ("prim", "ex", "col", "mid", "tail", "pipe", "down", "dump", "cat"))
            x = np.linspace(0, 1, b["n"])
            ph = (sum(map(ord, k)) * 37 % 360)
            amp = 28000 if "prim" in k else 9000 if hot else 6000
            w = np.radians(ang[:, None] - ph - 260 * x[None, :])
            s = slice(b["start"], b["start"] + b["n"])
            P[:, s] += amp * (np.exp(-((((np.degrees(w) + 360) % 720) - 180) / 55) ** 2) * 1.6 - 0.35 * np.cos(w * 1.5))
            U[:, s] = (90 if hot else 45) * (np.cos(w) + 0.6)
            Tm[:, s] = (1050 - 380 * x) if hot else 310 + 15 * x
            Y[:, s] = 0.98 if hot else 0.0
            _ = q
        for k, b in self.parts.items():
            for j, (s, n, _r) in enumerate(b.get("cells", [])):
                w = np.radians(ang[:, None] - 60 * j - 200 * np.linspace(0, 1, n)[None, :])
                P[:, s:s + n] += 6000 * np.sin(w)
                Tm[:, s:s + n] = 800
                U[:, s:s + n] = 40 + 25 * np.cos(w)
                Y[:, s:s + n] = 0.98
        N = np.zeros((nc, 4, max(len(self.nodes), 1)), np.float32)
        N[:, 0], N[:, 1] = 101325, 320
        for i, k in enumerate(self.nodes):
            b = self.parts[k]
            if "period" in b:
                th = ((ang - b["phase"]) % b["period"])
                s = np.where(th > b["period"] / 2, th - b["period"], th)
                vol = 0.055 + 0.5 * (1 - np.cos(np.radians(th)))
                p = np.where(np.abs(s) < 180, 1.1e5 * (1.05 / vol) ** 1.3, 1.0e5)
                p = np.where((s > -5) & (s < 170), p * (1 + 2.6 * np.exp(-np.clip(s, 0, 200) / 60)), p)
                N[:, 0, i], N[:, 1, i], N[:, 2, i] = p, np.where((s > -15) & (s < 200), 2400 - 8 * np.clip(s, 0, 200), 420), np.where((s > 0) & (s < 330), 0.95, 0.03)
            else:
                N[:, 0, i] += 3500 * np.sin(np.radians(ang + 40 * i))
        V = np.zeros((nc, len(self.valves)), np.float32)
        for i, k in enumerate(self.valves):
            p = self.model["parts"][k]
            if p["type"] == "valve":
                host = next((h for h in self.host.get(k, []) if h in self.parts and "period" in self.parts[h]), None)
                th = (ang - (self.parts[host]["phase"] if host else 0)) % 720
                o, c = si(p.get("opens"), "angle", 12), si(p.get("closes"), "angle", 50)
                a, e = (360 - o, 540 + c) if p.get("role", "intake") == "intake" else (180 - o, 360 + c)
                z = (th - a) / (e - a)
                V[:, i] = np.where((z > 0) & (z < 1), np.sin(np.pi * np.clip(z, 0, 1)) ** 1.6, 0)
            else:
                V[:, i] = self.ctl["throttle"] if p["type"] == "throttle" else 0.3
            V[:, i] *= 8.2e-4  # the open area in m2
        R = np.stack([ang, (ang * 23.7) % 360], 1).astype("<f4")
        self.table = {}  # one cycle of every probe, for the stream
        for p in self.model.get("probes", []):
            if p.get("pipe") in self.pipes:
                b = self.pipes[p["pipe"]]
                i = b["start"] + min(int(si(p.get("x", 0), "length", 0) / b["length"] * b["n"]), b["n"] - 1)
                q = {"temperature": Tm, "velocity": U}.get(p.get("quantity"), P)
                y = q[:, i] * (1 + 0.004 * np.sin(np.radians(ang * 23)))
            elif p.get("part") in self.parts and "node" in self.parts[p["part"]]:
                y = N[:, 1 if p.get("quantity") == "temperature" else 0, self.parts[p["part"]]["node"]]
            else:
                y = np.full(nc, 101325.0)
            self.table[p["id"]] = y
        self.cycle = ang
        K = 3 + np.abs(U) * 0.12
        cells = np.stack([P, Tm, U, Y, K], 1)
        lo, hi = cells.min((0, 2)), cells.max((0, 2)) + 1e-3
        q = ((cells - lo[None, :, None]) / (hi - lo)[None, :, None] * 65535).astype("<u2")
        head = {"engine": bool(cyl), "frames": 960, "every": 8, "rate": 24000, "snaps": nc, "cells": int(self.cells), "nodes": N.shape[2], "lo": lo.tolist(), "hi": hi.tolist(), "fields": ["p", "T", "u", "y", "k"],
                "crank": ang.round(2).tolist() if cyl else [], "rpm": self.ctl["rpm"], "t": self.t, "valves": V.shape[1], "rotors": 2}
        pad = np.zeros((-q.size) % 4, "<u2")
        return packed(2, head, q, pad, N, V, R)

    def stream(self, n=120, rate=24000.0):
        """5 ms of every probe, as gui/live.py sends it."""
        eng = any(b.get("period") for b in self.parts.values())
        t = self.t + np.arange(1, n + 1) / rate
        self.t = float(t[-1])
        self.a = (getattr(self, "a", 0.0) + self.ctl["rpm"] * 6 * n / rate) % 720
        ang = (self.a - self.ctl["rpm"] * 6 * np.arange(n - 1, -1, -1) / rate) % 720
        f = self.ctl["rpm"] / 30 if eng else 440.0
        noise = np.random.normal(0, 1, n)
        raw = 3 * sum(np.sin(2 * np.pi * f * k * t + k * k) / k**1.4 for k in range(1, 9)) + 0.05 * noise
        m = np.interp(np.arange(2 * n) / 2, np.arange(n), raw) * 0.03
        items = [p for p in self.model.get("probes", []) if p["id"] in getattr(self, "table", {})]
        head = {"na": 2 * n, "n": n, "rate": rate, "gen": self.gen, "t": round(self.t, 4), "ids": [p["id"] for p in items], "np": len(items)}
        parts = [m.astype("<f4"), raw.astype("<f4")]
        if eng:
            w = self.ctl["rpm"] * math.pi / 30
            tq = 200 + 3 * math.sin(self.t * 9)
            head |= {"angle": 1, "period": 720, "v": [round(self.ctl["rpm"] + 2 * math.sin(40 * self.t), 2), round(tq, 3), round(tq * w, 1), 0.971, 84.2e5 + 4e4 * math.sin(77 * self.t), 12.6e5, 29.7, 252.0, 0, 0.5]}
            a = ang.astype("<f4")
            a[a >= 720] = 0
            parts.append(a)
        for p in items:
            y = self.table[p["id"]]
            parts.append((np.interp(ang, self.cycle[: len(y)] % 720, y, period=720) if eng else y.mean() + 40 * np.sin(2 * np.pi * f * t)).astype("<f4"))
        return packed(5, head, *parts)

    def controls(self):
        eng = any(b.get("period") for b in self.parts.values())
        items = [] if not eng else [
            {"name": "rpm", "label": "Engine speed", "lo": 500, "hi": 7200, "step": 10, "unit": "rpm", "scale": 1, "value": self.ctl["rpm"], "group": "main"}, {"name": "throttle", "label": "Throttle", "lo": 0, "hi": 1, "step": 0.01, "unit": "%", "scale": 1, "value": self.ctl["throttle"], "group": "main"},
            {"name": "load", "label": "Brake load at 1000 rpm", "lo": 0, "hi": 12, "step": 0.1, "unit": "Nm", "scale": 1, "value": self.ctl["load"], "group": "main"}, {"name": "spark", "label": "Ignition shift", "lo": -30, "hi": 45, "step": 0.5, "unit": "deg", "scale": 1, "value": 0, "group": "more"},
            {"name": "ign", "label": "Ignition", "lo": 0, "hi": 1, "step": 1, "unit": "switch", "scale": 1, "value": 1, "group": "more"}]
        for k, p in self.model.get("parts", {}).items():
            if p.get("type") == "knob":
                items.append({"name": k, "label": p.get("name", k), "lo": 0, "hi": 1, "step": 0.01, "unit": p.get("unit", ""), "scale": 1, "value": p.get("value", 0.5), "group": "main"})
        return {"type": "controls", "items": items, "mode": self.mode}

    def project(self):
        eng = any(b.get("period") for b in self.parts.values())
        return {"type": "project", "name": self.model.get("name", ""), "description": self.model.get("description", ""), "kind": "model", "engine": eng, "source": self.source, "meta": {"cylinders": 4, "period": 720, "idle": 850, "redline": 7000, "phases": [0]} if eng else {},
                "gases": ["air", "burned", "fuel"], "ambient": {"p": 101325, "T": 298.15}, "notes": [], "score": [], "mics": [{"id": "rear", "label": "0.5 m from the tailpipe, 45 deg"}, {"id": "bay", "label": "0.5 m from the intake"}], "listen": self.listen,
                "cells": self.cells, "rate": 24000, "detail": "auto", "window": 20, "quantities": ["pressure", "sound", "temperature", "velocity", "mach", "mass_flow"], "text": json.dumps(self.model, indent=1)}

    def bound(self):
        return {"type": "bound", "pipes": self.pipes, "parts": self.parts, "nodes": self.nodes, "valves": self.valves, "rotors": self.rotors}

    def probes(self):
        unit = {"temperature": "K", "velocity": "m/s", "mach": "", "mass_flow": "kg/s", "speed": "rpm", "torque": "Nm"}
        return {"type": "probes", "items": [{"id": p["id"], "quantity": p["quantity"], "label": p.get("label", p["id"]), "unit": unit.get(p["quantity"], "Pa"),
                                             "at": {"pipe": p["pipe"], "x": si(p.get("x"), "length", 0)} if p.get("pipe") else {"part": p.get("part")}} for p in self.model.get("probes", [])]}


async def websocket(request):
    ws = web.WebSocketResponse(max_msg_size=8 << 20)
    await ws.prepare(request)
    m: Mock = request.app["mock"]
    log = request.app["log"]

    async def say(d):
        await (ws.send_bytes(d) if isinstance(d, bytes) else ws.send_str(json.dumps(d)))

    async def announce(model=True):
        if model:
            await say({"type": "model", "model": m.model, "source": m.source, "saved": m.saved})
        await say(m.project())
        await say(m.bound())
        await say(m.probes())
        await say(m.controls())
        await say({"type": "problems", "items": m.problems()})
        await say({"type": "ready"})
        await say({"type": "paused", "value": m.paused})
        await say(m.capture())

    async def pump():
        loop, k, t0 = asyncio.get_running_loop(), 0, None
        while True:
            await asyncio.sleep(0.004)
            if m.paused or not m.parts:
                t0 = None
                continue
            if t0 is None:
                t0, k = loop.time(), 0
            while k * 0.005 < loop.time() - t0:
                k += 1
                if hasattr(m, "table"):
                    await say(m.stream())
                if k % 50 == 0:
                    await say({"type": "status", "speed": 1.52, "rate": 24000, "t": m.t, "floors": 0})
                if k % 200 == 0:
                    await say(m.capture())

    async def hello():
        await say({"type": "presets", "items": [{"id": i, "name": n, "kind": k, "description": d} for i, n, k, d in PRESETS]})
        await announce()

    await hello()  # like the real server: a new page gets everything at once
    task = asyncio.create_task(pump())
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            c = json.loads(msg.data)
            cmd = c.pop("cmd")
            log.append({"cmd": cmd, **{k: v for k, v in c.items() if k != "model"}})
            if cmd == "hello":
                await hello()
            elif cmd == "load":
                m.__init__(MODELS.get(c["source"], MODELS["i4"])())
                m.source = c["source"]
                await say({"type": "busy", "text": f"Preparing {m.model['name']}"})
                await asyncio.sleep(0.15)
                await announce()
            elif cmd in ("new", "wizard"):
                spec = c.get("spec") or {}
                m.__init__(MODELS["empty"]() if cmd == "new" else engine(int(spec.get("cylinders", 4)) if int(spec.get("cylinders", 4)) in (1, 4, 8) else 4, 2 if spec.get("layout") == "v" else 1, spec.get("induction") == "turbo", spec.get("name") or "New engine"))
                m.source = None
                await announce()
            elif cmd == "model":
                m.model = c["model"]
                m.bind()
                await announce(False)
            elif cmd == "param":
                tgt = m.model["parts"].get(c["id"]) or m.model["pipes"].get(c["id"])
                if tgt is not None:
                    tgt[c["key"]] = c["value"]
                    m.bind()
                    await say(m.bound())
                    await say({"type": "problems", "items": m.problems()})
            elif cmd == "open_text":
                try:
                    m.__init__(json.loads(c["text"]))
                    await announce()
                except ValueError:
                    await say({"type": "error", "text": "the file is not a description this helper can read"})
            elif cmd == "save":
                if c["name"] == "My header test" and not c.get("overwrite"):
                    await say({"type": "error", "code": "exists", "name": c["name"], "text": "a project with this name exists"})
                    continue
                m.saved = c.get("name")
                await say({"type": "saved", "name": m.saved})
            elif cmd == "text":
                await say({"type": "text", "text": json.dumps(m.model, indent=1)})
            elif cmd == "apply":
                try:
                    m.model = json.loads(c["text"])
                    m.bind()
                    await say({"type": "model", "model": m.model, "source": m.source, "saved": m.saved, "edit": "Edit text"})
                    await announce(False)
                except ValueError as e:
                    await say({"type": "error", "text": f"line {getattr(e, 'lineno', '?')}: {e}"})
            elif cmd == "projects":
                await say({"type": "projects", "items": [{"name": "My header test", "changed": "2026-12-27 18:40"}, {"name": "Flute with helium", "changed": "2026-12-20 09:12"}], "folder": "Documents/Gascoustic"})
            elif cmd == "set":
                m.ctl[c["name"]] = c["value"]
            elif cmd == "mode":
                m.mode = c["value"]
                await say(m.controls())
            elif cmd == "pause":
                m.paused = c["value"]
                await say({"type": "paused", "value": m.paused})
            elif cmd == "restart":
                m.paused = False
                await announce(False)
            elif cmd == "listen":
                m.listen = [c["kind"], c["id"]]
                await say({"type": "listen", **c})
            elif cmd == "probe_add":
                ids = {p["id"] for p in m.model.setdefault("probes", [])}
                i = c.get("id") or next(f"probe{k}" for k in range(1, 99) if f"probe{k}" not in ids)
                x = c.get("x", 0)
                m.model["probes"].append({"id": i, "quantity": c["quantity"], **({"pipe": c["pipe"], "x": x} if c.get("pipe") else {"part": c["part"]}), "label": c.get("label") or i})
                m.gen += 1
                await say(m.probes())
                await say(m.capture())
            elif cmd in ("probe_move", "probe_remove", "probe_quantity"):
                if cmd == "probe_remove":
                    m.model["probes"] = [p for p in m.model["probes"] if p["id"] != c["id"]]
                m.gen += 1
                for p in m.model["probes"]:
                    if p["id"] == c["id"]:
                        p.pop("pipe", None) if "part" in c else p.pop("part", None) if "pipe" in c else None
                        p.update({k: v for k, v in c.items() if k in ("pipe", "x", "quantity", "part")})
                await say(m.probes())
                await say(m.capture())
            elif cmd == "detail":
                await announce(False)
    finally:
        task.cancel()
    return ws


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--port", type=int, default=8900)
    a.add_argument("--model", default="i4", choices=list(MODELS))
    a = a.parse_args()
    app = web.Application()
    app["mock"], app["log"] = Mock(copy.deepcopy(MODELS[a.model]())), []
    app.router.add_get("/", lambda r: web.FileResponse(STATIC / "index.html"))
    app.router.add_get("/library.json", lambda r: web.json_response(library()))
    app.router.add_get("/log", lambda r: web.json_response(app["log"]))
    app.router.add_get("/ws", websocket)
    app.router.add_static("/static/", STATIC)
    print(f"http://127.0.0.1:{a.port}/", flush=True)
    web.run_app(app, host="127.0.0.1", port=a.port, print=None, access_log=None)


if __name__ == "__main__":
    main()
