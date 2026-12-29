"""Models as text, and the engine wizard."""
from __future__ import annotations

import math

import yaml

from ..units import ConfigError, Spec
from .expand import expand

ORDER = ("name", "description", "ambient", "fuel", "gas", "octane", "variables", "parts", "pipes", "links", "probes", "microphones", "run", "automation", "notes", "score", "simulation", "comments")


def _flow(v):
    s = yaml.safe_dump(v, default_flow_style=True, width=float("inf"), allow_unicode=True, sort_keys=False).strip()
    return s[:-4].strip() if s.endswith("\n...") else s


def to_yaml(raw: dict) -> str:
    """One part, pipe or link per line, so that a person can read and compare files."""
    out = []
    for k in [*(k for k in ORDER if k in raw), *(k for k in raw if k not in ORDER)]:
        v = raw[k]
        if v is None or v == {} or v == [] or v == "":
            continue
        if k == "description":
            words, line = str(v).split(), "  "
            out.append("description: >")
            for w in words:
                if len(line) + len(w) > 100:
                    out.append(line.rstrip())
                    line = "  "
                line += w + " "
            out.append(line.rstrip())
        elif k in ("parts", "pipes", "variables", "notes") and isinstance(v, dict):
            out.append(f"{k}:")
            out += [f"  {_flow(i)}: {_flow(b)}" for i, b in v.items()]
        elif k in ("links", "probes", "microphones", "automation", "comments") and isinstance(v, list):
            out.append(f"{k}:")
            out += [f"  - {_flow(b)}" for b in v]
        else:
            out.append(f"{k}: {_flow(v)}")
    return "\n".join(out) + "\n"


# --- a complete engine from a few numbers --------------------------------------------------------------------
def wizard(spec: dict) -> dict:
    s = Spec(dict(spec), "")
    name = str(s.raw("name", "") or "New engine")
    kind = s.choice("kind", ("four-stroke", "two-stroke", "rotary"), "four-stroke")
    n = int(s.get("cylinders", "number", 4, 1, 16))
    layout, angle = s.choice("layout", ("inline", "v", "flat"), "inline"), s.get("angle", "angle", 90.0)
    bore, stroke = s.length("bore", 0.086 if kind != "two-stroke" else 0.054), s.length("stroke", 0.086 if kind != "two-stroke" else 0.0545)
    boost = s.choice("induction", ("natural", "turbo", "blower"), "natural")
    cr = s.get("compression_ratio", "number", {"four-stroke": 9.3 if boost != "natural" else 10.5, "two-stroke": 13.0, "rotary": 9.5}[kind], 1.6, 40)
    valves = int(s.get("valves", "number", 4, 2, 5))
    fuel = str(s.raw("fuel", "gasoline"))
    exhaust = s.choice("exhaust", ("street", "sport", "open"), "street")
    red = s.positive("redline", "rpm", {"four-stroke": 7000.0, "two-stroke": 11500.0, "rotary": 8500.0}[kind])
    s.used.update(spec)
    s.done()
    diesel = fuel == "diesel"
    vd = math.pi / 4 * bore**2 * stroke
    speed = red * 0.75  # tuned for three quarters of the red line
    mm = lambda x: f"{x * 1e3:.4g} mm"  # noqa: E731
    d1 = math.sqrt(4 * vd * speed / 60 / (75.0 if kind == "four-stroke" else 95.0) / math.pi * 1.9)  # headers: about 75 m/s mean speed while open
    d2, out = d1 * 1.15, d1 * (1.0 if n == 1 else 1.42 if n <= 4 else 1.45)
    primary = min(max(2.6 * 520 / (4 * speed / 60 * 2.2), 0.25), 0.9)
    runner = min(max(0.9 * 345 / (speed / 60 * 9.6), 0.12), 0.45)
    raw = {"name": name, "description": f"Made by the engine wizard: {n} {'rotors' if kind == 'rotary' else 'cylinders'}, {boost if boost != 'natural' else 'naturally aspirated'}, {exhaust} exhaust.", "run": {"rpm": f"{round(speed / 2, -2):g} rpm", "throttle": 1.0}}
    system = {"open": [{"pipe": {"length": "0.5 m", "diameter": mm(out)}}],
              "sport": [{"pipe": {"length": "1.2 m", "diameter": mm(out), "bends": "45 deg"}}, {"muffler": {"type": "absorptive", "length": "450 mm", "shell": mm(out * 2.4), "core": mm(out)}}, {"pipe": {"length": "0.6 m", "diameter": mm(out)}}],
              "street": [{"catalyst": {"length": "100 mm", "diameter": mm(out * 1.9)}}, {"pipe": {"length": "1.2 m", "diameter": mm(out), "bends": "90 deg"}}, {"muffler": {"type": "chamber", "length": "350 mm", "shell": mm(out * 2.8), "chambers": 2, "tube": mm(out * 0.9)}},
                         {"pipe": {"length": "0.4 m", "diameter": mm(out)}}, {"muffler": {"type": "absorptive", "length": "400 mm", "shell": mm(out * 2.4), "core": mm(out)}}, {"pipe": {"length": "0.5 m", "diameter": mm(out)}}]}[exhaust]
    if kind == "rotary":
        raw["engine"] = {"type": "rotary", "rotors": n, "compression_ratio": cr, "redline": f"{red:g} rpm", "intake_port": {"opens": "32 deg", "closes": "50 deg", "area": "11 cm2"}, "exhaust_port": {"opens": "75 deg", "closes": "48 deg", "area": "9 cm2"}}
        raw["exhaust"] = {"headers": {"style": "4-1" if n > 1 else "individual", "primary": {"length": mm(primary), "diameter": "48 mm"}}, "system": system}
    elif kind == "two-stroke":
        L_ = 1.02 * (520 * 180 / 360 / (red / 60) * 0.92) * 0.5 * 1.9  # tuned length: the plugging wave returns as the port closes
        prof = [[0, 0.75], [0.12, 0.78], [0.32, 1.05], [0.52, 1.95], [0.63, 2.35], [0.73, 2.35], [0.97, 0.52], [1.0, 0.52]]
        de = 0.7 * bore
        raw["engine"] = {"type": "two-stroke", "cylinders": n, "bore": mm(bore), "stroke": mm(stroke), "compression_ratio": cr, "redline": f"{red:g} rpm", "octane": 100}
        raw["exhaust"] = {"headers": {"style": "individual", "primary": {"profile": [[mm(x * L_), mm(d * de)] for x, d in prof]}}, "system": [{"pipe": {"length": "250 mm", "diameter": mm(0.5 * de)}}]}
    else:
        ni, ne = {2: (1, 1), 3: (2, 1), 4: (2, 2), 5: (3, 2)}[valves]
        share = {1: 0.46, 2: 0.375, 3: 0.31}
        raw["engine"] = {"type": "four-stroke", "layout": layout, "cylinders": n, "bore": mm(bore), "stroke": mm(stroke), "compression_ratio": cr if not diesel else max(cr, 16.0), "fuel": fuel, "redline": f"{red:g} rpm",
                         "intake_valves": {"count": ni, "diameter": mm(share[ni] * bore), "lift": mm(0.11 * bore)}, "exhaust_valves": {"count": ne, "diameter": mm(share[ne] * 0.86 * bore), "lift": mm(0.105 * bore)},
                         "combustion": {"model": "diesel"} if diesel else {"lambda": 0.9}}
        if layout == "v" and n == 2:
            raw["engine"]["firing_intervals"] = [f"{360 + angle:g} deg", f"{360 - angle:g} deg"]
        raw["intake"] = {"runner": {"length": mm(runner)}}
        raw["exhaust"] = {"headers": {"style": "4-2-1" if n == 4 and layout == "inline" and exhaust == "street" else "4-1", "primary": {"length": mm(primary), "diameter": mm(d1)}, "secondary": {"length": mm(primary * 0.8), "diameter": mm(d2)}}, "system": system}
    m = expand(raw)
    if kind == "four-stroke" and boost != "natural":
        (add_turbo if boost == "turbo" else add_blower)(m, vd * n, red)
    return m


