"""Waves in the pipes and noise over engine speed: wave diagrams, order analysis, silencers.

    chain = way_out(net, "exhaust1")                      # pipes from a port to the open end
    w = wave_diagram(record_cycle(session), chain)        # pressure over crank angle and distance
    s = speed_scan(raw, range(1000, 7001, 250))           # spectra, orders and levels over engine speed
    t = transmission_loss(raw, "exhaust1", "tail")        # what a silencer keeps back, instantly
    i = insertion_loss(raw, "muffler")                    # what it really does on the running engine
"""
from __future__ import annotations

import copy
import math

import numpy as np

from ..net import layout as L
from ..net.linear import LinearResponse
from ..units import ConfigError
from . import settings
from .evaluate import RATE, Cycle, build_project, chamber, chambers, evaluate, parallel, simulate, verify
from .sound import CENTRES, orders, spectrum_db, third_octaves


# --- the way through the pipes --------------------------------------------------------------------------------
def way_out(net, start) -> list[str]:
    """Pipes from `start` (a pipe, or a cylinder) to the nearest opening into the air, shortest way first."""
    pipes = {p.id: p for p in net.pipes}
    open_air = {n for n, d in net.nodes.items() if d["kind"] == L.N_ATMOSPHERE}
    if start in net.nodes:
        first = [p.id for p in net.pipes if p.a.node == start] or [p.id for p in net.pipes if start in (p.a.node, p.b.node)]
        if not first:
            raise ConfigError(f"no pipe starts at '{start}'")
        start = first[0]
    if start not in pipes:
        raise ConfigError(f"there is no pipe '{start}' (pipes: {', '.join(pipes)})")
    p = pipes[start]
    queue, seen = [([start], p.b.node)], {start}
    if p.a.node in open_air and p.b.node not in open_air:
        queue = [([start], p.a.node)]
    dead = []
    while queue:
        way, node = queue.pop(0)
        if node in open_air:
            return way
        nxt = [q for q in net.pipes if q.id not in seen and node in (q.a.node, q.b.node) and net.nodes[node].get("cyl") is None]
        for q in nxt:
            seen.add(q.id)
            queue.append((way + [q.id], q.b.node if q.a.node == node else q.a.node))
        if not nxt:
            dead.append(way)
    return max(dead, key=len, default=[start])


def wave_diagram(cyc: Cycle, chain, nx=240, nt=360, quantity="p") -> dict:
    """A quantity along a chain of pipes (distance) over one cycle (crank angle, or time in ms for an
    instrument), as a table [time, distance]. Bright diagonal stripes are waves; their slope is their speed."""
    s, engine = cyc.session, bool(len(cyc.session.sim.model.cyl_i))
    P = s.net.meta["period"] if engine else 0
    n = len(cyc.block.t)
    if engine:
        per = int(round(n * P / max(cyc.angle[-1] - cyc.angle[0], 1e-9)))
        rows = np.unique(np.linspace(0, min(per, n) - 1, min(nt, per)).astype(int))
        phase = chamber(s, chambers(s)[0])["phase"]
        t = (cyc.angle[rows] - phase) % P
        o = np.argsort(t)
        rows, t = rows[o], t[o]
    else:
        rows = np.unique(np.linspace(0, n - 1, min(nt, n)).astype(int))
        t = 1e3 * (cyc.block.t[rows] - cyc.block.t[0])
    x, cols, marks, at, last = [], [], [], 0.0, None
    for id in chain:
        q, f = s.net.get_pipe(id), cyc.pipe(id)
        back = last is not None and q.a.node != last  # drawn from b to a
        xs, v = f["x"], f[quantity][rows]
        if back:
            xs, v = f["length"] - xs[::-1], v[:, ::-1]
        x.append(at + xs)
        cols.append(v)
        marks.append({"pipe": id, "from": at, "to": at + f["length"]})
        at += f["length"]
        last = q.a.node if back else q.b.node
    x, z = np.concatenate(x), np.concatenate(cols, 1)
    grid = np.linspace(0, at, min(nx, 4 * len(x)))
    return {"x": grid, "t": t, "z": np.array([np.interp(grid, x, row) for row in z]), "pipes": marks, "quantity": quantity,
            "unit": {"p": "Pa", "T": "K", "u": "m/s", "burned": ""}[quantity], "period": P}


# --- over engine speed ------------------------------------------------------------------------------------------
BINS = np.geomspace(20, 10000, 221)


