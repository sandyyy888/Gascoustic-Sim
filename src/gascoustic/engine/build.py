"""Turn an engine description into a gas-dynamics network.

An engine is nothing special to the solver: cylinders are volumes whose size changes with crank
angle, valves are openings that follow a table, manifolds are pipes and junctions. This module only
does the bookkeeping: geometry, valve timing, firing order, intake and exhaust plumbing, and a tidy
schematic position for everything.

Angles are crank (or eccentric-shaft) degrees; each cylinder's own angle is 0 at firing TDC.
"""
from __future__ import annotations

import math

import numpy as np

from ..gas.thermo import WorkingFluid, humid_air
from ..net.network import NTAB, End, Network
from ..units import ConfigError, Spec

ROOM_CD = 0.7


# --- valve events ---------------------------------------------------------------------------------
def cam_lift(theta, opens, closes, shape=1.6):
    """Normalised lift of a smooth cam between two seat angles."""
    s = (np.asarray(theta, float) - opens) / (closes - opens)
    return np.where((s > 0) & (s < 1), np.sin(np.pi * np.clip(s, 0, 1)) ** shape, 0.0)


def poppet_area(lift, diameter, count, cd, port_ratio=0.88, stem_ratio=0.22):
    """Effective flow area of poppet valves: curtain area at low lift, port throat at high lift."""
    curtain = math.pi * diameter * np.asarray(lift, float)
    throat = math.pi / 4 * diameter**2 * (port_ratio**2 - stem_ratio**2)
    with np.errstate(divide="ignore"):
        a = np.where(curtain > 0, (np.maximum(curtain, 1e-12) ** -3.0 + throat**-3.0) ** (-1 / 3), 0.0)
    return cd * count * a


def piston_position(theta_deg, r, l, offset=0.0):
    a = np.radians(theta_deg)
    s = r * np.sin(a) - offset
    return r + l - r * np.cos(a) - np.sqrt(l * l - s * s)


# --- firing ---------------------------------------------------------------------------------------
STANDARD_ORDERS = {
    ("inline", 1): [1], ("inline", 2): [1, 2], ("inline", 3): [1, 3, 2], ("inline", 4): [1, 3, 4, 2],
    ("inline", 5): [1, 2, 4, 5, 3], ("inline", 6): [1, 5, 3, 6, 2, 4], ("inline", 8): [1, 6, 2, 5, 8, 3, 7, 4],
    ("flat", 2): [1, 2], ("flat", 4): [1, 3, 2, 4], ("flat", 6): [1, 6, 2, 4, 3, 5],
    ("v", 2): [1, 2], ("v", 4): [1, 3, 2, 4], ("v", 6): [1, 2, 3, 4, 5, 6], ("v", 8): [1, 8, 4, 3, 6, 5, 7, 2],
    ("v", 10): [1, 6, 5, 10, 2, 7, 3, 8, 4, 9], ("v", 12): [1, 7, 5, 11, 3, 9, 6, 12, 2, 8, 4, 10],
    ("w", 16): [1, 14, 9, 4, 7, 12, 15, 6, 13, 8, 3, 16, 11, 2, 5, 10],
    ("radial", 5): [1, 3, 5, 2, 4], ("radial", 7): [1, 3, 5, 7, 2, 4, 6], ("radial", 9): [1, 3, 5, 7, 9, 2, 4, 6, 8],
}


