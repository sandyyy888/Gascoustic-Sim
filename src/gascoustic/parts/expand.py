"""Unfold the short `engine:` description into parts, pipes and links, with a tidy drawing.

The result is an ordinary model: everything in it can be moved, changed, removed or added to.
Cylinders stand in a column, the intake comes from the left, the exhaust leaves to the right.
"""
from __future__ import annotations

import math

from ..units import ConfigError, Spec, parse
from .library import TYPES
from .model import read_value

STANDARD_ORDERS = {
    ("inline", 1): [1], ("inline", 2): [1, 2], ("inline", 3): [1, 3, 2], ("inline", 4): [1, 3, 4, 2],
    ("inline", 5): [1, 2, 4, 5, 3], ("inline", 6): [1, 5, 3, 6, 2, 4], ("inline", 8): [1, 6, 2, 5, 8, 3, 7, 4],
    ("flat", 2): [1, 2], ("flat", 4): [1, 3, 2, 4], ("flat", 6): [1, 6, 2, 4, 3, 5],
    ("v", 2): [1, 2], ("v", 4): [1, 3, 2, 4], ("v", 6): [1, 2, 3, 4, 5, 6], ("v", 8): [1, 8, 4, 3, 6, 5, 7, 2],
    ("v", 10): [1, 6, 5, 10, 2, 7, 3, 8, 4, 9], ("v", 12): [1, 7, 5, 11, 3, 9, 6, 12, 2, 8, 4, 10],
    ("w", 16): [1, 14, 9, 4, 7, 12, 15, 6, 13, 8, 3, 16, 11, 2, 5, 10],
    ("radial", 5): [1, 3, 5, 2, 4], ("radial", 7): [1, 3, 5, 7, 2, 4, 6], ("radial", 9): [1, 3, 5, 7, 9, 2, 4, 6, 8],
}
X0, ROW = 700, 250  # column of the cylinders, distance between them


