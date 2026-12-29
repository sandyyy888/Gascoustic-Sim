"""Pressure in the exhaust and noise outside for a Suzuki TS125 with three exhausts (see assumptions.md).

python ts125.py OUTPUT.npz        simulates all cases and stores one cycle of each signal and the third octaves
"""
import math
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from gascoustic.config import build_project
from gascoustic.net import layout as L
from gascoustic.session import Session
from gascoustic.studio.sound import CENTRES, third_octaves

PIPES = {"short": [[0, 40], [400, 40]], "long": [[0, 40], [1300, 40]], "chamber": [[0, 40], [360, 40], [830, 100], [930, 100], [1150, 22], [1380, 22]]}
POINTS = {"short": [0.10], "long": [0.10, 0.84, 1.12], "chamber": [0.10, 0.34, 0.87, 1.17]}
CASES = [("short", 4000, 1.0), ("long", 4000, 1.0), ("chamber", 4000, 1.0), ("long", 6000, 0.25), ("long", 6000, 0.15), ("long", 6000, 0.40)]


def raw(pipe, rpm, throttle, **cyl):
    B, S, rod = 56.0, 50.0, 100.0
    area = math.pi / 400 * B * B
    crankcase = area * S / 10 / 0.3 + area * S / 10  # cc with the piston at the top
    return {
        "name": f"TS125 {pipe}", "fuel": "gasoline", "octane": 95,
        "parts": {
            "cyl": {"type": "cylinder", "at": [700, 0], "cycle": "two-stroke", "bore": f"{B} mm", "stroke": f"{S} mm", "rod": f"{rod} mm", "compression_ratio": 10.0, **cyl},
            "plug": {"type": "spark_plug", "at": [700, -80]},
            "ep": {"type": "piston_port", "at": [765, -30], "opens": "98 deg", "width": "21.9 mm", "flip": True},
            "tp": {"type": "piston_port", "at": [635, -10], "role": "transfer", "opens": "116 deg", "width": "53.6 mm", "cd": 0.72},
            "case": {"type": "volume", "at": [520, 120], "volume": f"{crankcase} cc", "cooling": 1.5, "wall_temperature": "350 K"},
            "skirt": {"type": "rotary_valve", "at": [420, 120], "opens": "290 deg", "closes": "430 deg", "area": "5 cm2", "ramp": "50 deg"},
            "carb": {"type": "carburettor", "at": [220, 120], "diameter": "24 mm", "venturi": "24 mm", "richening": 0.0},
            "crank": {"type": "crankshaft", "at": [700, 220], "redline": "9000 rpm"}, "dyno": {"type": "dyno", "at": [860, 220]}},
        "pipes": {
            "transfer": {"from": "case.port:0.2", "to": "tp.port", "length": "60 mm", "diameter": "28 mm", "edges": "rounded", "wall": "fixed", "wall_temperature": "370 K"},
            "intake": {"from": "carb.out", "to": "skirt.in", "length": "100 mm", "diameter": "26 mm", "wall": "fixed", "wall_temperature": "330 K"},
            "mouth": {"from": [100, 120], "to": "carb.in", "length": "50 mm", "diameter": "30 mm", "diameter_end": "24 mm"},
            "exhaust": {"from": "ep.port", "to": [1500, -30], "profile": [[float(x), float(d)] for x, d in PIPES[pipe]]}},
        "links": [["plug.tip", "cyl.head:0.5"], ["ep.cylinder", "cyl.side:0.25"], ["tp.cylinder", "cyl.side2:0.58"], ["cyl.under", "case.port:0.4"], ["skirt.out", "case.port:0.9"],
                  ["cyl.crank", "crank.pins"], ["crank.out", "dyno.shaft"], ["crank.out", "skirt.shaft"]],
        "probes": [{"id": f"p{k}", "pipe": "exhaust", "x": x, "quantity": "pressure"} for k, x in enumerate(POINTS[pipe])] + [{"id": "cyl", "part": "cyl", "quantity": "pressure"}],
        "microphones": [{"id": m, "position": [5 * math.cos(math.pi / 4), 5 * math.sin(math.pi / 4), 0.0], "ground": -0.65} for m in ("exhaust", "all")],
        "run": {"rpm": f"{rpm} rpm", "throttle": throttle}, "simulation": {"engine_noise": 0, "shell_noise": 0}}


def simulate(case, rate=96000.0, seconds=1.5, change=None):
    pipe, rpm, throttle = case
    project = build_project(raw(pipe, rpm, throttle, **(change or {})))
    build = project.microphones

    def microphones(sources):
        mics = build(sources)
        for m in mics:
            if m.id == "exhaust":  # keep only what leaves the exhaust
                m.paths[:] = [p for p in m.paths if sources[p.source]["label"] == "exhaust"]
        return mics

    project.microphones = microphones
    s = Session(project, rate)
    s.sim.set("rpm", rpm, now=True)
    s.sim.model.crank[0, L.X_OMEGA] = rpm * math.pi / 30
    s.warm_up()
    s.run(1.0)
    b = s.run(seconds)
    out = {"rate": s.rate, "angle": b.crank[:, 0], "centres": np.array(CENTRES)}
    for k in range(len(POINTS[pipe])):
        out[f"p{k}"] = s.probe_signal(b, f"p{k}")[0]
    out["cyl"] = s.probe_signal(b, "cyl")[0]
    for i, m in enumerate(s.mics):
        x = b.mics[i]
        out["sound_" + m.id], out["thirds_" + m.id] = x, third_octaves(x, s.rate)
    e = s.engine()
    out.update({k: e[k] for k in ("torque", "bmep", "pmax", "spark", "ve")})
    return out


def main(path):
    with ProcessPoolExecutor(3) as pool:
        found = list(pool.map(simulate, CASES))
    np.savez_compressed(path, **{f"{p}-{r}-{t:g}/{k}": v for (p, r, t), d in zip(CASES, found) for k, v in d.items()})


if __name__ == "__main__":
    main(sys.argv[1])