def default_banks(layout, n):
    if layout in ("v", "flat", "w", "vr") and n > 1:
        if (layout, n) in (("v", 10), ("v", 12), ("w", 16)):  # numbered bank by bank
            return [list(range(1, n // 2 + 1)), list(range(n // 2 + 1, n + 1))]
        return [list(range(1, n + 1, 2)), list(range(2, n + 1, 2))]
    return [list(range(1, n + 1))]


def firing_phases(order, intervals, period):
    """Crank angle at which each cylinder passes firing TDC."""
    phases, a = {}, 0.0
    for c, step in zip(order, intervals):
        phases[c] = a
        a += step
    if abs(a - period) > 0.5:
        raise ConfigError(f"engine.firing_intervals add up to {a:g} deg; one cycle is {period:g} deg")
    return phases


def span(length):
    """Drawing length of a pipe: compressed so that short runners and long tailpipes both read well."""
    return 0.10 + 0.55 * math.sqrt(max(length, 0.0))


def curve(p, q, n=14):
    """Smooth S-curve between two points of the schematic."""
    t = np.linspace(0, 1, n)
    e = t * t * (3 - 2 * t)
    return [[float(p[0] + (q[0] - p[0]) * a), float(p[1] + (q[1] - p[1]) * b)] for a, b in zip(t, e)]


class EngineBuilder:
    def __init__(self, cfg: Spec):
        self.cfg = cfg
        amb = cfg.sub("ambient")
        self.p0 = amb.positive("pressure", "pressure", 101325.0)
        self.T0 = amb.positive("temperature", "temperature", 298.15)
        rh = amb.get("humidity", "number", 0.0, 0, 1)
        amb.done()
        e = self.e = cfg.sub("engine")
        self.type = e.choice("type", ("four-stroke", "two-stroke", "rotary"), "four-stroke")
        fluid = WorkingFluid.engine(e.raw("fuel", "gasoline"), humid_air(self.T0, self.p0, rh))
        self.net = Network(fluid, self.p0, self.T0)
        self.net.octane = e.get("octane", "number", 95.0)
        self.afr = fluid.reaction.afr
        # real cylinders never breathe exactly alike; this is what puts half orders into the sound
        self.tol = e.get("tolerance", "number", 0.015, 0, 0.2)
        self.rng = np.random.default_rng(int(e.get("seed", "number", 1)))
        self.valves_ctrl = {}
        getattr(self, {"four-stroke": "four_stroke", "two-stroke": "two_stroke", "rotary": "rotary"}[self.type])()

    def spread(self):
        return float(1 + self.tol * np.clip(self.rng.standard_normal(), -2, 2))

    # --- shared pieces ---------------------------------------------------------------------------
    def combustion(self, default_model="flame", **over):
        """Read engine.combustion; returns the per-cylinder settings."""
        c = self.e.sub("combustion")
        models = {"flame": "B_FLAME", "wiebe": "B_WIEBE", "diesel": "B_DIESEL", "none": "B_NONE"}
        model = c.choice("model", tuple(models), default_model)
        spark = c.raw("spark", "auto")
        ca50 = c.get("ca50", "angle", 8.0)
        lam = c.positive("lambda", "number", 1.35 if model == "diesel" else 0.9)
        fuel_in = c.choice("fueling", ("port", "direct", "premixed"), over.pop("fueling", "port"))
        fl = self.net.fluid
        share = {"port": 0.5, "direct": 0.9, "premixed": 0.0}[fuel_in]
        f = {
            "CF_SPARK": 20.0 if spark == "auto" and model != "diesel" else 0.0,
            "CF_CA50SET": ca50 if spark == "auto" and model != "diesel" else -1e3,
            "CF_DELAY": c.get("delay", "angle", over.get("delay", 12.0)),
            "CF_DUR": c.positive("duration", "angle", over.get("duration", 60.0 if model == "diesel" else 50.0)),
            "CF_WM": c.get("shape", "number", 2.0),
            "CF_ETA": c.get("efficiency", "number", 0.97, 0, 1),
            "CF_COV": c.get("variation", "number", 0.03, 0, 0.5),
            "CF_TURB": c.positive("turbulence", "number", 1.0),
            "CF_TRAVEL": c.positive("flame_travel", "number", 1.0),
            "CF_KSTEP": 2.0 if spark == "auto" and c.flag("knock_control", True) else 0.0,
            "CF_HVAP": float(fl.components[2].h(300.0)) - share * fl.reaction.h_vap,
        }
        self.spark = 0.0 if spark == "auto" else c.get("spark", "angle")
        if model == "diesel":
            self.spark = c.get("injection", "angle", 8.0)
        self.lam = lam
        self.model = model
        self.fueling = fuel_in
        c.done()
        fmode = 2 if model == "diesel" else 0 if model == "none" else {"premixed": 0, "port": 1, "direct": 2}[fuel_in]
        from ..net import layout as L

        return f, {"CI_COMB": getattr(L, models[model]), "CI_FUEL": fmode}

    def crank(self, vdisp, stroke, nrev, inertia, fmep=(0.35e5, 0.005, 9.0e3, 90.0)):
        e = self.e
        run = self.cfg.sub("run")
        fr = e.sub("friction")
        fa, fb = fr.get("constant", "pressure", fmep[0]), fr.get("pressure_factor", "number", fmep[1])
        fc, fd = fr.get("speed", "number", fmep[2]), fr.get("speed_squared", "number", fmep[3])
        fr.done()
        redline = e.positive("redline", "rpm", 7000.0)
        idle = e.get("idle", "rpm", 900.0)
        mode = run.choice("mode", ("dyno", "free"), "dyno")
        rpm = run.positive("rpm", "rpm", 3000.0)
        self.net.crank = {
            "X_INERTIA": e.positive("inertia", "inertia", inertia), "X_FA": fa, "X_FB": fb, "X_FC": fc, "X_FD": fd,
            "X_VDISP": vdisp, "X_STROKE": stroke, "X_NREV": nrev, "X_OMEGA": rpm * math.pi / 30,
            "X_MODE": 1 if mode == "free" else 0, "X_LOADSPD": 1.0,
            "U_RPM": rpm, "U_THROTTLE": run.get("throttle", "number", 1.0, 0, 1), "U_SPARK": self.spark,
            "U_LAMBDA": self.lam, "U_IGN": 1.0, "U_FUEL": 1.0, "U_LIMIT": redline * 1.03, "U_IDLE": idle,
            "U_LOAD": run.get("load", "torque", 0.0), "U_STARTER": 1.0 if mode == "free" else 0.0,
        }
        self.net.meta.update(kind="engine", engine=self.type, idle=idle, redline=redline, displacement=vdisp,
                             nrev=nrev, fuel=self.net.fluid.components[2].name)
        run.done()

    def walls(self, head=490.0, piston=530.0, liner=420.0):
        w = self.e.sub("walls")
        out = {"CF_THEAD": w.positive("head", "temperature", head), "CF_TPIST": w.positive("piston", "temperature", piston),
               "CF_TLINER": w.positive("liner", "temperature", liner), "CF_HMULT": w.get("heat_factor", "number", 1.0, 0)}
        w.done()
        return out

    # --- four-stroke -----------------------------------------------------------------------------
    def four_stroke(self):
        e, net = self.e, self.net
        layout = e.choice("layout", ("inline", "v", "vr", "w", "flat", "radial"), "inline")
        n = int(e.positive("cylinders", "number", 4))
        bore, stroke = e.length("bore"), e.length("stroke")
        rod = e.length("rod", 1.65 * stroke)
        off = e.get("pin_offset", "length", 0.0)
        cr = e.positive("compression_ratio", "number", 10.5)
        if cr <= 1.5:
            raise ConfigError("engine.compression_ratio must be above 1.5")
        if rod <= stroke / 2:
            raise ConfigError("engine.rod must be longer than half the stroke")
        order = [int(x) for x in e.list("firing_order", default=STANDARD_ORDERS.get((layout, n), list(range(1, n + 1))))]
        if sorted(order) != list(range(1, n + 1)):
            raise ConfigError(f"engine.firing_order must list each of the {n} cylinders once, got {order}")
        steps = e.list("firing_intervals", "angle", n, [720.0 / n])
        phases = firing_phases(order, steps, 720.0)
        banks = e.raw("banks", default_banks(layout, n))
        if sorted(c for b in banks for c in b) != list(range(1, n + 1)):
            raise ConfigError("engine.banks must contain every cylinder exactly once")
        ap = math.pi / 4 * bore**2
        vd = ap * stroke
        iv, ev = e.sub("intake_valves"), e.sub("exhaust_valves")
        ni, di, li = int(iv.positive("count", "number", 2)), iv.length("diameter", 0.385 * bore), iv.length("lift", 0.0105)
        ivo, ivc = 360 - iv.get("opens", "angle", 12.0), 540 + iv.get("closes", "angle", 48.0)
        cdi, shi = iv.positive("cd", "number", 0.75), iv.positive("profile", "number", 1.6)
        ne, de, le = int(ev.positive("count", "number", 2)), ev.length("diameter", 0.33 * bore), ev.length("lift", 0.0100)
        evo, evc = 180 - ev.get("opens", "angle", 50.0), 360 + ev.get("closes", "angle", 12.0)
        cde, she = ev.positive("cd", "number", 0.72), ev.positive("profile", "number", 1.6)
        iv.done(), ev.done()
        if not (ivo < ivc and evo < evc):
            raise ConfigError("a valve closes before it opens; check the opens/closes angles")
        fcomb, icomb = self.combustion(duration=50.0)
        diesel = self.model == "diesel"
        fwall = self.walls()
        th = np.linspace(0, 720, NTAB)

        def wrapped(open_, close, shape, d, count, lift, cd):
            y = cam_lift(th, open_, close, shape) + cam_lift(th + 720, open_, close, shape) + cam_lift(th - 720, open_, close, shape)
            return poppet_area(lift * y, d, count, cd)

        tab_i = net.table(wrapped(ivo, ivc, shi, di, ni, li, cdi))
        tab_e = net.table(wrapped(evo, evc, she, de, ne, le, cde))
        cam_i = net.control("intake_cam", 0.0, -50, 50, "Intake cam shift", "deg")
        cam_e = net.control("exhaust_cam", 0.0, -50, 50, "Exhaust cam shift", "deg")

        # schematic: one row per cylinder, bank after bank
        y = {}
        row = 0.0
        pitch = 0.42 if n <= 4 else 0.34 if n <= 6 else 0.29
        for b in banks:
            for c in b:
                y[c] = row
                row += pitch
            row += 0.16
        mid = (row - 0.16 - pitch) / 2
        y = {c: v - mid for c, v in y.items()}
        comb = {"CF_VDISP": vd, "CF_AP": ap, "CF_R": stroke / 2, "CF_L": rod, "CF_OFF": off, "CF_VC": vd / (cr - 1),
                "CF_BORE": bore, "CF_PERIOD": 720.0, "CF_AHEAD": 1.25 * ap, "CF_APIST": 1.05 * ap,
                "CF_COVOL": 8.6e-4, "CF_IVC": ivc, "CF_EVO": evo, **fwall, **fcomb}
        self.cyl = {}
        for c in range(1, n + 1):
            node = net.node(f"cyl{c}", "volume", V=vd, cyl=c, pos=[0.0, y[c]])
            net.cylinders.append({"node": node, "f": {**comb, "CF_PHASE": phases[c]}, "i": {"CI_KIND": 0, **icomb}})
            self.cyl[c] = {
                "node": node, "y": y[c],
                "iv": net.valve("table", self.spread(), table=tab_i, cyl=c - 1, control=cam_i),
                "ev": net.valve("table", self.spread(), table=tab_e, cyl=c - 1, control=cam_e),
                "di": di * math.sqrt(ni) * 0.92, "de": de * math.sqrt(ne) * 0.92,
            }
        self.vd_total = vd * n
        self.crank(vd * n, stroke, 2.0, 0.035 + 0.07 * vd * n * 1e3)
        net.meta.update(layout=layout, cylinders=n, firing_order=order, banks=banks, bore=bore, stroke=stroke, rod=rod,
                        compression_ratio=cr, phases=[phases[c] for c in range(1, n + 1)], period=720.0,
                        timing=dict(ivo=ivo, ivc=ivc, evo=evo, evc=evc), row=min(pitch, 0.36))
        self.intake(banks, throttled=not diesel)
        self.exhaust(banks)
        e.done()

    def intake_end(self, d):
        port = self.fueling == "port" and self.model not in ("diesel", "none")
        return End(d["node"], valve=d["iv"], fuel=self.net.injector(film=0.3) if port else -1, links=d.get("ilinks", ()))

    def exhaust_end(self, d):
        return End(d["node"], valve=d["ev"], loss=0.0, stratify=getattr(self, "strat", 0.0), links=d.get("elinks", ()))

    # --- intake ----------------------------------------------------------------------------------
    def throttle_valve(self, diameter):
        """Butterfly throttle: projected open area against pedal position."""
        x = np.linspace(0, 1, 181)
        a0 = math.radians(6.0)
        ang = a0 + x**1.5 * (math.pi / 2 - a0)
        area = 1 - np.cos(ang) / math.cos(a0)
        tab = self.net.table(area)
        from ..net import layout as L

        full = 0.88 * math.pi / 4 * diameter**2
        return self.net.valve("control", full, table=tab, control=L.U_THROTTLE, min=0.0015 * full)

    def intake(self, banks, throttled=True):
        net, s = self.net, self.cfg.sub("intake")
        kind = s.choice("type", ("plenum", "individual"), "plenum")
        r = s.sub("runner")
        L_, D = r.length("length", 0.35), r.raw("diameter")
        n = len(self.cyl)
        some = next(iter(self.cyl.values()))
        D = r.list("diameter", "length", None, [some["di"]]) if D is not None else [some["di"]]
        bell = r.get("entry_loss", "number", 0.1, 0)
        Tr = r.positive("wall_temperature", "temperature", self.T0 + 25)
        r.done()
        cars = {"wall_temperature": Tr, "roughness": 1e-5, "group": "intake"}
        dth = s.length("throttle", 0.75 * some["di"] * math.sqrt(max(n, 1)) if kind == "plenum" else some["di"])
        xr = -0.20 - span(L_)
        # boost: the engine breathes from a pressurised, intercooled supply (an ideal charger)
        boost, Tc = s.get("boost", "pressure", 0.0, 0), s.positive("charge_temperature", "temperature", 318.15)
        air = {}
        source = "ambient"
        if boost > 0:
            slot = net.control("boost", 1.0, 0.0, 1.5, "Boost pressure", "bar", boost / 1e5)
            source, air = net.node("charger", "atmosphere", p=self.p0 + boost, T=Tc, blow=(slot, boost, self.p0)), {"radiation": "none"}
            net.meta["boost"] = boost
        if kind == "individual":
            for c, d in self.cyl.items():
                v = self.throttle_valve(dth) if throttled else -1
                # throttle sits just behind the bellmouth: a tiny junction separates it from the runner
                top = net.pipe(f"trumpet{c}", End(source, **air), End(net.node(f"itb{c}", "volume", V=1.2e-4, pos=[xr, d["y"]]), valve=v),
                               length=0.06, diameter=[dth * 1.15, dth], **cars)
                top.path = [[xr - 0.16, d["y"]], [xr, d["y"]]]
                p = net.pipe(f"intake{c}", End(f"itb{c}", loss=0.02), self.intake_end(d),
                             length=L_, diameter=D, **cars)
                p.path = curve([xr, d["y"]], [-0.075, d["y"]])
            s.done()
            return
        V = s.positive("plenum", "volume", 0.8 * self.vd_total)
        shared = s.flag("shared_plenum", True)
        groups = [sum(banks, [])] if shared else banks
        duct, box = s.sub("duct"), s.get("airbox", "volume", 6e-3)
        Ld, Dd = duct.length("length", 0.45), duct.length("diameter", 1.12 * dth)
        duct.done()
        sn = s.sub("snorkel")
        Ls, Ds = sn.length("length", 0.25), sn.length("diameter", 1.12 * dth)
        sn.done()
        s.done()
        for g, cyls in enumerate(groups):
            tag = "" if len(groups) == 1 else str(g + 1)
            yc = float(np.mean([self.cyl[c]["y"] for c in cyls]))
            hh = max(self.cyl[c]["y"] for c in cyls) - min(self.cyl[c]["y"] for c in cyls)
            pl = net.node(f"plenum{tag}", "volume", V=V / len(groups), pos=[xr, yc], size=[0.16, hh + 0.22], hA=2.0, Tw=Tr)
            for c in cyls:
                d = self.cyl[c]
                p = net.pipe(f"intake{c}", End(pl, loss=bell), self.intake_end(d),
                             length=L_, diameter=D, **cars)
                p.path = [[xr + 0.08, d["y"]], [-0.075, d["y"]]]
            v = self.throttle_valve(dth) if throttled else -1
            x1 = xr - 0.08 - span(Ld)
            if box > 0:
                ab = net.node(f"airbox{tag}", "volume", V=box, pos=[x1 - 0.12, yc], size=[0.24, 0.30], hA=2.0, Tw=self.T0)
                p = net.pipe(f"duct{tag}", End(ab, loss=0.2), End(pl, valve=v), length=Ld, diameter=Dd, **cars)
                p.path = [[x1, yc], [xr - 0.08, yc]]
                x2 = x1 - 0.24 - span(Ls)
                p = net.pipe(f"snorkel{tag}", End(source, loss=0.2, **air), End(ab), length=Ls, diameter=Ds, **cars)
                p.path = [[x2, yc], [x1 - 0.24, yc]]
            else:
                p = net.pipe(f"duct{tag}", End(source, loss=0.2, **air), End(pl, valve=v), length=Ld, diameter=Dd, **cars)
                p.path = [[x1, yc], [xr - 0.08, yc]]

    # --- exhaust ---------------------------------------------------------------------------------
    def hot(self, T, thickness=1.5e-3, grid=None):
        """Settings of an exhaust pipe whose metal finds its own temperature. `grid` is the gas
        temperature the cell size is chosen for: blowdown gas near the valves is much hotter (and
        its waves faster) than the average."""
        return {"wall_auto": {"thickness": thickness, "emissivity": 0.75, "h_out": 25.0},
                "design_temperature": grid or T * 1.25, "init": {"T": 0.8 * T, "Y1": 1.0}, "group": "exhaust", "reactive": True,
                "wall_temperature": 0.62 * T}

    @staticmethod
    def geometry(s: Spec, L=None, D=None):
        """Length and diameter profile from {length, diameter} or {profile: [[x, d], ...]}."""
        if s.has("profile"):
            rows = s.raw("profile")
            from ..units import parse

            prof = [(parse(x, "length", s._at("profile")), parse(d, "length", s._at("profile"))) for x, d in rows]
            return prof[-1][0], prof
        length = s.length("length", L)
        d = s.list("diameter", "length", None, None if D is None else [D])
        return length, [(length * i / max(len(d) - 1, 1), v) for i, v in enumerate(d if len(d) > 1 else d * 2)]

    def exhaust(self, banks):
        net, s = self.net, self.cfg.sub("exhaust")
        some = next(iter(self.cyl.values()))
        port = s.sub("port")
        Lp, Dp = port.length("length", 0.07), port.length("diameter", some["de"])
        Tp = port.positive("wall_temperature", "temperature", 480.0)
        port.done()
        h = s.sub("headers")
        style = h.choice("style", ("4-1", "4-2-1", "log", "individual", "custom"), "4-1")
        pr = h.sub("primary")
        lens = pr.raw("lengths")
        if lens is not None:  # unequal-length headers
            from ..units import parse

            lens = {c: parse(v, "length", "exhaust.headers.primary.lengths") for c, v in zip(self.cyl, lens)}
        Lr, prof = self.geometry(pr, 0.45, some["de"] * 1.12)
        pr.done()
        se = h.sub("secondary")
        Ls2, prof2 = self.geometry(se, 0.40, prof[-1][1] * 1.18)
        se.done()
        ang = math.radians(h.get("merge_angle", "angle", 15.0))
        groups_cfg = h.raw("groups")
        logd, logs = h.length("log_diameter", prof[-1][1] * 1.25), h.length("log_spacing", 0.095)
        h.done()
        out_d = math.sqrt(2.2) * prof[-1][1]

        def primary(c, node, target, k=0, count=1):
            d = self.cyl[c]
            L_ = (lens or {}).get(c, Lr) * self.spread()
            sc = L_ / prof[-1][0]
            pp = [(0.0, Dp), (Lp, Dp)] + [(Lp + max(x * sc, 1e-3), dd) for x, dd in prof]
            fan = 2 * math.pi * k / max(count, 1)
            dirn = (-math.cos(ang), math.sin(ang) * math.cos(fan), math.sin(ang) * math.sin(fan))
            p = net.pipe(f"exhaust{c}", self.exhaust_end(d), End(node, dir=dirn),
                         length=Lp + L_, profile=pp, heat=1.0, bend_loss=0.3, **self.hot(1000.0, grid=1500.0))
            p.wall_auto["cooled"] = (Lp, Tp)
            p.path = curve([0.075 if self.type != "rotary" else 0.165, d["y"]], target)

        lines = []  # (current node, x, y, diameter)
        for b, bank in enumerate(banks):
            tag = "" if len(banks) == 1 else "LR"[b] if len(banks) == 2 else str(b + 1)
            yc = float(np.mean([self.cyl[c]["y"] for c in bank]))
            x1 = 0.10 + span(Lr + Lp)
            if style == "individual":
                for c in bank:
                    nd = net.node(f"flange{c}", "junction", pos=[x1, self.cyl[c]["y"]])
                    primary(c, nd, [x1, self.cyl[c]["y"]])
                    lines.append([nd, x1, self.cyl[c]["y"], prof[-1][1]])
                continue
            if style == "log":
                prev = None
                for k, c in enumerate(bank):
                    nd = net.node(f"log{c}", "junction", pos=[x1, self.cyl[c]["y"]])
                    p_ang = math.radians(75)
                    primary(c, nd, [x1, self.cyl[c]["y"]])
                    net.get_pipe(f"exhaust{c}").b.dir = (-math.cos(p_ang), math.sin(p_ang), 0.0)
                    if prev:
                        q = net.pipe(f"log{c}_pipe", End(prev), End(nd), length=logs, diameter=logd, **self.hot(1000.0, 4e-3, grid=1500.0))
                        q.path = [net.nodes[prev]["pos"], net.nodes[nd]["pos"]]
                    prev = nd
                lines.append([prev, x1, self.cyl[bank[-1]]["y"], logd * 1.1])
                continue
            groups = groups_cfg if (groups_cfg and len(banks) == 1) else None
            if style == "4-2-1" and not groups and len(bank) >= 4:
                # pair cylinders that fire as far apart as possible
                ph = {c: net.meta["phases"][c - 1] for c in bank}
                rest, groups = sorted(bank, key=lambda c: ph[c]), []
                while rest:
                    a = rest.pop(0)
                    if rest:
                        q = min(rest, key=lambda c: abs(((ph[c] - ph[a]) % 720) - 360))
                        rest.remove(q)
                        groups.append([a, q])
                    else:
                        groups.append([a])
            if groups:
                x2 = x1 + span(Ls2)
                col = net.node(f"collector{tag}", "junction", pos=[x2, yc])
                for k, g in enumerate(groups):
                    ys = float(np.mean([self.cyl[c]["y"] for c in g])) * 0.55 + yc * 0.45 + (k - (len(groups) - 1) / 2) * 0.10
                    nd = net.node(f"merge{tag}{k + 1}", "junction", pos=[x1, ys])
                    for j, c in enumerate(g):
                        primary(c, nd, [x1, ys], j, len(g))
                    fan = 2 * math.pi * k / len(groups)
                    q = net.pipe(f"secondary{tag}{k + 1}", End(nd), End(col, dir=(-math.cos(ang), math.sin(ang) * math.cos(fan), math.sin(ang) * math.sin(fan))),
                                 length=Ls2, profile=prof2, **self.hot(950.0, grid=1400.0))
                    q.path = curve([x1, ys], [x2, yc])
                lines.append([col, x2, yc, out_d])
            else:
                nd = net.node(f"collector{tag}", "junction", pos=[x1, yc])
                for k, c in enumerate(bank):
                    primary(c, nd, [x1, yc], k, len(bank))
                lines.append([nd, x1, yc, out_d if len(bank) > 1 else prof[-1][1]])
        system = s.raw("system", [{"pipe": {"length": 1.2}}])
        flanged = s.flag("flanged_exit", False)
        s.done()
        self.system(lines, system, "exhaust.system", flanged)

    def system(self, lines, elements, where, flanged=False, T=950.0):
        """Lay out the rest of the exhaust: a list of elements applied to every parallel line."""
        net = self.net
        if not isinstance(elements, list) or not elements:
            raise ConfigError(f"{where} must be a list of elements such as '- pipe: {{length: 1 m, diameter: 55 mm}}'")
        count = 0
        for i, item in enumerate(elements):
            at = f"{where}[{i}]"
            if not isinstance(item, dict) or len(item) != 1:
                raise ConfigError(f"{at}: write one element per entry, for example '- pipe: {{length: 1 m}}'")
            (kind, body), = item.items()
            last = i == len(elements) - 1
            s = Spec(body, f"{at}.{kind}")
            T = max(T - 60.0, 550.0)
            if kind in ("x_pipe", "y_pipe", "h_pipe"):
                if len(lines) != 2:
                    raise ConfigError(f"{at}: {kind} needs exactly two parallel exhaust lines, there are {len(lines)}")
                a, b = lines
                x, yc = max(a[1], b[1]) + 0.18, 0.5 * (a[2] + b[2])
                if kind == "h_pipe":
                    L_, D = s.length("length", 0.3), s.length("diameter", 0.8 * a[3])
                    q = net.pipe(f"h_pipe{i}", End(a[0], dir=(0, 1, 0)), End(b[0], dir=(0, -1, 0)), length=L_, diameter=D, **self.hot(T))
                    q.path = [[a[1], a[2]], [b[1], b[2]]]
                else:
                    ln = s.length("length", 0.12)
                    nd = net.node(f"{kind}{i}", "junction", pos=[x, yc])
                    half = math.radians(s.get("angle", "angle", 30.0) / 2)
                    for k, l in enumerate(lines):
                        q = net.pipe(f"{kind}{i}_in{k + 1}", End(l[0]), End(nd, dir=(-math.cos(half), (-1) ** (k + 1) * math.sin(half), 0)),
                                     length=ln, diameter=l[3], **self.hot(T))
                        q.path = curve([l[1], l[2]], [x, yc], 8)
                    if kind == "y_pipe":
                        lines = [[nd, x, yc, math.sqrt(2) * a[3] * 0.92]]
                    else:
                        new = []
                        for k, l in enumerate(lines):
                            m = net.node(f"x_out{i}_{k + 1}", "junction", pos=[x + 0.18, l[2]])
                            q = net.pipe(f"{kind}{i}_out{k + 1}", End(nd, dir=(math.cos(half), (-1) ** k * -math.sin(half), 0)), End(m),
                                         length=ln, diameter=l[3], **self.hot(T))
                            q.path = curve([x, yc], [x + 0.18, l[2]], 8)
                            new.append([m, x + 0.18, l[2], l[3]])
                        lines = new
                s.done()
                continue
            if kind == "split":
                k = int(s.positive("count", "number", 2))
                s.done()
                lines = [[l[0], l[1], l[2] + (j - (k - 1) / 2) * 0.35, l[3] * 0.8] for l in lines for j in range(k)]
                continue
            new = []
            for l in lines:
                count += 1
                sub = Spec(body, f"{at}.{kind}")
                end = None
                if last:
                    end = End("ambient", radiation="flanged" if flanged else "unflanged")
                fn = {"pipe": self._el_pipe, "catalyst": self._el_catalyst, "muffler": self._el_muffler,
                      "resonator": self._el_resonator, "quarter_wave": self._el_quarter}.get(kind)
                if fn is None:
                    raise ConfigError(f"{at}: unknown element '{kind}' (use pipe, catalyst, muffler, resonator, "
                                      "quarter_wave, x_pipe, y_pipe, h_pipe or split)")
                if last and kind != "pipe":
                    raise ConfigError(f"{where}: the last element must be a pipe (the tailpipe)")
                new.append(fn(sub, l, count, end, T))
                sub.done()
            lines = new

    def _el_pipe(self, s, l, k, end, T):
        L_, prof = self.geometry(s, None, l[3])
        bends = s.get("bends", "angle", 0.0)
        name = s.raw("name", f"pipe{k}" if end is None else ("tailpipe" if k < 2 or not any(p.id == "tailpipe" for p in self.net.pipes) else f"tailpipe{k}"))
        if any(p.id == name for p in self.net.pipes):
            name = f"{name}_{k}"
        x2 = l[1] + span(L_)
        nd = None
        if end is None:
            nd = self.net.node(f"joint{k}", "junction", pos=[x2, l[2]])
            end = End(nd)
        # bend loss about 0.3 per 90 degrees for normal mandrel bends
        q = self.net.pipe(name, End(l[0]), end, length=L_, profile=prof, bend_loss=0.3 * bends / 90.0, **self.hot(T))
        q.path = [[l[1], l[2]], [x2, l[2]]]
        return [nd, x2, l[2], prof[-1][1]]

    def _el_catalyst(self, s, l, k, end, T):
        """Honeycomb brick: thousands of parallel channels, laminar and hot."""
        net = self.net
        L_, D = s.length("length", 0.10), s.length("diameter", 0.105)
        cpsi, wall = s.positive("cpsi", "number", 400.0), s.length("wall", 1.1e-4)
        cone = s.length("cone", 0.06)
        pitch = 0.0254 / math.sqrt(cpsi)
        open_ = (pitch - wall) ** 2 / pitch**2
        n = int(D**2 * math.pi / 4 / pitch**2)
        d = (pitch - wall) * 2 / math.sqrt(math.pi)  # circle of equal area
        x1, x2, x3 = l[1] + span(cone), l[1] + span(cone) + span(L_), l[1] + 2 * span(cone) + span(L_)
        a, b, c = (net.node(f"cat{k}{t}", "junction", pos=[x, l[2]]) for t, x in (("a", x1), ("b", x2), ("c", x3)))
        q = net.pipe(f"cat{k}_in", End(l[0]), End(a), length=cone, diameter=[l[3], D], **self.hot(T))
        q.path = [[l[1], l[2]], [x1, l[2]]]
        q = net.pipe(f"cat{k}_brick", End(a), End(b), length=L_, diameter=d, channels=n, friction=1.0, **self.hot(T))
        q.path = [[x1, l[2]], [x2, l[2]]]
        q.outline = D
        q = net.pipe(f"cat{k}_out", End(b), End(c), length=cone, diameter=[D, l[3]], **self.hot(T))
        q.path = [[x2, l[2]], [x3, l[2]]]
        net.meta.setdefault("catalysts", []).append({"id": f"cat{k}_brick", "open": open_})
        return [c, x3, l[2], l[3]]

    def _el_muffler(self, s, l, k, end, T):
        net = self.net
        kind = s.choice("type", ("absorptive", "chamber"), "absorptive")
        L_, D = s.length("length", 0.45), s.length("shell", 0.15)
        x2 = l[1] + span(L_)
        nd = net.node(f"muffler{k}_out", "junction", pos=[x2, l[2]])
        if kind == "absorptive":
            # straight perforated core surrounded by a packed shell
            core = s.length("core", l[3])
            por, dh = s.get("porosity", "number", 0.30, 0.01, 0.8), s.length("hole", 3.5e-3)
            res = s.get("packing", "resistivity", 9000.0, 0)
            if core >= D:
                raise ConfigError(f"{s._at('core')} must be smaller than the shell")
            q = net.pipe(f"muffler{k}_core", End(l[0]), End(nd), length=L_, diameter=core, **self.hot(T))
            q.path = [[l[1], l[2]], [x2, l[2]]]
            hot = self.hot(T * 0.85)
            hot["design_temperature"] = T
            sh = net.pipe(f"muffler{k}_shell", End(net.node(f"muffler{k}_w1", "wall")), End(net.node(f"muffler{k}_w2", "wall")),
                          length=L_, area=math.pi / 4 * (D**2 - core**2), resistivity=res, **hot)
            sh.path = [[l[1], l[2]], [x2, l[2]]]
            sh.outline = D
            net.perforation(q.id, sh.id, 0.0, 0.0, L_, por, dh, resistance=0.0)
            return [nd, x2, l[2], core]
        # reactive: expansion chambers, inlet and outlet tubes may reach inside
        nch = int(s.positive("chambers", "number", 1))
        ext_in, ext_out = s.get("extend_in", "length", 0.0, 0), s.get("extend_out", "length", 0.0, 0)
        tube = s.length("tube", l[3])
        tl = s.length("tube_length", 0.05)
        Lc = (L_ - (nch - 1) * tl) / nch
        if Lc <= ext_in + ext_out + 0.02:
            raise ConfigError(f"{s.where}: the inlet and outlet tubes do not fit into the chamber")
        ext_in, ext_out = (v if v >= 0.025 else 0.0 for v in (ext_in, ext_out))  # shorter stubs do nothing
        node, x = l[0], l[1]
        dx = (x2 - l[1]) / nch
        for j in range(nch):
            last = j == nch - 1
            feed = l[3] if j == 0 else tube
            into = ext_in + (tl if j else 0.0)
            a = node
            if into > 0:  # tube reaching into (or through the wall of) this chamber
                a = net.node(f"muffler{k}_{j}a", "junction", pos=[x + dx * (0.05 + 0.85 * ext_in / Lc), l[2]])
                q = net.pipe(f"muffler{k}_in{j + 1}", End(node), End(a), length=into, diameter=feed, **self.hot(T))
                q.path = [net.nodes[node]["pos"], net.nodes[a]["pos"]]
            b = nd if (last and ext_out == 0) else net.node(f"muffler{k}_{j}b", "junction",
                                                            pos=[x + dx * (0.95 - 0.85 * ext_out / Lc), l[2]])
            q = net.pipe(f"muffler{k}_chamber{j + 1}", End(a), End(b), length=Lc - ext_in - ext_out, diameter=D, **self.hot(T * 0.9))
            q.path = [net.nodes[a]["pos"], net.nodes[b]["pos"]]
            for nm, nod, ln, inner, sgn in (("n", a, ext_in, feed, -1), ("x", b, ext_out, tube if not last else l[3], 1)):
                if ln > 0:  # annular pocket around an extended tube: a quarter-wave trap
                    w = net.node(f"muffler{k}_{j}w{nm}", "wall")
                    r = net.pipe(f"muffler{k}_pocket{j + 1}{nm}", End(nod, dir=(sgn, 0, 0)), End(w), length=ln,
                                 area=math.pi / 4 * (D**2 - inner**2), **self.hot(T * 0.9))
                    p0 = net.nodes[nod]["pos"]
                    r.path = [p0, [p0[0] + sgn * dx * 0.85 * ln / Lc, p0[1]]]
                    r.outline = D
            node, x = b, x + dx
        if ext_out > 0:
            q = net.pipe(f"muffler{k}_exit", End(node), End(nd), length=ext_out, diameter=l[3], **self.hot(T))
            q.path = [net.nodes[node]["pos"], [x2, l[2]]]
        return [nd, x2, l[2], l[3]]

    def _el_resonator(self, s, l, k, end, T):
        """Helmholtz resonator on a side branch."""
        net = self.net
        V = s.positive("volume", "volume", 1.5e-3)
        d, ln = s.length("neck_diameter", 0.035), s.length("neck_length", 0.05)
        x, yv = l[1], l[2] + 0.30
        vol = net.node(f"resonator{k}", "volume", V=V, T=0.7 * T, pos=[x, yv], size=[0.20, 0.14], hA=2.0, Tw=0.5 * T)
        q = net.pipe(f"resonator{k}_neck", End(l[0], dir=(0, 1, 0)), End(vol), length=ln, diameter=d, **self.hot(T))
        q.path = [[x, l[2]], [x, yv - 0.07]]
        return l

    def _el_quarter(self, s, l, k, end, T):
        net = self.net
        ln, d = s.length("length", 0.5), s.length("diameter", l[3])
        w = net.node(f"quarter{k}_end", "wall")
        q = net.pipe(f"quarter{k}", End(l[0], dir=(0, 1, 0)), End(w), length=ln, diameter=d, **self.hot(T * 0.85))
        q.path = [[l[1], l[2]], [l[1], l[2] + 0.12], [l[1] + span(ln) * 0.8, l[2] + 0.12]]
        return l

    # --- two-stroke ------------------------------------------------------------------------------
    def two_stroke(self):
        """Piston-ported, crankcase-scavenged two-stroke with a reed or open intake."""
        e, net = self.e, self.net
        n = int(e.positive("cylinders", "number", 1))
        bore, stroke = e.length("bore"), e.length("stroke")
        rod = e.length("rod", 2.0 * stroke)
        cr = e.positive("compression_ratio", "number", 14.0)
        pcr = e.positive("crankcase_compression", "number", 1.4)
        order = [int(x) for x in e.list("firing_order", default=list(range(1, n + 1)))]
        phases = firing_phases(order, e.list("firing_intervals", "angle", n, [360.0 / n]), 360.0)
        banks = e.raw("banks", [list(range(1, n + 1))])
        ap = math.pi / 4 * bore**2
        vd = ap * stroke
        ex, tr = e.sub("exhaust_port"), e.sub("transfer_ports")
        epo, we, cde = ex.positive("opens", "angle", 88.0), ex.length("width", 0.68 * bore), ex.positive("cd", "number", 0.75)
        tpo, wt, cdt = tr.positive("opens", "angle", 115.0), tr.length("width", 1.9 * bore), tr.positive("cd", "number", 0.72)
        Lt, Dt = tr.length("duct_length", 0.09), tr.length("duct_diameter", 0.62 * bore)
        ex.done(), tr.done()
        strat = e.get("scavenging", "number", 0.55, 0, 1)  # 0 perfect mixing .. 1 perfect displacement
        th = np.linspace(0, 360, NTAB)
        x = piston_position(th, stroke / 2, rod)

        def port(open_, width, cd):
            x0 = float(piston_position(open_, stroke / 2, rod))
            return cd * width * np.clip(x - x0, 0, stroke - x0)

        tab_e, tab_t = net.table(port(epo, we, cde)), net.table(port(tpo, wt, cdt))
        fcomb, icomb = self.combustion("flame", fueling="premixed")
        fwall = self.walls(470.0, 520.0, 420.0)
        y = {c: (c - 1 - (n - 1) / 2) * 0.55 for c in range(1, n + 1)}
        comb = {"CF_VDISP": vd, "CF_AP": ap, "CF_R": stroke / 2, "CF_L": rod, "CF_VC": vd / (cr - 1), "CF_BORE": bore,
                "CF_PERIOD": 360.0, "CF_AHEAD": 1.1 * ap, "CF_APIST": ap, "CF_COVOL": 8.6e-4, "CF_IVC": 360.0 - epo,
                "CF_EVO": epo, **fwall, **fcomb}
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
        self.cyl = {}
        inlet = net.node("carburettor_air", "atmosphere", mixture=True)
        for c in range(1, n + 1):
            node = net.node(f"cyl{c}", "volume", V=vd, cyl=c, pos=[0.0, y[c]])
            Vcase = vd * pcr / (pcr - 1.0)
            case = net.node(f"crankcase{c}", "volume", V=Vcase, pos=[0.0, y[c] + 0.26], size=[0.20, 0.14], hA=1.5, Tw=350.0, crankcase=True)
            net.cylinders.append({"node": node, "case": case, "f": {**comb, "CF_PHASE": phases[c]}, "i": {"CI_KIND": 0, **icomb}})
            tv = net.valve("table", 1.0, table=tab_t, cyl=c - 1)
            p = net.pipe(f"transfer{c}", End(case, loss=0.3), End(node, valve=tv), length=Lt, diameter=Dt, wall_temperature=370.0, group="intake")
            p.path = curve([-0.10, y[c] + 0.26], [-0.075, y[c] + 0.02], 6)
            box = net.node(f"carb{c}", "volume", V=5e-5, pos=[-0.30 - span(Li), y[c] + 0.26])
            q = net.pipe(f"bell{c}", End(inlet, loss=0.05), End(box, valve=self.throttle_valve(dth)), length=0.06, diameter=[1.2 * Di, dth],
                         wall_temperature=self.T0, group="intake")
            q.path = [[-0.46 - span(Li), y[c] + 0.26], [-0.30 - span(Li), y[c] + 0.26]]
            rv = net.valve("reed", 0.0, frequency=rf, damping=0.12, gain=rl / rp, rest=0.0, xmax=rl, width=rA / rl)
            q = net.pipe(f"intake{c}", End(box, loss=0.02), End(case, valve=rv), length=Li, diameter=[dth, Di], wall_temperature=330.0, group="intake")
            q.path = [[-0.30 - span(Li), y[c] + 0.26], [-0.10, y[c] + 0.26]]
            self.cyl[c] = {"node": node, "y": y[c], "ev": net.valve("table", 1.0, table=tab_e, cyl=c - 1),
                           "de": math.sqrt(4 * float(np.max(port(epo, we, 1.0))) * 0.85 / math.pi)}
        self.strat = strat
        self.vd_total = vd * n
        self.crank(vd * n, stroke, 1.0, 0.004 + 0.03 * vd * n * 1e3, fmep=(0.15e5, 0.004, 5.5e3, 60.0))
        net.meta.update(layout="inline", cylinders=n, firing_order=order, banks=banks, bore=bore, stroke=stroke, rod=rod,
                        compression_ratio=cr, phases=[phases[c] for c in range(1, n + 1)], period=360.0,
                        timing=dict(epo=epo, tpo=tpo), scavenging=strat, premix_node=inlet)
        self.exhaust(banks)
        e.done()

    # --- Wankel ----------------------------------------------------------------------------------
    def rotary(self):
        """Each rotor carries three chambers; every chamber runs a full cycle in 1080 shaft degrees."""
        e, net = self.e, self.net
        n = int(e.positive("rotors", "number", 2))
        ecc, R, b = e.length("eccentricity", 0.015), e.length("radius", 0.105), e.length("width", 0.080)
        vh = e.positive("chamber_volume", "volume", 3 * math.sqrt(3) * ecc * R * b)
        cr = e.positive("compression_ratio", "number", 9.7)
        ip, ep = e.sub("intake_port"), e.sub("exhaust_port")
        ito, itc = 540 - ip.get("opens", "angle", 80.0), 810 + ip.get("closes", "angle", 60.0)
        ai, cdi, ri = ip.positive("area", "area", 13e-4), ip.positive("cd", "number", 0.72), ip.positive("ramp", "angle", 70.0)
        exo, exc = 270 - ep.get("opens", "angle", 75.0), 540 + ep.get("closes", "angle", 55.0)
        ae, cde, re_ = ep.positive("area", "area", 10e-4), ep.positive("cd", "number", 0.70), ep.positive("ramp", "angle", 45.0)
        ip.done(), ep.done()
        fcomb, icomb = self.combustion("wiebe", delay=10.0, duration=85.0)
        fwall = self.walls(470.0, 520.0, 440.0)
        phases0 = {r: a for r, a in enumerate(e.list("rotor_phases", "angle", n, [0.0]) if e.has("rotor_phases")
                                               else [k * 360.0 / n for k in range(n)], 1)}
        th = np.linspace(0, 1080, NTAB)

        def ramped(o, c, ramp, area):
            u = np.clip((th - o) / ramp, 0, 1) * np.clip((c - th) / ramp, 0, 1)
            return area * np.sin(np.pi / 2 * np.clip(u, 0, 1)) ** 1.5

        tab_i, tab_e = net.table(cdi * ramped(ito, itc, ri, ai)), net.table(cde * ramped(exo, exc, re_, ae))
        flank = math.sqrt(3) * R * b
        comb = {"CF_VDISP": vh, "CF_VC": vh / (cr - 1), "CF_BORE": b, "CF_R": ecc, "CF_AP": math.pi * b * b / 2, "CF_PERIOD": 1080.0,
                "CF_AHEAD": 1.1 * flank, "CF_APIST": flank, "CF_COVOL": 8.6e-4, "CF_IVC": itc, "CF_EVO": exo, **fwall, **fcomb}
        y = {r: (r - 1 - (n - 1) / 2) * 0.46 for r in range(1, n + 1)}
        self.cyl = {}
        for r in range(1, n + 1):
            ilinks, elinks = [], []
            for k in range(3):
                c = len(net.cylinders)
                nd = net.node(f"rotor{r}{'abc'[k]}", "volume", V=vh, cyl=c + 1, pos=[0.0, y[r]], rotor=r, face=k)
                net.cylinders.append({"node": nd, "f": {**comb, "CF_PHASE": (phases0[r] + 360.0 * k) % 1080.0},
                                      "i": {"CI_KIND": 1, **icomb}})
                ilinks.append((nd, net.valve("table", self.spread(), table=tab_i, cyl=c)))
                elinks.append((nd, net.valve("table", self.spread(), table=tab_e, cyl=c)))
            # the pipe ends look straight into whichever chambers the rotor currently uncovers
            self.cyl[r] = {"node": ilinks[0][0], "iv": ilinks[0][1], "ilinks": tuple(ilinks[1:]), "y": y[r],
                           "ev": elinks[0][1], "elinks": tuple(elinks[1:]),
                           "di": math.sqrt(4 * ai / math.pi) * 1.02, "de": math.sqrt(4 * ae / math.pi) * 1.02}
        self.vd_total = vh * n
        self.crank(vh * n * 3, 4 * ecc, 3.0, 0.05 + 0.02 * n, fmep=(0.28e5, 0.003, 9.0e3, 40.0))
        order = sorted(phases0, key=lambda r: phases0[r])
        net.meta.update(layout="rotary", cylinders=n, rotors=n, firing_order=order, banks=[list(range(1, n + 1))],
                        eccentricity=ecc, radius=R, width=b, compression_ratio=cr, period=1080.0, displacement=vh * n * 2,
                        phases=[phases0[r] for r in range(1, n + 1)], chamber_volume=vh,
                        timing=dict(ivo=ito, ivc=itc, evo=exo, evc=exc))
        self.intake([list(range(1, n + 1))])
        self.exhaust([list(range(1, n + 1))])
        for r in range(1, n + 1):  # the housing is wider than a cylinder
            for pid in (f"intake{r}", f"trumpet{r}"):
                if any(q.id == pid for q in net.pipes):
                    p = net.get_pipe(pid)
                    p.path = [[q[0] - 0.09, q[1]] for q in p.path]
        e.done()


def build_engine(cfg: Spec) -> Network:
    b = EngineBuilder(cfg)
    net = b.net
    net.flow_noise = 1.0
    if b.type == "two-stroke" or b.fueling == "premixed":
        # carburetted mixture: fuel vapour arrives with the intake air
        node = net.meta.get("premix_node")
        if node is None:
            node = net.node("mixture", "atmosphere", mixture=True)
            for p in net.pipes:
                if p.group == "intake" and p.a.node == "ambient":
                    p.a.node = node
        y2 = 1.0 / (1.0 + b.afr * b.lam)
        net.nodes[node]["Y2"] = y2
        net.meta["premix_node"] = node
        for p in net.pipes:
            if p.group == "intake":
                p.init = {**p.init, "Y2": y2}
        for nd in net.nodes.values():
            if nd.get("crankcase"):
                nd["Y2"] = y2
    return net