def speed_scan(raw, speeds, mic="", overrides=None, point=None, rate=RATE, top_order=12.0, seconds=0.35, n=None, cancel=None, progress=None) -> dict:
    """Steady running at each speed: narrow-band spectra (for a waterfall or Campbell diagram), levels of
    the engine orders, third octaves, dB(A) and loudness at a microphone."""
    from .sound import loudness

    speeds = [float(v) for v in speeds]
    verify(raw, overrides, {**(point or {}), "rpm": speeds[0]})

    def one(rpm):
        r = simulate(raw, overrides, {**(point or {}), "rpm": rpm}, (), rate, 4, seconds, cancel=cancel)
        x = r.sound(mic)
        f, db = spectrum_db(x, r.rate, BINS)
        o, od = orders(x, r.rate, r.rpm, top_order)
        t = third_octaves(x, r.rate)
        return {"rpm": rpm, "spectrum": db, "orders": od, "thirds": t, "dba": r.value(f"dba@{mic}" if mic else "dba"), "spl": r.value(f"spl@{mic}" if mic else "spl"),
                "sone": loudness(x, r.rate)[0], "torque": r.figures["torque"], "power": r.figures["power"]}

    rows = [None] * len(speeds)
    for i, r in parallel(one, speeds, n, cancel):
        if isinstance(r, Exception):
            raise r
        rows[i] = r
        if progress:
            progress(sum(q is not None for q in rows), len(rows), r)
    return {"rpm": np.array(speeds), "f": np.sqrt(BINS[1:] * BINS[:-1]), "order": np.arange(0.5, top_order + 1e-9, 0.5), "bands": CENTRES,
            **{k: np.array([r[k] for r in rows]) for k in ("spectrum", "orders", "thirds", "dba", "spl", "sone", "torque", "power")}}


# --- silencers ----------------------------------------------------------------------------------------------------
def gas_state(session, seconds=0.1) -> tuple[dict, dict]:
    """(mean temperature, mean velocity) of the gas in every pipe of a running simulation."""
    T, u, k = {}, {}, 8
    for _ in range(k):
        session.run(seconds / k)
        for p in session.net.pipes:
            s = session.sim.pipe_state(p.id)
            T[p.id] = T.get(p.id, 0.0) + float(s["T"].mean()) / k
            u[p.id] = u.get(p.id, 0.0) + float(s["u"].mean()) / k
    return T, u


def silencer_ends(net) -> tuple[str, str]:
    """The stretch of an exhaust that a user usually means by "the silencer": from the last place where
    pipes merge to the tailpipe."""
    names = [n for n, d in net.nodes.items() if d.get("cyl") is not None]
    outs = [p.id for p in net.pipes if p.a.node in names]
    if not outs:
        ways = [way_out(net, net.pipes[0].id)]
    else:
        ways = [way_out(net, o) for o in outs]
    common = [p for p in ways[0] if all(p in w for w in ways)] if len(ways) > 1 else ways[0]
    if len(common) < 3:
        common = ways[0]
    first = common[0] if len(ways) == 1 else ways[0][max(ways[0].index(common[0]) - 1, 0)]
    if len(ways) > 1 and sum(net.get_pipe(first).b.node in (q.a.node, q.b.node) for q in net.pipes) > 2:
        first = common[0]  # several pipes meet there: start behind the junction
    return first, common[-1]


def transmission_loss(raw, inlet="", outlet="", f=None, overrides=None, running=None, temperature=None) -> dict:
    """What reaches `outlet` of the sound that enters through `inlet`, both with echo-free ends, over
    frequency. running={"rpm": 4000}: with the gas temperatures and flow of the running engine;
    temperature: one temperature in K for all pipes; otherwise the temperatures the description starts with."""
    desc = {k: v for k, v in (overrides or {}).items() if any(c in k for c in ".[")}
    net = build_project(settings.changed(raw, desc) if desc else copy.deepcopy(raw)).net
    if net is None:
        raise ConfigError("this tool works on engines and pipe networks, not on 2D fields")
    if not inlet or not outlet:
        a, b = silencer_ends(net)
        inlet, outlet = inlet or a, outlet or b
    known = [p.id for p in net.pipes]
    for q in (inlet, outlet):
        if q not in known:
            raise ConfigError(f"there is no pipe '{q}' (pipes: {', '.join(known)})")
    if inlet == outlet:
        raise ConfigError("choose two different pipes, one in front of the silencer and one behind it")
    f = np.geomspace(20, 5000, 500) if f is None else np.asarray(f, float)
    T, u = {}, {}
    if running is not None:
        T, u = gas_state(simulate(raw, overrides, running, cycles=1).session)
    elif temperature:
        T = dict.fromkeys(known, float(temperature))
    area = {p.id: float(p.diameter(p.length / 2)) for p in net.pipes}
    widest = max((area[q] for q in way_out(net, inlet)), default=0.05)
    shells = [area[d["b"]] ** 2 + area[d["a"]] ** 2 for d in net.perforations]
    widest = max([widest, *(math.sqrt(v) for v in shells)])
    c = max(float(net.fluid.sound_speed(T.get(p.id, 293.0 if not p.init.get("T") else float(np.mean(p.init["T"])) if not isinstance(p.init["T"], list) else 800.0), 0.0, 0.0)) for p in net.pipes)
    return {"f": f, "tl": LinearResponse(net, T, None, u).transmission_loss(f, inlet, outlet), "inlet": inlet, "outlet": outlet, "limit": 0.586 * c / widest}