def default_banks(layout, n):
    if layout in ("v", "flat", "w", "vr") and n > 1:
        if (layout, n) in (("v", 10), ("v", 12), ("w", 16)):  # numbered bank by bank
            return [list(range(1, n // 2 + 1)), list(range(n // 2 + 1, n + 1))]
        return [list(range(1, n + 1, 2)), list(range(2, n + 1, 2))]
    return [list(range(1, n + 1))]


def firing_phases(order, intervals, period):
    phases, a = {}, 0.0
    for c, step in zip(order, intervals):
        phases[c] = a
        a += step
    if abs(a - period) > 0.5:
        raise ConfigError(f"engine.firing_intervals add up to {a:g} deg; one cycle is {period:g} deg")
    return phases


def mm(x):
    return f"{x * 1e3:.4g} mm" if abs(x) < 100 else f"{x:g} m"


def deg(x):
    return f"{x:g} deg"


def snap(x):
    return int(round(x / 10.0)) * 10


class Expander:
    def __init__(self, raw):
        self.raw = raw
        self.parts, self.pipes, self.links = {}, {}, []
        self.second, self.vee = set(), []
        cfg = self.cfg = Spec(raw)
        e = self.e = cfg.sub("engine")
        self.kind = e.choice("type", ("four-stroke", "two-stroke", "rotary"), "four-stroke")
        self.fuel, self.octane = e.raw("fuel", "gasoline"), e.get("octane", "number", 95.0)
        self.tol, self.seed = e.get("tolerance", "number", 0.015, 0, 0.2), int(e.get("seed", "number", 1))
        {"four-stroke": self.four_stroke, "two-stroke": self.two_stroke, "rotary": self.rotary}[self.kind]()
        e.done()

    # --- building blocks ---------------------------------------------------------------------------------
    def part(self, id, type, x, y, **settings):
        self.parts[id] = {"type": type, "at": [snap(x), snap(y)], **{k: v for k, v in settings.items() if v is not None}}
        return id

    def pipe(self, id, a, b, length=None, d=None, prof=None, **kw):
        body = {"from": a, "to": b}
        if prof and len(prof) == 2 and prof[0][0] == 0:
            body.update(length=mm(prof[1][0]), diameter=mm(prof[0][1]))
            if abs(prof[1][1] - prof[0][1]) > 1e-9:
                body["diameter_end"] = mm(prof[1][1])
        elif prof:
            body["profile"] = [[round(x * 1e3, 3), round(v * 1e3, 3)] for x, v in prof]
        else:
            body.update(length=mm(length), diameter=mm(d))
        self.pipes[id] = {**body, **{k: v for k, v in kw.items() if v is not None}}
        return id

    def link(self, a, b):
        self.links.append([a, b])

    @staticmethod
    def geometry(s: Spec, L=None, D=None):
        """Profile [(x, d), ...] from {length, diameter(s)} or {profile: [[x, d], ...]}."""
        if s.has("profile"):
            return [(parse(x, "length", s._at("profile")), parse(d, "length", s._at("profile"))) for x, d in s.raw("profile")]
        length = s.length("length", L)
        d = s.list("diameter", "length", None, None if D is None else [D])
        d = d if len(d) > 1 else d * 2
        prof = [(length * i / (len(d) - 1), v) for i, v in enumerate(d)]
        return [prof[0], prof[-1]] if len({round(v, 9) for v in d}) == 1 else prof

    # --- shared by all kinds ---------------------------------------------------------------------------------
    def combustion(self, default="flame", **over):
        c = self.e.sub("combustion")
        model = c.choice("model", ("flame", "wiebe", "diesel", "none"), default)
        spark = c.raw("spark", "auto")
        self.model, self.auto = model, spark == "auto"
        self.lam = c.positive("lambda", "number", 1.35 if model == "diesel" else 0.9)
        self.fueling = c.choice("fueling", ("port", "direct", "premixed"), over.get("fueling", "port"))
        self.advance = None if self.auto else c.get("spark", "angle")
        self.start = c.get("injection", "angle", 8.0) if model == "diesel" else None
        travel = c.positive("flame_travel", "number", 1.0)
        self.position = min(max(travel - 1.0, 0.0), 1.0)
        if not c.flag("knock_control", True):
            self.part("ecu", "ecu", X0 - 260, -240, knock_control=False)
        out = dict(ca50=deg(c.get("ca50", "angle", 8.0)), efficiency=c.get("efficiency", "number", 0.97, 0, 1), variation=c.get("variation", "number", 0.03, 0, 0.5),
                   burn_delay=deg(c.get("delay", "angle", over.get("delay", 12.0))), burn_duration=deg(c.positive("duration", "angle", over.get("duration", 60.0 if model == "diesel" else 50.0))))
        shape, turb, tumble = c.get("shape", "number", 2.0), c.positive("turbulence", "number", 1.0), c.get("tumble", "number", 0.35, 0, 1)
        if self.kind != "rotary":
            out.update(combustion=model, burn_shape=shape, turbulence=turb, tumble=tumble)
        c.done()
        w = self.e.sub("walls")
        for key, id in (("head", "head_temperature"), ("piston", "piston_temperature"), ("liner", "liner_temperature")):
            if w.has(key):
                out.update({id: f"{w.positive(key, 'temperature'):g} K", "wall_model": "fixed"})
        if w.has("heat_factor"):
            out["heat_factor"] = w.get("heat_factor", "number", 1.0, 0)
        w.done()
        return out

    def crank(self, x, y):
        e = self.e
        fr = e.sub("friction")
        f = {k: fr.get(n, dim) if fr.has(n) else None for k, n, dim in (("friction_constant", "constant", "pressure"), ("friction_pressure", "pressure_factor", "number"),
                                                                       ("friction_speed", "speed", "number"), ("friction_speed2", "speed_squared", "number"))}
        fr.done()
        self.part("crank", "crankshaft", x, y, redline=f"{e.positive('redline', 'rpm', 7000.0):g} rpm", idle=f"{e.get('idle', 'rpm', 900.0):g} rpm",
                  inertia=e.positive("inertia", "inertia") if e.has("inertia") else None, friction_constant=f["friction_constant"], friction_pressure=f["friction_pressure"], friction_speed=f["friction_speed"], friction_speed2=f["friction_speed2"])
        self.part("dyno", "dyno", x + 160, y)
        self.link("crank.out", "dyno.shaft")

    def ignition(self, c, x, y):
        """Plug and injector of one cylinder; its fuel comes from the last tenth of the intake pipe."""
        if self.model in ("flame", "wiebe"):
            self.part(f"plug{c}", "spark_plug", x, y - 80, position=self.position or None, timing=None if self.auto else "fixed", advance=None if self.auto else deg(self.advance))
            self.link(f"plug{c}.tip", f"cyl{c}.head:0.5")
        if self.model == "none":
            return
        lam = round(self.lam, 4)
        if self.model == "diesel" or self.fueling == "direct":
            self.part(f"inj{c}", "injector", x + (0 if self.model == "diesel" else 10), y - 82, **{"lambda": lam}, start=deg(self.start) if self.start is not None else None)
            self.link(f"inj{c}.tip", f"cyl{c}.head:{0.5 if self.model == 'diesel' else 0.62}")
        elif self.fueling == "port":
            self.part(f"inj{c}", "injector", x - 160, y - 122, **{"lambda": lam})
            self.link(f"inj{c}.tip", f"intake{c}@90%")

    # V engines are first laid out like an inline engine; then the second bank is mirrored to the other side.
    def mark(self, before):
        """Everything added since `before` belongs to the second bank."""
        self.second |= ({*self.parts, *self.pipes} - before)

    def names(self):
        return {*self.parts, *self.pipes}

    def mirror(self, axis, shift):
        for id in self.second:
            if id in self.parts:
                p = self.parts[id]
                p["at"] = [2 * axis - p["at"][0], p["at"][1] - shift]
                if p["type"] != "volume":
                    p["flip"] = not p.get("flip", False)
                    if not p["flip"]:
                        del p["flip"]
            else:
                p = self.pipes[id]
                for e in ("from", "to"):
                    if isinstance(p[e], list):
                        p[e] = [2 * axis - p[e][0], p[e][1] - shift]

    def column(self, banks):
        y, now = {}, 0
        for b in banks:
            for c in b:
                y[c] = now
                now += ROW
            now += 60
        return y

    # --- four-stroke ------------------------------------------------------------------------------------------------
    def four_stroke(self):
        e = self.e
        layout = e.choice("layout", ("inline", "v", "vr", "w", "flat", "radial"), "inline")
        n = int(e.positive("cylinders", "number", 4))
        bore, stroke = e.length("bore"), e.length("stroke")
        rod, cr = e.length("rod", 1.65 * stroke), e.positive("compression_ratio", "number", 10.5)
        if cr <= 1.5:
            raise ConfigError("engine.compression_ratio must be above 1.5")
        if rod <= stroke / 2:
            raise ConfigError("engine.rod must be longer than half the stroke")
        order = [int(x) for x in e.list("firing_order", default=STANDARD_ORDERS.get((layout, n), list(range(1, n + 1))))]
        if sorted(order) != list(range(1, n + 1)):
            raise ConfigError(f"engine.firing_order must list each of the {n} cylinders once, got {order}")
        phases = firing_phases(order, e.list("firing_intervals", "angle", n, [720.0 / n]), 720.0)
        banks = e.raw("banks", default_banks(layout, n))
        if sorted(c for b in banks for c in b) != list(range(1, n + 1)):
            raise ConfigError("engine.banks must contain every cylinder exactly once")
        offset = e.get("pin_offset", "length", 0.0)
        valves = {}
        for side, spec, dd, ll, oo, cc, cd in (("intake", e.sub("intake_valves"), 0.385 * bore, 0.0105, 12.0, 48.0, 0.75), ("exhaust", e.sub("exhaust_valves"), 0.33 * bore, 0.0100, 50.0, 12.0, 0.72)):
            valves[side] = dict(count=int(spec.positive("count", "number", 2)), d=spec.length("diameter", dd), lift=spec.length("lift", ll), opens=spec.get("opens", "angle", oo),
                                closes=spec.get("closes", "angle", cc), cd=spec.positive("cd", "number", cd), profile=spec.positive("profile", "number", 1.6))
            spec.done()
            if 180 + valves[side]["opens"] + valves[side]["closes"] <= 0:
                raise ConfigError("a valve closes before it opens; check the opens/closes angles")
        burn = self.combustion()
        self.vd, self.n = math.pi / 4 * bore**2 * stroke * n, n
        y = self.y = self.column(banks)
        self.vee = banks[1] if layout in ("v", "vr", "flat") and len(banks) == 2 else []
        self.shift = y[banks[1][0]] - y[banks[0][0]] if self.vee else 0
        bottom = max(v - (self.shift if c in self.vee else 0) for c, v in y.items()) + 190
        port = self.raw.get("exhaust") or {}
        port = Spec(port.get("port") if isinstance(port, dict) else None, "exhaust.port")
        Lp, Dp = port.length("length", 0.07), port.length("diameter", valves["exhaust"]["d"] * math.sqrt(valves["exhaust"]["count"]) * 0.92)
        Tp = port.positive("wall_temperature", "temperature", 480.0)
        port.done()
        for side, x in (("intake", X0 - 200), ("exhaust", X0 + 220)):
            self.part(f"{side}_cam", "camshaft", x, -180, label=f"{side.capitalize()} cam")
        for c in range(1, n + 1):
            yy, before = y[c], self.names()
            self.part(f"cyl{c}", "cylinder", X0, yy, bore=mm(bore), stroke=mm(stroke), rod=mm(rod), compression_ratio=cr, fires_at=deg(phases[c]), pin_offset=mm(offset) if offset else None, **burn)
            for side, tag, dx, s in (("intake", "iv", -24, 0.2), ("exhaust", "ev", 24, 0.8)):
                v = valves[side]
                self.part(f"{tag}{c}", "valve", X0 + dx, yy - 82, role=side, count=v["count"], diameter=mm(v["d"]), lift=mm(v["lift"]), opens=deg(v["opens"]), closes=deg(v["closes"]), cd=v["cd"],
                          profile=v["profile"] if v["profile"] != 1.6 else None, port_length="0 mm" if side == "intake" else mm(Lp), port_diameter=None if side == "intake" else mm(Dp),
                          port_wall=f"{Tp:g} K" if side == "exhaust" and Tp != 480 else None)
                self.parts[f"{tag}{c}"]["at"] = [X0 + dx, yy - 82]
                if side == "exhaust":
                    self.parts[f"ev{c}"]["flip"] = True
                self.link(f"{tag}{c}.seat", f"cyl{c}.head:{s}")
                self.link(f"{side}_cam.valves", f"{tag}{c}.cam")
            self.ignition(c, X0, yy)
            self.link(f"cyl{c}.crank", "crank.pins")
            if c in self.vee:
                self.mark(before)
        self.di, self.de = (valves[s]["d"] * math.sqrt(valves[s]["count"]) * 0.92 for s in ("intake", "exhaust"))
        self.phases = phases
        self.into = {c: f"iv{c}.port" for c in y}
        self.out = {c: f"ev{c}.port" for c in y}
        self.port_y = -90
        self.axis = X0
        self.intake(banks)
        self.crank(self.axis if self.vee else X0, bottom)
        self.exhaust(banks)
        if self.vee:
            self.mirror(self.axis, self.shift)
            for side, x in (("intake", self.axis - 100), ("exhaust", self.axis + 100)):
                self.parts[f"{side}_cam"]["at"] = [x, bottom + 110]

    # --- intake ---------------------------------------------------------------------------------------------------------------
    def intake(self, banks):
        s = self.cfg.sub("intake")
        kind = s.choice("type", ("plenum", "individual"), "plenum")
        r = s.sub("runner")
        prof = self.geometry(r, 0.35, self.di)
        bell = r.get("entry_loss", "number", 0.1, 0)
        if r.has("wall_temperature"):
            wall = dict(wall="fixed", wall_temperature=f"{r.positive('wall_temperature', 'temperature'):g} K")
        else:
            wall = {}
        r.done()
        edges = "bell" if bell < 0.05 else "sharp" if bell > 0.3 else None
        throttled = self.model != "diesel"
        dth = s.length("throttle", 0.75 * self.di * math.sqrt(max(self.n, 1)) if kind == "plenum" else self.di)
        boost, Tc = s.get("boost", "pressure", 0.0, 0), s.positive("charge_temperature", "temperature", 318.15)
        y, ys = self.y, [v + self.port_y for v in self.y.values()]
        source = None
        if boost > 0:
            self.part("charger", "supply", -420 if kind == "plenum" else 260, sum(ys) / len(ys), pressure=f"{boost / 1e5:g} bar", temperature=f"{Tc:g} K", label="Boost pressure")
            source = "charger.port"
        if kind == "individual":
            self.axis = X0 - 450
            for c in y:
                yy, before = y[c] + self.port_y, self.names()
                if throttled:
                    self.part(f"throttle{c}", "throttle", X0 - 290, yy, diameter=mm(dth))
                    self.pipe(f"trumpet{c}", source or [X0 - 400, yy], f"throttle{c}.in", prof=[(0.0, dth * 1.15), (0.06, dth)], edges="bell")
                    self.pipe(f"intake{c}", f"throttle{c}.out", self.into[c], prof=prof, **wall)
                else:
                    self.pipe(f"intake{c}", source or [X0 - 300, yy], self.into[c], prof=prof, edges="bell", **wall)
                if c in self.vee:
                    self.mark(before)
            s.done()
            return
        V, shared = s.positive("plenum", "volume", 0.8 * self.vd), s.flag("shared_plenum", True)
        groups = [sum(banks, [])] if shared else banks
        duct, box = s.sub("duct"), s.get("airbox", "volume", 6e-3)
        Ld, Dd = duct.length("length", 0.45), duct.length("diameter", 1.12 * dth)
        duct.done()
        sn = s.sub("snorkel")
        Ls, Ds = sn.length("length", 0.25), sn.length("diameter", 1.12 * dth)
        sn.done()
        s.done()
        self.axis = X0 - (340 if len(groups) == 1 else 900)
        over = bool(self.vee) and len(groups) == 1  # one plenum between the banks, fed from above
        for g, cyls in enumerate(groups):
            before = self.names()
            tag = "" if len(groups) == 1 else str(g + 1)
            if over:
                cyls = [c for c in cyls if c not in self.vee]
            y0, y1 = min(y[c] for c in cyls) + self.port_y, max(y[c] for c in cyls) + self.port_y
            yc, h = snap((y0 + y1) / 2), snap(y1 - y0) + 100
            w, px = 80, X0 - 340
            self.part(f"plenum{tag}", "volume", px, yc, size=[w, h], volume=f"{V / len(groups) * 1e3:.4g} L", wall_temperature=None)
            at = lambda side, yy: (w + (yy - (yc - h / 2)) if side == "r" else 2 * w + h + ((yc + h / 2) - yy)) / (2 * (w + h))  # noqa: E731  position along the edge
            for c in [*cyls, *(self.vee if over else [])]:
                place = at("l", y[c] - self.shift + self.port_y) if over and c in self.vee else at("r", y[c] + self.port_y)
                self.pipe(f"intake{c}", f"plenum{tag}.port:{place:.4f}", self.into[c], prof=prof, edges=edges, **wall)
            if over:
                top, inlet = yc - h / 2, f"plenum.port:{w / 2 / (2 * (w + h)):.4f}"
                if throttled:
                    self.part("throttle", "throttle", px, top - 25, diameter=mm(dth), turn=90)
                    self.parts["throttle"]["at"] = [px, int(top - 25)]
                    self.link("throttle.out", inlet)
                    top, inlet = top - 50, "throttle.in"
                if box > 0:
                    self.part("airbox", "volume", px, snap(top - 170), size=[120, 100], volume=f"{box * 1e3:.4g} L")
                    self.pipe("duct", f"airbox.port:{(120 + 100 + 60) / 440:.4f}", inlet, Ld, Dd)
                    self.pipe("snorkel", source or [px, snap(top - 380)], f"airbox.port:{60 / 440:.4f}", Ls, Ds)
                else:
                    self.pipe("duct", source or [px, snap(top - 160)], inlet, Ld, Dd)
                continue
            left = f"plenum{tag}.port:{at('l', yc):.4f}"
            x = px - w / 2
            if throttled:
                self.part(f"throttle{tag}", "throttle", x - 25, yc, diameter=mm(dth))
                self.parts[f"throttle{tag}"]["at"] = [int(x - 25), yc]
                self.link(f"throttle{tag}.out", left)
                x, left = x - 50, f"throttle{tag}.in"
            if box > 0:
                self.part(f"airbox{tag}", "volume", x - 220, yc, size=[100, 120], volume=f"{box * 1e3:.4g} L")
                self.pipe(f"duct{tag}", f"airbox{tag}.port:{(100 + 60) / 440:.4f}", left, Ld, Dd)
                self.pipe(f"snorkel{tag}", source or [snap(x - 420), yc], f"airbox{tag}.port:{(100 + 120 + 100 + 60) / 440:.4f}", Ls, Ds)
            else:
                self.pipe(f"duct{tag}", source or [snap(x - 200), yc], left, Ld, Dd)
            if self.vee and g == 1:
                self.mark(before)

    # --- exhaust ----------------------------------------------------------------------------------------------------------------------
    def exhaust(self, banks):
        s = self.cfg.sub("exhaust")
        s.raw("port")
        h = s.sub("headers")
        style = h.choice("style", ("4-1", "4-2-1", "log", "individual", "custom"), "4-1")
        pr = h.sub("primary")
        lens = pr.raw("lengths")
        if lens is not None:
            lens = {c: parse(v, "length", "exhaust.headers.primary.lengths") for c, v in zip(self.y, lens)}
        prof = self.geometry(pr, 0.45, self.de * 1.12)
        pr.done()
        se = h.sub("secondary")
        prof2 = self.geometry(se, 0.40, prof[-1][1] * 1.18)
        se.done()
        merge = deg(h.get("merge_angle", "angle", 15.0))
        chosen = h.raw("groups")
        logd, logs = h.length("log_diameter", prof[-1][1] * 1.25), h.length("log_spacing", 0.095)
        h.done()
        y, x1 = self.y, X0 + 420

        def primary(c, target):
            k = (lens[c] / prof[-1][0]) if lens else 1.0
            self.pipe(f"exhaust{c}", self.out[c], target, prof=[(x * k, d) for x, d in prof], bends="90 deg")

        lines, self.sides = [], []  # [port, x, y, diameter]
        before = self.names()
        for b, bank in enumerate(banks):
            if b == 1 and self.vee:
                before = self.names()
            self.sides += [b - 1] * (len(lines) - len(self.sides))  # the lines so far belong to the bank before
            tag = "" if len(banks) == 1 else "LR"[b] if len(banks) == 2 else str(b + 1)
            ys = [y[c] + self.port_y for c in bank]
            yc = snap(sum(ys) / len(ys))
            if style == "individual" or len(bank) == 1 and style != "log":
                for c in bank:
                    lines.append([self.out[c], X0 + 60, y[c] + self.port_y, prof[-1][1], (c, prof if not lens else [(x * lens[c] / prof[-1][0], d) for x, d in prof])])
                continue
            if style == "log":
                prev = None
                for c in bank:
                    self.part(f"log{c}", "junction", x1, y[c] + self.port_y)
                    primary(c, f"log{c}.port")
                    if prev:
                        self.pipe(f"log{c}_pipe", f"{prev}.port", f"log{c}.port", logs, logd)
                    prev = f"log{c}"
                lines.append([f"{prev}.port", x1, y[bank[-1]] + self.port_y, logd * 1.1, None])
                continue
            groups = chosen if (chosen and len(banks) == 1) else None
            if style == "4-2-1" and not groups and len(bank) >= 4:  # pair cylinders that fire as far apart as possible
                rest, groups = sorted(bank, key=lambda c: self.phases[c]), []
                while rest:
                    a = rest.pop(0)
                    if rest:
                        q = min(rest, key=lambda c: abs(((self.phases[c] - self.phases[a]) % 720) - 360))
                        rest.remove(q)
                        groups.append([a, q])
                    else:
                        groups.append([a])
            if groups:
                x2 = x1 + 260
                self.part(f"collector{tag}", "collector", x2, yc, merge_angle=merge)
                for k, g in enumerate(groups):
                    yg = snap(yc + (k - (len(groups) - 1) / 2) * 160)
                    self.part(f"merge{tag}{k + 1}", "collector", x1, yg, merge_angle=merge)
                    for j, c in enumerate(sorted(g, key=lambda c: y[c])):
                        primary(c, f"merge{tag}{k + 1}.in:{(j + 1) / (len(g) + 1):.2f}")
                    self.pipe(f"secondary{tag}{k + 1}", f"merge{tag}{k + 1}.out", f"collector{tag}.in:{(k + 1) / (len(groups) + 1):.2f}", prof=prof2)
                lines.append([f"collector{tag}.out", x2 + 25, yc, math.sqrt(2.2) * prof[-1][1], None])
            else:
                self.part(f"collector{tag}", "collector", x1, yc, merge_angle=merge)
                for j, c in enumerate(bank):
                    primary(c, f"collector{tag}.in:{(j + 1) / (len(bank) + 1):.2f}")
                lines.append([f"collector{tag}.out", x1 + 25, yc, math.sqrt(2.2) * prof[-1][1], None])
        self.sides += [len(banks) - 1] * (len(lines) - len(self.sides))
        if self.vee:
            self.mark(before)
        else:
            self.sides = [0] * len(lines)
        system = s.raw("system", [{"pipe": {"length": 1.2}}])
        flanged = s.flag("flanged_exit", False)
        s.done()
        self.system(lines, system, "exhaust.system", flanged)

    # A line is [port, x, y, diameter, waiting]: `waiting` is a pipe whose far end is not decided yet.
    def attach(self, line, port, x, y):
        """Connect the end of a line to a port of the next element."""
        start, _, _, _, wait = line
        if wait is None:
            self.link(start, port)
        else:
            name, prof, kw = (f"exhaust{wait[0]}", wait[1], {"bends": "90 deg"}) if len(wait) == 2 else wait
            self.pipe(name, start, port, prof=prof, **kw)

    def system(self, lines, elements, where, flanged):
        if not isinstance(elements, list) or not elements:
            raise ConfigError(f"{where} must be a list of elements such as '- pipe: {{length: 1 m, diameter: 55 mm}}'")
        count = 0
        for i, item in enumerate(elements):
            at = f"{where}[{i}]"
            if not isinstance(item, dict) or len(item) != 1:
                raise ConfigError(f"{at}: write one element per entry, for example '- pipe: {{length: 1 m}}'")
            (kind, body), = item.items()
            last = i == len(elements) - 1
            if last and kind != "pipe":
                raise ConfigError(f"{where}: the last element must be a pipe (the tailpipe)")
            s = Spec(body, f"{at}.{kind}")
            if kind in ("x_pipe", "y_pipe", "h_pipe"):
                if len(lines) != 2:
                    raise ConfigError(f"{at}: {kind} needs exactly two parallel exhaust lines, there are {len(lines)}")
                if self.vee and kind != "h_pipe":  # both sides meet below the engine and go on together
                    y = max(p["at"][1] for p in self.parts.values() if p["at"][1] < 1e6 and p["type"] == "crankshaft") + 260
                    for l in lines:
                        l[1], l[2] = self.axis - 220, y
                if kind != "h_pipe":
                    self.sides = [0, 0]
                elif self.vee:
                    self.second.add(f"h{i}_2")
                lines = self.cross(kind, s, i, lines)
                s.done()
                continue
            if kind == "split":
                k = int(s.positive("count", "number", 2))
                s.done()
                new = []
                for q, l in enumerate(lines):
                    name = f"split{i}_{q + 1}"
                    x = l[1] + 160
                    self.part(name, "junction", x, l[2])
                    self.attach(l, f"{name}.port", x, l[2])
                    new += [[f"{name}.port", x, l[2] + (j - (k - 1) / 2) * 140, l[3] * 0.8, None] for j in range(k)]
                self.sides = [q for q in self.sides for _ in range(k)]
                lines = new
                continue
            make = getattr(self, "el_" + kind, None)
            if make is None:
                raise ConfigError(f"{at}: unknown element '{kind}' (use pipe, catalyst, muffler, resonator, quarter_wave, x_pipe, y_pipe, h_pipe or split)")
            new = []
            for l, side in zip(lines, self.sides):
                count += 1
                sub, before = Spec(body, f"{at}.{kind}"), self.names()
                new.append(make(sub, l, count, last, flanged))
                sub.done()
                if side and self.vee:
                    self.mark(before)
            lines = new

    def el_pipe(self, s, l, k, last, flanged):
        prof = self.geometry(s, None, l[3])
        bends = s.get("bends", "angle", 0.0)
        name = str(s.raw("name", "") or "") or ("tailpipe" if last and "tailpipe" not in self.pipes else f"tailpipe{k}" if last else f"pipe{k}")
        while name in self.pipes or name in self.parts:
            name += "_"
        if l[4] is not None:  # two pipes in a row meet at a joint
            x = l[1] + 160
            self.part(f"joint{k}", "junction", x, l[2])
            self.attach(l, f"joint{k}.port", x, l[2])
            l = [f"joint{k}.port", x, l[2], l[3], None]
        kw = {"bends": deg(bends)} if bends else {}
        if last:
            x, y = snap(l[1] + 220), snap(l[2])
            if flanged:
                self.part(f"exit{k}", "open_air", x + 30, y, opening="flanged")
            self.pipe(name, l[0], f"exit{k}.port" if flanged else [x, y], prof=prof, **kw)
            return l
        return [l[0], l[1], l[2], prof[-1][1], (name, prof, kw)]

    def inline(self, l, id, type, half, k, **settings):
        """A part with inlet and outlet put into the line."""
        x = snap(l[1] + (180 if l[4] else 0) + half)
        self.part(id, type, x, l[2], **settings)
        self.parts[id]["at"][1] = snap(l[2])
        self.attach(l, f"{id}.in", x, l[2])
        return [f"{id}.out", x + half, l[2], l[3], None]

    def el_catalyst(self, s, l, k, last, flanged):
        return self.inline(l, f"cat{k}", "catalyst", 50, k, length=mm(s.length("length", 0.10)), diameter=mm(s.length("diameter", 0.105)), cpsi=s.positive("cpsi", "number", 400.0),
                           wall=mm(s.length("wall", 1.1e-4)), cone=mm(s.length("cone", 0.06)))

    def el_muffler(self, s, l, k, last, flanged):
        kind = s.choice("type", ("absorptive", "chamber"), "absorptive")
        L_, D = s.length("length", 0.45), s.length("shell", 0.15)
        if kind == "absorptive":
            core = s.length("core", l[3])
            if core >= D:
                raise ConfigError(f"{s._at('core')} must be smaller than the shell")
            out = self.inline(l, f"muffler{k}", "absorber", 80, k, length=mm(L_), shell=mm(D), core=mm(core), porosity=s.get("porosity", "number", 0.30, 0.01, 0.8), hole=mm(s.length("hole", 3.5e-3)), packing=s.get("packing", "resistivity", 9000.0, 0))
            out[3] = core
            return out
        n, tl = int(s.positive("chambers", "number", 1)), s.length("tube_length", 0.05)
        ei, eo = s.get("extend_in", "length", 0.0, 0), s.get("extend_out", "length", 0.0, 0)
        if (L_ - (n - 1) * tl) / n <= ei + eo + 0.02:
            raise ConfigError(f"{s.where}: the inlet and outlet tubes do not fit into the chamber")
        return self.inline(l, f"muffler{k}", "chamber_muffler", 80, k, length=mm(L_), shell=mm(D), chambers=n, tube=mm(s.length("tube", l[3])), tube_length=mm(tl), extend_in=mm(ei) if ei else None, extend_out=mm(eo) if eo else None)

    def el_resonator(self, s, l, k, last, flanged):
        return self.inline(l, f"resonator{k}", "resonator", 40, k, volume=f"{s.positive('volume', 'volume', 1.5e-3) * 1e3:.4g} L", neck_diameter=mm(s.length("neck_diameter", 0.035)), neck_length=mm(s.length("neck_length", 0.05)))

    def el_quarter_wave(self, s, l, k, last, flanged):
        return self.inline(l, f"quarter{k}", "quarter_wave", 45, k, length=mm(s.length("length", 0.5)), diameter=mm(s.length("diameter", l[3])))

    def cross(self, kind, s, i, lines):
        a, b = lines
        x, yc = snap(max(a[1], b[1]) + 220), snap((a[2] + b[2]) / 2)
        if kind == "h_pipe":
            L_, D = s.length("length", 0.3), s.length("diameter", 0.8 * a[3])
            out = []
            for k, l in enumerate(lines):
                self.part(f"h{i}_{k + 1}", "junction", x, l[2])
                self.attach(l, f"h{i}_{k + 1}.port", x, l[2])
                out.append([f"h{i}_{k + 1}.port", x, l[2], l[3], None])
            self.pipe(f"h_pipe{i}", f"h{i}_1.port", f"h{i}_2.port", L_, D)
            return out
        ln, ang = s.length("length", 0.12), s.get("angle", "angle", 30.0)
        if kind == "x_pipe":
            id = f"x_pipe{i}"
            self.part(id, "x_pipe", x, yc, diameter=mm(a[3]), length=mm(ln), angle=deg(ang))
            for k, l in enumerate(lines):
                self.attach(l, f"{id}.in{k + 1}", x, yc)
            return [[f"{id}.out{k + 1}", x + 35, yc + (-25 if k == 0 else 25) * 3, l[3], None] for k, l in enumerate(lines)]
        id = f"y_pipe{i}"
        self.part(id, "collector", x, yc, merge_angle=deg(ang / 2))
        for k, l in enumerate(lines):
            port = f"{id}.in:{0.25 if k == 0 else 0.75}"
            if l[4] is not None:
                self.attach(l, port, x, yc)
            else:
                self.pipe(f"y_pipe{i}_in{k + 1}", l[0], port, ln, l[3])
        return [[f"{id}.out", x + 25, yc, math.sqrt(2) * a[3] * 0.92, None]]

    # --- two-stroke --------------------------------------------------------------------------------------------------------------------------
    def two_stroke(self):
        e = self.e
        n = int(e.positive("cylinders", "number", 1))
        bore, stroke = e.length("bore"), e.length("stroke")
        rod, cr = e.length("rod", 2.0 * stroke), e.positive("compression_ratio", "number", 14.0)
        pcr = e.positive("crankcase_compression", "number", 1.4)
        order = [int(x) for x in e.list("firing_order", default=list(range(1, n + 1)))]
        phases = firing_phases(order, e.list("firing_intervals", "angle", n, [360.0 / n]), 360.0)
        banks = e.raw("banks", [list(range(1, n + 1))])
        vd = math.pi / 4 * bore**2 * stroke
        ex, tr = e.sub("exhaust_port"), e.sub("transfer_ports")
        epo, we, cde = ex.positive("opens", "angle", 88.0), ex.length("width", 0.68 * bore), ex.positive("cd", "number", 0.75)
        tpo, wt, cdt = tr.positive("opens", "angle", 115.0), tr.length("width", 1.9 * bore), tr.positive("cd", "number", 0.72)
        Lt, Dt = tr.length("duct_length", 0.09), tr.length("duct_diameter", 0.62 * bore)
        ex.done(), tr.done()
        scav = e.get("scavenging", "number", 0.55, 0, 1)
        burn = self.combustion(fueling="premixed")
        s = self.cfg.sub("intake")
        r = s.sub("runner")
        Li, Di = r.length("length", 0.14), r.length("diameter", 0.66 * bore)
        r.done()
        reed = s.sub("reed")
        rf, rA, rl = reed.positive("frequency", "frequency", 330.0), reed.positive("area", "area", 0.85 * math.pi / 4 * Di**2), reed.length("lift", 0.009)
        rp = reed.positive("full_open_pressure", "pressure", 9000.0)
        reed.done()
        dth = s.length("throttle", Di)
        s.choice("type", ("reed",), "reed")
        s.done()
        self.y, self.n, self.vd = self.column(banks), n, vd * n
        case = vd * pcr / (pcr - 1.0)
        for c, yy in self.y.items():
            self.part(f"cyl{c}", "cylinder", X0, yy, cycle="two-stroke", bore=mm(bore), stroke=mm(stroke), rod=mm(rod), compression_ratio=cr, fires_at=deg(phases[c]), **burn)
            self.part(f"plug{c}", "spark_plug", X0, yy - 80, timing=None if self.auto else "fixed", advance=None if self.auto else deg(self.advance))
            self.link(f"plug{c}.tip", f"cyl{c}.head:0.5")
            self.part(f"ep{c}", "piston_port", X0 + 65, yy - 30, role="exhaust", opens=deg(epo), width=mm(we), cd=cde, scavenging=scav, flip=True)
            self.parts[f"ep{c}"]["at"] = [X0 + 65, yy - 30]
            self.link(f"ep{c}.cylinder", f"cyl{c}.side:0.25")
            self.part(f"tp{c}", "piston_port", X0 - 65, yy - 10, role="transfer", opens=deg(tpo), width=mm(wt), cd=cdt)
            self.parts[f"tp{c}"]["at"] = [X0 - 65, yy - 10]
            self.link(f"tp{c}.cylinder", f"cyl{c}.side2:0.58")
            self.part(f"case{c}", "volume", X0 - 180, yy + 120, size=[100, 60], volume=f"{case * 1e6:.5g} cc", cooling=1.5, wall_temperature="350 K", label=f"Crankcase {c}")
            self.link(f"cyl{c}.under", f"case{c}.port:0.4")
            self.pipe(f"transfer{c}", f"case{c}.port:0.1562", f"tp{c}.port", Lt, Dt, edges="rounded", wall="fixed", wall_temperature="370 K")
            self.part(f"reed{c}", "reed_valve", X0 - 280, yy + 120, area=f"{rA * 1e4:.4g} cm2", lift=mm(rl), frequency=f"{rf:g} Hz", full_open_pressure=f"{rp:g} Pa")
            self.link(f"reed{c}.out", f"case{c}.port:0.90625")
            self.part(f"carb{c}", "carburettor", X0 - 480, yy + 120, diameter=mm(dth), venturi=mm(dth), **{"lambda": round(self.lam, 4)}, richening=0.0)
            self.pipe(f"intake{c}", f"carb{c}.out", f"reed{c}.in", prof=[(0.0, dth), (Li, Di)], wall="fixed", wall_temperature="330 K")
            self.pipe(f"bell{c}", [X0 - 600, yy + 120], f"carb{c}.in", prof=[(0.0, 1.2 * Di), (0.06, dth)], edges="bell")
            self.link(f"cyl{c}.crank", "crank.pins")
        self.crank(X0, max(self.y.values()) + 220)
        self.phases, self.port_y = phases, -30
        x = piston_travel(stroke / 2, rod, epo)
        self.de = math.sqrt(4 * we * (stroke - x) * 0.85 / math.pi)
        self.out = {c: f"ep{c}.port" for c in self.y}
        self.exhaust(banks)

    # --- Wankel ----------------------------------------------------------------------------------------------------------------------------------
    def rotary(self):
        e = self.e
        n = int(e.positive("rotors", "number", 2))
        ecc, R, b = e.length("eccentricity", 0.015), e.length("radius", 0.105), e.length("width", 0.080)
        vh = 3 * math.sqrt(3) * ecc * R * b
        if e.has("chamber_volume"):  # a published displacement counts more than rounded dimensions
            want = e.positive("chamber_volume", "volume")
            b, vh = b * want / vh, want
        cr = e.positive("compression_ratio", "number", 9.7)
        ip, ep = e.sub("intake_port"), e.sub("exhaust_port")
        port = dict(intake_opens=deg(ip.get("opens", "angle", 80.0)), intake_closes=deg(ip.get("closes", "angle", 60.0)), intake_area=f"{ip.positive('area', 'area', 13e-4) * 1e4:g} cm2", intake_cd=ip.positive("cd", "number", 0.72), intake_ramp=deg(ip.positive("ramp", "angle", 70.0)),
                    exhaust_opens=deg(ep.get("opens", "angle", 75.0)), exhaust_closes=deg(ep.get("closes", "angle", 55.0)), exhaust_area=f"{ep.positive('area', 'area', 10e-4) * 1e4:g} cm2", exhaust_cd=ep.positive("cd", "number", 0.70), exhaust_ramp=deg(ep.positive("ramp", "angle", 45.0)))
        self.di, self.de = (math.sqrt(4 * parse(port[k], "area") / math.pi) * 1.02 for k in ("intake_area", "exhaust_area"))
        ip.done(), ep.done()
        burn = self.combustion("wiebe", delay=10.0, duration=85.0)
        phase = e.list("rotor_phases", "angle", n, [0.0]) if e.has("rotor_phases") else [k * 360.0 / n for k in range(n)]
        self.y, self.n, self.vd, self.phases = {r: (r - 1) * 170 for r in range(1, n + 1)}, n, vh * n, {r: p for r, p in enumerate(phase, 1)}
        for r, yy in self.y.items():
            self.part(f"rotor{r}", "rotor", X0, yy, eccentricity=mm(ecc), radius=mm(R), width=mm(b), compression_ratio=cr, fires_at=deg(phase[r - 1]), **port, **burn)
            self.part(f"plug{r}", "spark_plug", X0, yy - 80, timing=None if self.auto else "fixed", advance=None if self.auto else deg(self.advance))
            self.link(f"plug{r}.tip", f"rotor{r}.wall:0.5")
            self.part(f"inj{r}", "injector", X0 - 170, yy - 20, **{"lambda": round(self.lam, 4)})
            self.link(f"inj{r}.tip", f"intake{r}@90%")
            self.link(f"rotor{r}.shaft", "crank.pins")
        self.crank(X0, max(self.y.values()) + 150)
        self.into = {r: f"rotor{r}.intake" for r in self.y}
        self.out = {r: f"rotor{r}.exhaust" for r in self.y}
        self.port_y = 20
        self.intake([list(self.y)])
        self.exhaust([list(self.y)])


def piston_travel(r, rod, angle):
    a = math.radians(angle)
    return r + rod - r * math.cos(a) - math.sqrt(rod**2 - (r * math.sin(a)) ** 2)


def expand(raw: dict) -> dict:
    """The same description with `engine`, `intake` and `exhaust` replaced by parts."""
    x = Expander(raw)
    out = {k: v for k, v in raw.items() if k not in ("engine", "intake", "exhaust")}
    out.setdefault("ambient", {"temperature": "298.15 K"})
    out.update(fuel=x.fuel, octane=x.octane)
    sim = dict(out.get("simulation") or {})
    sim.setdefault("tolerance", x.tol)
    out["simulation"] = sim
    for body in x.parts.values():  # what the library would choose anyway only clutters the file
        for q in TYPES[body["type"]].params:
            if q.id in body and q.default is not None and q.dim != "table":
                try:
                    if read_value(q, body[q.id], {}) == q.default:
                        del body[q.id]
                except ConfigError:
                    pass
    out["parts"] = {**x.parts, **(raw.get("parts") or {})}
    out["pipes"] = {**x.pipes, **(raw.get("pipes") or {})}
    out["links"] = x.links + (raw.get("links") or [])
    if raw.get("probes") is None:
        first = next(iter(x.y))
        chamber = f"rotor{first}" if x.kind == "rotary" else f"cyl{first}"
        L = x.pipes[f"intake{first}"]
        n = parse(L["length"], "length") if "length" in L else L["profile"][-1][0] / 1e3
        out["probes"] = [
            {"id": "cylinder", "part": chamber, "quantity": "pressure", "label": f"Rotor {first}, first chamber" if x.kind == "rotary" else f"Cylinder {first} pressure"},
            {"id": "exhaust_port", "pipe": f"exhaust{first}", "x": "10 mm", "quantity": "pressure", "label": f"Exhaust port {first}"},
            {"id": "intake_port", "pipe": f"intake{first}", "x": mm(max(n - 0.03, 0)), "quantity": "pressure", "label": f"Intake port {first}"}]
        if "tailpipe" in x.pipes:
            out["probes"].append({"id": "tailpipe", "pipe": "tailpipe", "x": "50%", "quantity": "pressure", "label": "Tailpipe"})
    return out