def _first_after(m, port):
    """The link or pipe that starts at a port."""
    for i, ln in enumerate(m["links"]):
        if ln[0] == port:
            return "link", i
    for k, p in m["pipes"].items():
        if p["from"] == port:
            return "pipe", k
    raise ConfigError(f"nothing is attached to {port}")


def _air_side(m):
    """Where the intake air passes: the duct in front of the throttle (or of the plenum)."""
    duct = next((k for k in m["pipes"] if k.startswith("duct")), None)
    if duct is None:
        raise ConfigError("charging needs an intake with a plenum")
    return duct


def _downstream(m, port):
    """Everything behind a port, as names of parts and pipes."""
    parts, pipes = [], []
    while True:
        try:
            kind, i = _first_after(m, port)
        except ConfigError:
            return parts, pipes
        if kind == "link":
            nxt = m["links"][i][1]
        else:
            pipes.append(i)
            nxt = m["pipes"][i]["to"]
        if isinstance(nxt, list) or nxt.split(".")[0] in parts:
            return parts, pipes
        part = nxt.split(".")[0]
        parts.append(part)
        port = f"{part}.{'port' if m['parts'][part]['type'] in ('junction', 'volume', 'open_air') else 'out'}"


def add_turbo(m, displacement, redline):
    """One turbocharger with wastegate and intercooler, sized for the displacement."""
    size = (displacement / 0.002) ** 0.5 * (redline / 7000) ** 0.4
    P, Q, K = m["parts"], m["pipes"], m["links"]
    outs = [f"{k}.out" for k, p in P.items() if p["type"] == "collector" and (k.startswith("collector"))]
    if not outs:
        raise ConfigError("a turbocharger needs an exhaust that comes together in one place")
    rest, tail = _downstream(m, outs[0])
    kind, i = _first_after(m, outs[0])
    vee = len(outs) > 1
    if vee:  # two banks: lead them together first, below the engine
        x, y = P["crank"]["at"][0] - 160, P["crank"]["at"][1] + 330
        P["merge"] = {"type": "collector", "at": [x, y], "merge_angle": "30 deg"}
        for j, e in enumerate(outs):
            if j:
                _drop_line(m, e)
            Q[f"bank{j + 1}"] = {"from": e, "to": f"merge.in:{(j + 1) / (len(outs) + 1):.2f}", "length": "350 mm", "diameter": f"{48 * size:.3g} mm"}
        src = "merge.out"
    else:
        src = outs[0]
        x, y = P[src.split(".")[0]]["at"]
    start = min([P[k]["at"][0] for k in rest] or [x + 260])
    dx, dy = x + (420 if vee else 340) - start, (y - P[rest[0]]["at"][1]) if rest else 0
    for k in rest:  # make room
        P[k]["at"] = [int(P[k]["at"][0] + dx), int(P[k]["at"][1] + dy)]
    for k in tail:
        for e in ("from", "to"):
            if isinstance(Q[k][e], list):
                Q[k][e] = [int(Q[k][e][0] + dx), int(Q[k][e][1] + dy)]
    P["turbine"] = {"type": "turbine", "at": [int(x + 160), int(y)], "wheel": f"{54 * size:.3g} mm", "throat": f"{5.2 * size**2:.3g} cm2"}
    P["compressor"] = {"type": "compressor", "at": [int(x + 160), int(y + 260)], "wheel": f"{60 * size:.3g} mm", "inducer": f"{45 * size:.3g} mm", "flip": True}
    P["wastegate"] = {"type": "relief_valve", "at": [int(x + 160), int(y - 130)], "diameter": f"{29 * size:.3g} mm", "opens_at": "0.6 bar", "full_at": "0.9 bar"}
    if kind == "link":
        K[next(j for j, ln in enumerate(K) if ln[0] == outs[0])][0] = "turbine.out"
    else:
        Q[i]["from"] = "turbine.out"
    K += [[src, "turbine.in"], ["wastegate.in", "turbine.in"], ["wastegate.out", "turbine.out"], ["compressor.shaft", "turbine.shaft"]]
    _through_cooler(m, "compressor", size)
    K.append(["wastegate.sense", "charge_hot@50%"])