def silencers(raw) -> dict:
    """Parts that could be left out of a model: {id: type}, everything with one way in and one way out."""
    from ..parts.library import TYPES

    out = {}
    for id, p in (raw.get("parts") or {}).items():
        t = TYPES.get(p.get("type")) if isinstance(p, dict) else None
        if t and t.id in ("absorber", "chamber_muffler", "box_muffler", "catalyst", "filter_dpf", "resonator", "quarter_wave", "air_filter", "orifice", "flap"):
            out[id] = t.id
    return out


def _part_left_out(raw, element) -> dict:
    out, have = copy.deepcopy(raw), silencers(raw)
    hits = [k for k, t in have.items() if element in (k, t)] or [k for k, t in have.items() if element == "muffler" and "muffler" in t or element == "muffler" and t == "absorber"]
    if not hits:
        raise ConfigError(f"there is no part '{element}' that could be left out (there is: {', '.join(have) or 'none'})")
    for id in hits:
        p = out["parts"].pop(id)
        x, y = p.get("at", [0, 0])
        first = {"in": f"{id}_in.port", "out": f"{id}_out.port"}
        swap = lambda r: first.get(r.split(".", 1)[1].split(":")[0], r) if isinstance(r, str) and r.split(".")[0] == id and "." in r else r  # noqa: B023,E731
        out["parts"] |= {f"{id}_in": {"type": "junction", "at": [x - 60, y]}, f"{id}_out": {"type": "junction", "at": [x + 60, y]}}
        for q in out["pipes"].values():
            q["from"], q["to"] = swap(q["from"]), swap(q["to"])
        out["links"] = [[swap(a) for a in ln] for ln in out.get("links") or []]
        d = p.get("core") or p.get("tube") or next((q.get("diameter") for q in out["pipes"].values() if first["out"] == q["from"] and q.get("diameter")), None) or next((q.get("diameter") for q in out["pipes"].values() if first["in"] == q["to"]), None)
        short = have[id] in ("resonator", "quarter_wave", "orifice", "flap")
        out["pipes"][id] = {"from": first["in"], "to": first["out"], "length": "40 mm" if short else p.get("length", "450 mm"), "diameter": d or "50 mm"}
    return out


def without(raw, element) -> dict:
    """The same engine with one element of the exhaust replaced by plain pipe of the same length."""
    if "engine" not in raw and raw.get("parts"):
        return _part_left_out(raw, element)
    out = copy.deepcopy(raw)
    items = settings.get(out, "exhaust.system")
    if not isinstance(items, list):
        raise ConfigError("this description has no exhaust.system list; compare two descriptions instead")
    hits = [i for i, it in enumerate(items) if isinstance(it, dict) and (next(iter(it)) == element or str(i) == str(element))]
    if not hits:
        raise ConfigError(f"exhaust.system has no '{element}' (it has: {', '.join(next(iter(i)) for i in items if isinstance(i, dict))})")
    bore = next((next(iter(i.values())).get("diameter") for i in items if "pipe" in i and isinstance(i["pipe"], dict) and i["pipe"].get("diameter")), None)
    for i in hits:
        s = next(iter(items[i].values())) or {}
        d = s.get("core") or s.get("tube") or bore
        items[i] = {"pipe": {"length": s.get("length", "450 mm"), **({"diameter": d if not isinstance(d, list) else d[-1]} if d else {})}}
    return out


def insertion_loss(raw, element="muffler", speeds=(3000.0,), mic="", overrides=None, point=None, rate=32000.0, n=None, cancel=None) -> dict:
    """Noise with an element of the exhaust against the same engine with plain pipe in its place: what
    the element really does at the microphone, with flow, heat and reflections included."""
    other = without(raw, element)
    jobs = [(d, float(v)) for v in speeds for d in (raw, other)]
    got = [None] * len(jobs)

    def one(j):
        r = simulate(j[0], overrides, {**(point or {}), "rpm": j[1]}, (), rate, 4, 0.4, cancel=cancel)
        x = r.sound(mic)
        return {"thirds": third_octaves(x, r.rate), "orders": orders(x, r.rate, r.rpm, 12.0)[1], "dba": r.value(f"dba@{mic}" if mic else "dba"), "torque": r.figures.get("torque", math.nan)}

    for i, r in parallel(one, jobs, n, cancel):
        if isinstance(r, Exception):
            raise r
        got[i] = r
    a, b = got[::2], got[1::2]
    return {"rpm": np.array(speeds, float), "bands": CENTRES, "order": np.arange(0.5, 12.01, 0.5),
            **{k: {"with": np.array([q[k] for q in a]), "without": np.array([q[k] for q in b])} for k in ("thirds", "orders", "dba", "torque")}}


