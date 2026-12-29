"""Sensors, controllers and other blocks that turn signals into signals.

They run on the processor beside the solver, every few milliseconds, like a real control unit. A signal
is a plain number in the unit its source shows (bar, degC, rpm...).
"""
from __future__ import annotations

import math

import numpy as np

from ..net import layout as L
from .model import Model, compile_expression

STEP = 0.0025  # seconds between two runs of the control blocks


class Curve:
    """Linear interpolation in rows [x, y]."""

    def __init__(self, rows):
        a = np.array(sorted(rows or [[0, 0], [1, 1]]), float)
        self.x, self.y = a[:, 0], a[:, 1]

    def __call__(self, x):
        return float(np.interp(x, self.x, self.y))


class Surface:
    """Interpolation in rows [x, y, value]. Complete grids are bilinear, loose points inverse-distance."""

    def __init__(self, rows):
        a = np.array(rows, float)
        self.xs, self.ys = np.unique(a[:, 0]), np.unique(a[:, 1])
        self.grid = np.full((len(self.xs), len(self.ys)), np.nan)
        for x, y, v in a:
            self.grid[np.searchsorted(self.xs, x), np.searchsorted(self.ys, y)] = v
        self.points = a if np.isnan(self.grid).any() else None
        if self.points is not None:
            self.scale = np.maximum(np.ptp(a[:, :2], axis=0), 1e-9)

    def __call__(self, x, y):
        if self.points is not None:
            d = (((self.points[:, :2] - (x, y)) / self.scale) ** 2).sum(1)
            w = 1.0 / (d + 1e-9) ** 1.5
            return float((w * self.points[:, 2]).sum() / w.sum())
        rows = [np.interp(y, self.ys, r) for r in self.grid]
        return float(np.interp(x, self.xs, rows))


