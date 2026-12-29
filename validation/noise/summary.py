"""Prediction in numbers: python summary.py OUTPUT.npz > prediction.csv"""
import sys

import numpy as np

d = np.load(sys.argv[1])
for case in dict.fromkeys(k.split("/")[0] for k in d):
    g = lambda k: d[f"{case}/{k}"]  # noqa: E731
    ang = g("angle")
    n = np.floor((ang + 0.0) / 360).astype(int)
    grid = np.arange(0, 360, 2.0)
    print(f"# {case} rpm-throttle: torque {g('torque'):.1f} Nm, peak pressure {g('pmax') / 1e5:.1f} bar")
    names = [k.split("/")[1] for k in d if k.startswith(case + "/") and k.split("/")[1][0] == "p" and k.split("/")[1][1:].isdigit()] + ["cyl", "sound_exhaust", "sound_all"]
    for name in names:
        x = g(name)
        cut = np.flatnonzero(np.diff(ang % 360) < -180) + 1
        cycles = np.array([np.interp(grid, ang[a:b] % 360, x[a:b]) for a, b in zip(cut[:-1], cut[1:])])
        peaks = [x[a:b].max() for a, b in zip(cut[:-1], cut[1:])]
        lows = [x[a:b].min() for a, b in zip(cut[:-1], cut[1:])]
        print(f"{case},{name},mean of peaks,{np.mean(peaks):.5g},scatter,{np.std(peaks):.3g},mean of minima,{np.mean(lows):.5g}")
        print(f"{case},{name},mean cycle every 6 deg from TDC," + ",".join(f"{v:.5g}" for v in cycles.mean(0)[::3]))
    for m in ("exhaust", "all"):
        print(f"{case},thirds_{m} dB," + ",".join(f"{c:g}:{v:.1f}" for c, v in zip(g("centres"), g("thirds_" + m))))
