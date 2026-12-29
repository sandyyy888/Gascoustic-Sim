"""Run all blind models: python run.py part i n   (worker i of n, writes parts/i.csv); python run.py join."""
import csv
import glob
import math
import os
import sys

from gascoustic.config import build_project
from gascoustic.net import layout as L
from gascoustic.session import Session
from models import cases, raw_for

HERE = os.path.dirname(os.path.abspath(__file__))
COLS = ["engine", "variant", "rpm", "torque_Nm", "ve", "bmep_bar", "pmax_bar", "knock_index", "lambda", "spark_deg", "fmep_bar"]
CYL = ["engine", "variant", "rpm", *[f"imep{c}_bar" for c in range(1, 5)], *[f"ve{c}" for c in range(1, 5)]]
CHK = ["engine", "variant", "rpm", "rpm_run", "p_box_kPa_gauge", "T_box_C", "misfires", "T_head_drift_K", "T_exhaust_wall_drift_K", "plenum_kPa_abs_at_one_crank_angle"]


def simulate(engine, variant, rpm, cycles=12):
    s = Session(build_project(raw_for(engine, variant, rpm)), 32000.0)
    m, cycle = s.sim.model, 120.0 / rpm
    s.sim.set("rpm", rpm, now=True)
    m.crank[0, L.X_OMEGA] = rpm * math.pi / 30
    s.warm_up()
    s.run(max(2.0, 12 * cycle))
    pipe = next(p for p in s.net.pipes if p.id == "exhaust1")
    wall = lambda: float(m.G[L.G_TW, pipe.start:pipe.start + pipe.n].mean())  # noqa: E731
    head0, wall0 = float(m.cyl_f[:, L.CF_THEAD].mean()), wall()
    eng, imep, ve, plenum = [], [], [], []
    for _ in range(cycles):
        s.run(cycle)
        eng.append(s.engine())
        imep.append(m.cyl_f[:, L.CF_IMEP].copy())
        ve.append(m.cyl_f[:, L.CF_VE].copy())
        plenum.append(s.sim.node_state("plenum")["p"])
    a = {k: sum(e[k] for e in eng) / cycles for k in ("rpm", "torque", "ve", "bmep", "pmax", "knock", "lambda", "spark", "fmep")}
    key = [engine, variant, rpm]
    box = s.sim.node_state("box1")
    return (key + [round(a["torque"], 2), round(a["ve"], 4), round(a["bmep"] / 1e5, 3), round(a["pmax"] / 1e5, 2), round(a["knock"], 3), round(a["lambda"], 3), round(a["spark"], 2), round(a["fmep"] / 1e5, 3)],
            key + [round(float(x), 3) for x in sum(imep) / cycles / 1e5] + [round(float(x), 4) for x in sum(ve) / cycles],
            key + [round(a["rpm"], 1), round((box["p"] - 101300) / 1e3, 3), round(box["T"] - 273.15, 1), sum(e["misfires"] for e in eng),
                   round(float(m.cyl_f[:, L.CF_THEAD].mean()) - head0, 2), round(wall() - wall0, 2), round(sum(plenum) / cycles / 1e3, 2)])


FILES = (("results", COLS), ("results_cylinders", CYL), ("checks", CHK))
if __name__ == "__main__":
    os.makedirs(f"{HERE}/parts", exist_ok=True)
    todo = list(cases())
    if sys.argv[1] == "join":
        for name, cols in FILES:
            rows = {}
            for f in sorted(glob.glob(f"{HERE}/parts/{name}_[0-9].csv")):
                rows |= {tuple(r[:3]): r for r in csv.reader(open(f))}
            with open(f"{HERE}/{name}.csv", "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(cols)
                w.writerows(rows[tuple(map(str, c))] for c in todo)
        print(len(todo), "cases joined")
    else:
        i, n = int(sys.argv[2]), int(sys.argv[3])
        done = [open(f"{HERE}/parts/{name}_{i}.csv", "a", newline="") for name, _ in FILES]
        seen = {tuple(r[:3]) for r in csv.reader(open(f"{HERE}/parts/results_{i}.csv"))}
        for c in todo[i::n]:
            if tuple(map(str, c)) in seen:
                continue
            for f, row in zip(done, simulate(*c)):
                csv.writer(f).writerow(row)
                f.flush()
            print(*c, "ok", flush=True)
