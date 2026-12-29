"""Second step, after the measured curves were seen: the only change is the throttle, set so that the cylinder pressure when the exhaust opens equals the measured one.

python compare.py PREDICTION.npz > comparison.txt
"""
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from ts125 import CASES, POINTS, simulate

OPENING = {"short": 290.0, "long": 350.0, "chamber": 300.0}  # kPa, figures 7, 9 and 12
# measured at 4000 rpm: (highest, lowest) pressure in kPa at each point; times in ms after the port opens of the first peak at each point
PRESSURE = {"short": [(117, 86)], "long": [(116.5, 75.5), (115, 89), (109, 97)], "chamber": [(113, 89), (114.5, 90), (108, 95), (114, 91)]}
FIRST = {"short": [0.9], "long": [0.7, 2.0, 2.6], "chamber": [0.9, 1.2, 2.9, 2.6]}
PEAK = {"short": 12.0, "chamber": 6.0}  # Pa at 5 m


def cycles(r, name):
    a = (r["angle"] - 98.0) % 360
    cut = np.flatnonzero(np.diff(a) < -180) + 1
    grid = np.linspace(0, 359, 720)
    return np.array([np.interp(grid, a[i:j], r[name][i:j]) for i, j in zip(cut[:-1], cut[1:])])


def opening(r):
    return float(np.mean(cycles(r, "cyl")[:, 0])) / 1e3


def matched(pipe):
    lo, hi = 0.05, 0.5
    for _ in range(7):
        mid = (lo + hi) / 2
        p = opening(simulate((pipe, 4000, mid), 48000.0, 0.8))
        lo, hi = (mid, hi) if p < OPENING[pipe] else (lo, mid)
    return mid, simulate((pipe, 4000, mid))


def level(x):
    return 20 * np.log10(np.std(x) / 2e-5)


def show(title, pipe, r, measured):
    print(f"\n{title}: cylinder at opening {opening(r):.0f} kPa (measured {OPENING[pipe]:.0f}), torque {float(r['torque']):.1f} Nm")
    for k, x in enumerate(POINTS[pipe]):
        c = cycles(r, f"p{k}") / 1e3
        mean = c.mean(0)
        late = 360 * 4000 / 60 * 1e-3  # degrees per ms
        first = int(np.argmax(mean[: int((x / 500 * 1e3 + 1.6) * late * 2)])) / 2 / late
        hi, lo = PRESSURE[pipe][k]
        print(f"  {x:.2f} m: highest {c.max(1).mean():.0f} (measured {hi:g}), lowest {c.min(1).mean():.0f} ({lo:g}) kPa; first peak after {first:.1f} ms ({FIRST[pipe][k]:g})")
    if pipe in PEAK:
        s = cycles(r, "sound_exhaust")
        i = [list(np.round(r["centres"])).index(round(f)) for f in measured["Hz"]]
        d = r["thirds_exhaust"][i] - measured[pipe]
        print(f"  sound: peak {s.max(1).mean():.1f} Pa ({PEAK[pipe]:g}); overall {level(r['sound_exhaust']):.1f} dB ({measured['total'][pipe]})")
        print("  third octaves, simulated minus measured: " + " ".join(f"{int(f)}:{v:+.0f}" for f, v in zip(measured["Hz"], d)))
        busy = measured[pipe] > measured[pipe].max() - 15
        print(f"  bands within 15 dB of the loudest: mean {d[busy].mean():+.1f} dB, typical deviation {np.sqrt(np.mean(d[busy] ** 2)):.1f} dB")


if __name__ == "__main__":
    rows = [q.strip().split(",") for q in open("measured.csv") if q[0].isdigit()]
    t = np.array(rows, float)
    total = next(q.strip().split(",") for q in open("measured.csv") if q.startswith("overall"))
    M = {"Hz": t[:, 0], "short": t[:, 1], "chamber": t[:, 2], "total": {"short": float(total[1]), "chamber": float(total[2])}}
    d = np.load(sys.argv[1])
    print("PREDICTION, full throttle assumed")
    for p, rpm, th in CASES[:3]:
        show(p, p, {k.split("/")[1]: d[k] for k in d if k.startswith(f"{p}-{rpm}-{th:g}/")}, M)
    print("\n\nSECOND STEP, throttle set to the measured cylinder pressure")
    with ProcessPoolExecutor(3) as pool:
        for p, (th, r) in zip(OPENING, pool.map(matched, OPENING)):
            show(f"{p}, throttle {th * 100:.0f} %", p, r, M)