class Program:
    """All control blocks of a model, in an order in which inputs are known before they are used."""

    def __init__(self, model: Model, net, read):
        """read(part, port): function of the simulation that gives the value a sensor sees."""
        self.model, self.net = model, net
        self.values: dict[tuple, float] = {}
        self.source = {}  # input port -> output port that feeds it
        for a, b in model.links:
            if model.port(a).kind == "signal":
                self.source[b.key] = a.key
        self.blocks = []
        self.t = 0.0
        kinds = ("knob", "sensor", "pid", "lookup", "math", "relay", "generator", "delay", "ecu", "vehicle")
        todo = [p for p in model.parts.values() if p.type.id in kinds]
        done = set()
        while todo:  # feedback loops exist: when nothing is ready, start with the first
            ready = [p for p in todo if all(self.source[k][0] in done or self.source[k][0] not in {q.id for q in todo} for k in self.source if k[0] == p.id)]
            p = (ready or todo)[0]
            todo.remove(p)
            done.add(p.id)
            self.blocks.append((p, getattr(self, "run_" + p.type.id)(p, read)))
        # wires that end at something physical write that part's live input
        self.sinks = [(net.controls[f"{k[0]}.{k[1]}"]["slot"], src) for k, src in self.source.items() if f"{k[0]}.{k[1]}" in net.controls]

    def __bool__(self):
        return bool(self.blocks)

    def value(self, port, default=0.0):
        src = self.source.get(port)
        return self.values.get(src, default) if src else default

    def step(self, sim, dt):
        self.t += dt
        for p, f in self.blocks:
            f(sim, dt)
        for slot, src in self.sinks:
            v = self.values.get(src, 0.0)
            if math.isfinite(v):
                sim.model.ctrl[slot] = v

    # --- the blocks; each returns a function that is called at every step -------------------------------------
    def run_knob(self, p, read):
        slot = self.net.controls[f"{p.id}.value"]["slot"]

        def f(sim, dt):
            self.values[(p.id, "out")] = float(sim.model.ctrl[slot])

        return f

    def run_sensor(self, p, read):
        get, tau = read(p), max(p["filter"], 1e-6)
        state = [None]

        def f(sim, dt):
            x = get(sim)
            state[0] = x if state[0] is None else state[0] + (x - state[0]) * (1 - math.exp(-dt / tau))
            self.values[(p.id, "out")] = state[0]

        return f

    def run_generator(self, p, read):
        shape, curve = p["shape"], Curve(p["curve"]) if p["curve"] else None

        def f(sim, dt):
            t = self.t
            if shape == "table":
                v = 0.0
                if curve:
                    end = curve.x[-1]
                    v = curve(t % end if p["repeat"] and end > 0 else t)
            else:
                u = t * p["frequency"]
                w = math.sin(2 * math.pi * u) if shape == "sine" else (1.0 if u % 1 < 0.5 else -1.0) if shape == "square" else 2 * (u % 1 if p["repeat"] else min(u, 1.0)) - 1
                v = p["offset"] + p["amplitude"] * w
            self.values[(p.id, "out")] = v

        return f

    def run_delay(self, p, read):
        state = [None]

        def f(sim, dt):
            x = self.value((p.id, "in"))
            state[0] = x if state[0] is None else state[0] + (x - state[0]) * (1 - math.exp(-dt / max(p["time"], 1e-6)))
            self.values[(p.id, "out")] = state[0]

        return f

    def run_relay(self, p, read):
        on = [False]

        def f(sim, dt):
            x = self.value((p.id, "in"))
            on[0] = x > p["on_at"] or (on[0] and x > p["off_at"])
            self.values[(p.id, "out")] = p["on"] if on[0] else p["off"]

        return f

    def run_math(self, p, read):
        g = compile_expression(p["formula"])

        def f(sim, dt):
            env = {k: self.value((p.id, k)) for k in "abcd"}
            try:
                self.values[(p.id, "out")] = g({**env, "t": self.t})
            except ValueError:
                pass  # for example a division by zero in the first moments: keep the last value

        return f

    def run_lookup(self, p, read):
        surface = Surface(p["map"]) if p["map"] and (p.id, "y") in self.source else None
        curve = Curve(p["curve"])

        def f(sim, dt):
            x = self.value((p.id, "x"))
            self.values[(p.id, "out")] = surface(x, self.value((p.id, "y"))) if surface else curve(x)

        return f

    def run_pid(self, p, read):
        s = {"i": p["start"], "last": None}

        def f(sim, dt):
            want = self.value((p.id, "target"), p["target"]) if (p.id, "target") in self.source else p["target"]
            x = self.value((p.id, "measured"))
            e = want - x
            d = 0.0 if s["last"] is None else -(x - s["last"]) / dt  # on the measured value: no kick when the target jumps
            s["last"] = x
            u = p["kp"] * e + s["i"] + p["kd"] * d
            lo, hi = min(p["lo"], p["hi"]), max(p["lo"], p["hi"])
            if lo < u < hi or (u - s["i"]) * e < 0 or (u >= hi and e * p["ki"] < 0) or (u <= lo and e * p["ki"] > 0):
                s["i"] += p["ki"] * e * dt  # stop collecting while the output is at its limit
            self.values[(p.id, "out")] = min(max(u, lo), hi)

        return f

    def run_ecu(self, p, read):
        maps = {k: Surface(p[k]) if p[k] else None for k in ("ignition_map", "lambda_map", "boost_map", "cam_map")}
        s = {"i": 0.0, "air": None}
        boost_nodes = []  # where charge pressure is measured: behind the last compressor or blower
        for mach in self.net.machines:
            if mach["kind"] in ("compressor", "blower"):
                boost_nodes.append(self.net.necks[mach["neck"]]["b"])

        def f(sim, dt):
            m = sim.model
            c = m.ctrl
            rpm = sim.rpm
            if (p.id, "pedal") in self.source:
                c[L.U_THROTTLE] = min(max(self.value((p.id, "pedal")), 0.0), 1.0)
            pedal = float(c[L.U_THROTTLE])
            load = float(m.cyl_f[:, L.CF_VE].mean()) if len(m.cyl_f) else 0.0
            retard = float(m.cyl_f[:, L.CF_RETARD].mean()) if len(m.cyl_f) else 0.0
            overrun = pedal < 0.02 and rpm > 1.6 * max(c[L.U_IDLE], 500.0) and m.crank[0, L.X_MODE] == L.MODE_FREE
            shift, fuel = 0.0, 1.0
            if maps["ignition_map"]:
                m.cyl_f[:, L.CF_CA50SET] = -1e3
                m.cyl_f[:, L.CF_SPARK] = maps["ignition_map"](rpm, load) - (retard if p["knock_control"] else 0.0)
            if maps["lambda_map"]:
                c[L.U_LAMBDA] = maps["lambda_map"](rpm, load)
            if overrun and p["overrun_cut"] and p["overrun_fuel"] <= 0:
                fuel = 0.0
            elif overrun and p["overrun_fuel"] > 0:  # late sparks light the mixture in the exhaust
                shift = -45.0 * p["overrun_fuel"]
            if p["anti_lag"] and pedal < 0.1 and rpm > 2000:
                shift, fuel = -35.0, 1.0
                if s["air"] is None:
                    s["air"] = c[L.U_SPARE]
                c[L.U_SPARE] = 0.25
            elif s["air"] is not None:  # back to what idling needs
                c[L.U_SPARE], s["air"] = s["air"], None
            c[L.U_SPARK], c[L.U_FUEL] = shift, fuel
            top = p["limiter"] or 1.03 * self.net.meta.get("redline", 7000.0)
            if p["launch"] > 0 and self.values.get(("car", "standing"), 0.0) > 0.5:
                top = min(top, p["launch"])
            c[L.U_LIMIT] = top
            duty = 0.0
            if maps["boost_map"] and boost_nodes:
                names = sim.node_names
                have = max(m.nodes_f[names.index(n), L.NF_P] for n in boost_nodes) - m.amb[0]
                e = (maps["boost_map"](rpm, pedal) - have) / 1e5
                s["i"] = min(max(s["i"] + p["boost_i"] * e * dt, 0.0), 0.95)
                duty = min(max(p["boost_p"] * e + s["i"], 0.0), 0.95)
            self.values[(p.id, "boost")] = duty
            self.values[(p.id, "cam")] = maps["cam_map"](rpm, load) if maps["cam_map"] else 0.0
            self.values[(p.id, "flap")] = 1.0 if pedal > 0.3 or rpm > 3500 else 0.0

        return f

    def run_vehicle(self, p, read):
        """Clutch and gearbox with a driver who shifts like a person would."""
        net = self.net
        if f"{p.id}.clutch" not in net.controls:
            return lambda sim, dt: None
        engage, ratio = net.controls[f"{p.id}.clutch"]["slot"], net.controls[f"{p.id}.ratio"]["slot"]
        gears = [float(g) for g in str(p["gears"]).replace(";", ",").split(",") if g.strip()]
        red, idle = net.meta.get("redline", 7000.0), net.meta.get("idle", 900.0)
        wheel, row, x = p.wheel, p.row, abs(p.ratio) or 1.0
        engine = net.meta.get("kind") == "engine" and row == 0
        s = {"gear": 1, "wait": 0.0, "slip": True, "since": 0.0, "air": None}
        up = p["shift_up"] or 0.985 * red
        chosen = net.controls.get(f"{p.id}.gear")

        def f(sim, dt):
            m = sim.model
            rpm, w = float(m.crank[row, L.X_OMEGA]) * 30 / math.pi, float(m.crank[wheel, L.X_OMEGA])
            pedal = float(m.ctrl[L.U_THROTTLE])
            s["since"] += dt
            want = s["gear"]
            if chosen is not None and p["shifting"] == "manual":
                want = int(round(m.ctrl[chosen["slot"]]))
            elif s["wait"] <= 0 and s["since"] > 0.35 and not s["slip"]:
                if rpm > up and s["gear"] < len(gears):
                    want = s["gear"] + 1
                elif s["gear"] > 1 and rpm * gears[s["gear"] - 2] / gears[s["gear"] - 1] < min(1.5 * idle + pedal * 0.62 * red, 0.8 * red):
                    want = s["gear"] - 1
            want = min(max(want, 0), len(gears))
            if want != s["gear"]:
                s["up"], s["gear"], s["wait"], s["since"], s["slip"] = want > s["gear"], want, p["shift_time"], 0.0, True
            if s["wait"] > 0:  # clutch open: cut the spark going up, blip the throttle going down
                s["wait"] -= dt
                m.ctrl[engage] = 0.0
                m.ctrl[L.U_IGN] = 0.0 if s.get("up") else 1.0
                if not s.get("up"):
                    if s["air"] is None:
                        s["air"] = m.ctrl[L.U_SPARE]
                    m.ctrl[L.U_SPARE] = 0.3
                return
            if s["air"] is not None:  # the blip is over: back to what idling needs
                m.ctrl[L.U_SPARE], s["air"] = s["air"], None
            m.ctrl[L.U_IGN] = 1.0
            if s["gear"] == 0:
                m.ctrl[engage] = 0.0
                s["slip"] = True
            else:
                r = gears[s["gear"] - 1] * p["final_drive"] / x
                m.ctrl[ratio] = r
                target = w * r * 30 / math.pi
                bite = 1.25 * idle + pedal * 0.35 * red  # speed at which the clutch is let in when pulling away
                if abs(rpm - target) < 60 and rpm > 1.05 * idle:
                    s["slip"] = False
                if rpm < 0.8 * idle:
                    s["slip"] = True
                if not engine:  # an electric motor needs no slipping clutch
                    m.ctrl[engage] = 1.0
                    s["slip"] = False
                elif s["slip"]:
                    e = 1.0 if target > bite else min(max((rpm - 1.05 * idle) / max(bite - 1.05 * idle, 50.0), 0.0), 1.0) ** 1.5
                    m.ctrl[engage] = e * (0.35 + 0.65 * min(s["since"] / 0.25, 1.0)) if pedal > 0.02 or target > bite else (0.0 if target < 1.05 * idle else e)
                else:
                    m.ctrl[engage] = 1.0
            self.values[("car", "standing")] = 1.0 if abs(w) * p["wheel_radius"] < 1.0 else 0.0
            self.values[(p.id, "gear")] = s["gear"]

        return f