# --- performance maps -----------------------------------------------------------------------------------------------
def performance_map(raw, speeds, loads=(0.15, 0.25, 0.35, 0.5, 0.7, 1.0), overrides=None, point=None, outputs=("bsfc", "ve", "dba"), rate=20000.0, n=None, cancel=None, progress=None) -> dict:
    """Part-load map: every speed at several throttle positions. Values are given over speed and mean
    effective pressure, on the points that were run (`rpm`, `bmep`) and on a regular grid for contour lines.
    Values are only meaningful inside `region`, between the lightest and the full load that were run."""
    speeds, loads = [float(v) for v in speeds], [float(v) for v in loads]
    want = ["bmep", "torque", "power", *outputs]
    jobs = [(r, t) for r in speeds for t in loads]
    verify(raw, overrides, {**(point or {}), "rpm": speeds[0], "throttle": loads[0]})
    Z = {k: np.full((len(speeds), len(loads)), math.nan) for k in want}
    done = 0
    for i, r in parallel(lambda j: evaluate(raw, overrides, {**(point or {}), "rpm": j[0], "throttle": j[1]}, want, rate, cancel=cancel), jobs, n, cancel):
        done += 1
        if not isinstance(r, Exception):  # an engine that does not run at one point leaves a hole in the map
            for k in want:
                Z[k][i // len(loads), i % len(loads)] = r[k]
        if progress:
            progress(done, len(jobs), r)
    y = np.linspace(0, np.nanmax(Z["bmep"]), 41)
    grid = {}
    for k in want[1:]:
        G = np.full((len(speeds), len(y)), math.nan)
        for i in range(len(speeds)):
            b, v = Z["bmep"][i], Z[k][i]
            g = np.isfinite(b) & np.isfinite(v)
            if g.sum() > 1:
                o = np.argsort(b[g])
                G[i] = np.interp(y, b[g][o], v[g][o])
        grid[k] = G
    region = {"x": np.array(speeds), "top": np.nanmax(Z["bmep"], 1), "bottom": np.maximum(np.nanmin(np.where(np.isfinite(Z["bsfc"]) if "bsfc" in Z else np.isfinite(Z["bmep"]), Z["bmep"], np.inf), 1), 0.0)}
    return {"rpm": np.array(speeds), "throttle": np.array(loads), "points": Z, "bmep": y, "grid": grid, "region": region}


def contours(x, y, Z, levels) -> list:
    """Contour lines of a table Z[len(x), len(y)]: [(level, [polyline [[x, y], ...], ...]), ...]. Cells with
    missing corners are left out."""
    out = []
    for lv in levels:
        seg = []
        for i in range(len(x) - 1):
            for j in range(len(y) - 1):
                q = [(x[i], y[j], Z[i, j]), (x[i + 1], y[j], Z[i + 1, j]), (x[i + 1], y[j + 1], Z[i + 1, j + 1]), (x[i], y[j + 1], Z[i, j + 1])]
                if not all(math.isfinite(c[2]) for c in q):
                    continue
                hit = []
                for (xa, ya, za), (xb, yb, zb) in zip(q, q[1:] + q[:1]):
                    if (za < lv) != (zb < lv):
                        t = (lv - za) / (zb - za)
                        hit.append((round(xa + t * (xb - xa), 6), round(ya + t * (yb - ya), 6)))
                if len(hit) == 4 and (sum(c[2] for c in q) / 4 < lv) == (q[0][2] < lv):  # saddle
                    hit = [hit[1], hit[2], hit[3], hit[0]]
                seg += [hit[k:k + 2] for k in range(0, len(hit) - 1, 2)]
        lines = []
        while seg:  # join the pieces
            a = seg.pop()
            grow = True
            while grow:
                grow = False
                for s in seg:
                    for end, join in ((a[-1], 1), (a[0], 0)):
                        if end in s:
                            o = s[1] if s[0] == end else s[0]
                            a = a + [o] if join else [o] + a
                            seg.remove(s)
                            grow = True
                            break
                    if grow:
                        break
            lines.append([list(p) for p in a])
        if lines:
            out.append((float(lv), lines))
    return out