def _drop_line(m, start):
    """Remove the exhaust line that begins at a port."""
    port = start
    while port:
        kind, i = _first_after(m, port)
        if kind == "link":
            nxt = m["links"].pop(i)[1]
        else:
            nxt = m["pipes"].pop(i)["to"]
        if isinstance(nxt, list):
            return
        part = nxt.split(".")[0]
        t = m["parts"].pop(part)["type"]
        port = f"{part}.{'port' if t == 'junction' else 'out'}"


def _through_cooler(m, machine, size):
    """Lead the intake duct through the machine and an intercooler; the air filter moves to the machine."""
    P, Q, K = m["parts"], m["pipes"], m["links"]
    duct = _air_side(m)
    p = Q.pop(duct)
    d = p.get("diameter", "60 mm")
    x0, y0 = P[machine]["at"]
    inlet = "in"
    if isinstance(p["from"], list):
        P["filter"] = {"type": "air_filter", "at": [x0 + 260, y0 + 90], "flip": True}
        Q["suction"] = {"from": "filter.out", "to": f"{machine}.{inlet}", "length": "300 mm", "diameter": d}
    else:
        box = p["from"].split(".")[0]
        P[box]["at"] = [x0 + 320, y0 + 60]
        Q["suction"] = {"from": f"{box}.port:{360 / 440:.4f}", "to": f"{machine}.{inlet}", "length": "400 mm", "diameter": d}
        for k, q in Q.items():
            if q["to"] and not isinstance(q["to"], list) and q["to"].startswith(f"{box}.") and isinstance(q["from"], list):
                q["from"], q["to"] = [x0 + 560, y0 + 60], f"{box}.port:{160 / 440:.4f}"
    throttle = P[p["to"].split(".")[0]]["at"]
    left = min(q["at"][0] for q in P.values()) - 160
    P["intercooler"] = {"type": "cooler", "at": [int(left), int((throttle[1] + y0) / 2)], "tubes": max(int(300 * size**2), 50), "turn": 270}
    Q["charge_hot"] = {"from": f"{machine}.out", "to": "intercooler.in", "length": "500 mm", "diameter": f"{50 * size:.3g} mm"}
    Q[duct] = {"from": "intercooler.out", "to": p["to"], "length": "500 mm", "diameter": d}


def add_blower(m, displacement, redline):
    """A Roots blower on a belt, with an intercooler."""
    P, K = m["parts"], m["links"]
    x, y = P["crank"]["at"]
    P["belt"] = {"type": "gear", "at": [x - 260, y], "ratio": 2.0, "flip": True}
    P["blower"] = {"type": "blower", "at": [x - 420, y + 40], "displacement": f"{0.45 * displacement * 1e3:.3g} L", "flip": True}
    K += [["belt.a", "crank.front"], ["belt.b", "blower.shaft"]]
    _through_cooler(m, "blower", (displacement / 0.002) ** 0.5)
