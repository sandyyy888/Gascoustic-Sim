"""Ready-made groups of parts that are dropped together.

Cut out of complete engines that the program makes itself, so they are connected and sized the same way.
"""
from __future__ import annotations

import copy
from functools import lru_cache


def cut(raw, parts, pipes=(), at=None):
    """The named parts and pipes of a model; pipe ends that lead elsewhere become free ends."""
    from .model import Model

    m = Model(copy.deepcopy(raw))
    out = {"parts": {k: copy.deepcopy(raw["parts"][k]) for k in parts}, "pipes": {}, "links": []}
    for k in pipes:
        q = copy.deepcopy(raw["pipes"][k])
        for e in ("from", "to"):
            if isinstance(q[e], str) and "@" not in q[e] and q[e].split(".")[0] not in out["parts"]:
                p, _, port = q[e].partition(".")
                port, _, s = port.partition(":")
                x, y = m.parts[p].point(port, float(s or 0.5))
                q[e] = [round(x), round(y)]
        out["pipes"][k] = q
    mine = {*out["parts"], *out["pipes"]}
    name = lambda r: r.split("@")[0].split(".")[0]  # noqa: E731
    out["links"] = [list(ln) for ln in raw["links"] if all(isinstance(r, str) and name(r) in mine for r in ln)]
    return out


@lru_cache(maxsize=1)
def assemblies() -> list:
    from .text import wizard

    one = wizard({"cylinders": 1, "exhaust": "open"})
    two = wizard({"kind": "two-stroke", "cylinders": 1})
    turbo = wizard({"cylinders": 4, "induction": "turbo", "exhaust": "street"})
    blown = wizard({"cylinders": 4, "induction": "blower", "exhaust": "sport"})
    car = {"parts": {"egr_flap": {"type": "flap", "at": [0, 0], "diameter": "22 mm", "open": 0.2, "label": "EGR valve"}, "egr_cooler": {"type": "cooler", "at": [180, 0], "tubes": 40}},
           "pipes": {"egr_in": {"from": [-160, 0], "to": "egr_flap.in", "length": "300 mm", "diameter": "24 mm"}, "egr_mid": {"from": "egr_flap.out", "to": "egr_cooler.in", "length": "150 mm", "diameter": "24 mm"},
                     "egr_out": {"from": "egr_cooler.out", "to": [380, 0], "length": "300 mm", "diameter": "24 mm"}}, "links": []}
    loop = {"parts": {"sense": {"type": "sensor", "at": [0, 0], "quantity": "pressure"}, "target": {"type": "knob", "at": [0, 90], "name": "Wanted pressure", "lo": 1e5, "hi": 3e5, "value": 1.5e5, "unit": "Pa"}, "control": {"type": "pid", "at": [140, 40], "kp": 1e-5, "ki": 2e-5}},
            "pipes": {}, "links": [["sense.out", "control.measured"], ["target.out", "control.target"]]}
    street = [k for k, p in turbo["parts"].items() if p["type"] in ("catalyst", "chamber_muffler", "absorber")]
    lines = [k for k, q in turbo["pipes"].items() if any(isinstance(q[e], str) and q[e].split(".")[0] in street for e in ("from", "to"))]
    return [
        {"title": "Four-stroke cylinder", "category": "ready", "summary": "Cylinder with two valve sets, plug and injector, intake and exhaust pipe. Link its rod to a crankshaft.",
         "keywords": "head valves ready", "model": cut(one, ["cyl1", "iv1", "ev1", "plug1", "inj1"], ["intake1", "exhaust1"])},
        {"title": "Two-stroke cylinder", "category": "ready", "summary": "Cylinder with ports, crankcase, reed valve, carburettor and expansion chamber.", "keywords": "ready ring ding",
         "model": cut(two, [k for k, p in two["parts"].items() if p["type"] not in ("crankshaft", "dyno")], list(two["pipes"]))},
        {"title": "Turbocharger", "category": "ready", "summary": "Compressor and turbine on one shaft, with a wastegate. Lead the exhaust into the turbine and the charge air to the wastegate's sensor.", "keywords": "turbo ready boost",
         "model": cut(turbo, ["turbine", "compressor", "wastegate"])},
        {"title": "Supercharger with belt", "category": "ready", "summary": "Roots blower and belt drive. Link the belt to the front of the crankshaft.", "keywords": "blower ready boost", "model": cut(blown, ["blower", "belt"])},
        {"title": "Street exhaust", "category": "ready", "summary": "Catalyst, chamber muffler and absorption muffler in a row.", "keywords": "silencer ready quiet", "model": cut(turbo, street, lines)},
        {"title": "Exhaust gas recirculation", "category": "ready", "summary": "Valve and cooler that lead a little exhaust back to the intake. Connect one end to the exhaust and the other to the plenum.", "keywords": "egr ready", "model": car},
        {"title": "Pressure control", "category": "ready", "summary": "A sensor, a knob for the wanted value and a controller. Put the sensor on a pipe and lead the output to a flap or a turbine's vanes.", "keywords": "pid loop ready boost control", "model": loop},
    ]
