"""Blind models of the VW 1.6 20V and the Nissan 2.4 8V, from geometry.md only. See assumptions.md."""
from __future__ import annotations

import copy
import math

import numpy as np
from scipy.interpolate import PchipInterpolator

from gascoustic.config import build_project

# --- valves ----------------------------------------------------------------------------------------
LIFT_IN = [0.0, .009, .061, .175, .304, .435, .567, .697, .811, .899, .959, .993, .999, .977, .927, .851, .748, .622, .491, .359, .229, .105, .031, .012, .002]
LIFT_EX = [0.0, .012, .067, .177, .322, .47, .61, .733, .835, .913, .966, .995, .998, .976, .929, .857, .76, .641, .501, .351, .202, .077, .023, .01, .002]
# flow coefficients at pressure ratio 1.2 over lift / maximum lift
CD_IN = ([0.0, .15, .29, .43, .57, .71, .86, 1.0], [.95, .95, .96, .95, .83, .76, .76, .80])
CD_OUT = ([.01, .15, .29, .43, .57, .71, .86, 1.0], [.76, .86, .79, .77, .66, .58, .52, .55])
THROAT, STEM = 0.88, 0.22  # of the head diameter


def lift_curve(shape, opens, closes, lift):
    """[[deg after firing TDC, mm]] in 1 degree steps."""
    x = np.append(np.arange(25) * 4 / 99, 1.0)
    f = PchipInterpolator(x, np.append(shape, 0.0))
    s = np.linspace(0, 1, int(round(closes - opens)) + 1)
    return [[round(float(opens + (closes - opens) * u), 4), round(max(float(f(u)), 0.0) * lift, 5)] for u in s]


def valve_area(lift, d):
    """Geometric area of one valve, mm2: 45 degree seat cone, or the throat if that is smaller."""
    di = THROAT * d
    w = 0.5 * (d - di)  # radial seat width; tan 45 = 1
    if lift <= 2 * w:
        cone = math.pi * lift * math.cos(math.pi / 4) * (di + 0.5 * lift)
    else:
        cone = math.pi * 0.5 * (d + di) * math.hypot(lift - w, w)
    return min(cone, math.pi / 4 * d * d * (THROAT**2 - STEM**2))


def flow_curve(table, d, lift):
    """[[mm, coefficient on the curtain area]]"""
    out = []
    for r in np.linspace(0.01, 1.0, 34):
        x = r * lift
        out.append([round(float(x), 4), round(float(np.interp(r, *table)) * valve_area(x, d) / (math.pi * d * x), 5)])
    return out


# --- shared ----------------------------------------------------------------------------------------
def eqd(area):
    return math.sqrt(4 * area / math.pi)


def finish(short, cams, runner, exhaust, port, back, name):
    """Unfold the short form and put in what only the parts form can say."""
    raw = copy.deepcopy(build_project(short).raw)
    parts, pipes, links = raw["parts"], raw["pipes"], raw["links"]
    for c in range(1, 5):
        for tag, cam in (("iv", cams[0]), ("ev", cams[1])):
            v = parts[f"{tag}{c}"]
            v.pop("cd", None)
            v.update(lift_curve=cam["curve"], flow_curve=cam["flow"], dynamics=False, port_length="0 mm")
            v.pop("port_diameter", None)
        pipes[f"intake{c}"] = {**{k: v for k, v in pipes[f"intake{c}"].items() if k not in ("length", "diameter", "diameter_end", "profile")}, "profile": runner}
        # exhaust: port in the head, then the pipe to the box
        for k in (f"exhaust{c}", *[p for p in pipes if p.startswith("tailpipe")]):
            pipes.pop(k, None)
        x, y = parts[f"ev{c}"]["at"]
        parts[f"flange{c}"] = {"type": "junction", "at": [x + 100, y]}
        parts[f"box{c}"] = {"type": "supply", "at": [x + 500, y], "flip": True, "pressure": f"{back[0] / 1e5:.6f} bar", "temperature": f"{back[1] + 273.15:.2f} K", "gas": "burned"}
        xs, ds = zip(*exhaust)
        at = float(np.interp(port, xs, ds))
        pipes[f"port{c}"] = {"from": f"ev{c}.port", "to": f"flange{c}.port", "wall": "fixed", "wall_temperature": "480 K",
                             "profile": [[a, b] for a, b in exhaust if a < port] + [[port, at]]}
        pipes[f"exhaust{c}"] = {"from": f"flange{c}.port", "to": f"box{c}.port", "bends": "90 deg",
                                "profile": [[0.0, at]] + [[a - port, b] for a, b in exhaust if a > port]}
    raw["parts"] = {k: v for k, v in parts.items() if not k.startswith("exit")}
    raw["links"] = links
    raw.pop("probes", None)  # the short form adds probes on its own tailpipe
    raw["name"] = name
    return raw


# --- Volkswagen ------------------------------------------------------------------------------------
VW_EXHAUST = [[0, 970], [6, 972], [11, 974], [17, 977], [26, 983], [34, 990], [46, 1004], [57, 1030], [69, 1060], [80, 1110], [85, 1134], [340, 1385], [855, 1385]]
VW_RUNNER = {
    "baseline": [[0, 1134], [570, 1134], [578, 1134], [605, 1163], [632, 1182], [658, 1197], [663, 1200], [673, 1204], [683, 1208], [693, 1210], [703, 1212], [713, 1214],
                 [721, 1214], [731, 1212], [741, 1209], [751, 1204], [758, 1200]],
    "testA_35.5mm": [[0, 990], [534, 990], [578, 990], [581, 990], [589, 991], [616, 992], [643, 993], [669, 994], [674, 995], [684, 996], [694, 997], [704, 998], [714, 1000],
                     [724, 1002], [730, 1003], [740, 1007], [750, 1010], [760, 1015], [770, 1020]],
    "testB_41mm": [[0, 1320], [534, 1320], [578, 1320], [581, 1320], [589, 1310], [616, 1260], [643, 1200], [669, 1110], [674, 1090], [684, 1050], [694, 1025], [704, 1010],
                   [714, 1005], [724, 1003], [730, 1003], [740, 1005], [750, 1010], [760, 1015], [770, 1020]],
}
# rpm: (spark deg BTDC, exhaust C, exhaust kPa gauge)
_BASE = """1500 18 581.3 2.063|1750 18 608.4 2.864|2000 24 635 3.816|2250 26 661.1 4.937|2500 30 686.5 6.24|2750 23 710.9 7.731|3000 27 734 9.405|3250 28 755.5 11.25|3500 26 775.1 13.23
3750 23 792.6 15.31|4000 21 807.7 17.44|4250 22 820.4 19.56|4500 26 830.6 21.62|4750 30 838.7 23.54|5000 32 844.8 25.28|5250 33 849.5 26.77|5500 34 853.5 28.0|5750 36 857.8 28.95
6000 34 863.7 29.64|6250 36 872.7 30.14"""
# rpm lambda spark exhaust C, exhaust mbar gauge
_A = """1500 .92 15.3 444 54|1749 .92 17.5 495 59|1999 .93 16.0 548 63|2248 .92 17.5 580 66|2501 .91 19.8 589 71|2748 .92 20.5 630 87|2999 .92 21.3 652 101|3250 .91 22.8 674 113
3498 .92 19.0 705 128|3750 .92 13.0 748 148|3998 .92 13.0 770 165|4248 .92 19.0 771 173|4505 .91 29.5 771 178|4751 .92 32.5 764 175|5015 .93 33.3 772 177|5251 .9 34.0 761 183
5502 .89 31.8 765 191|5749 .9 28.8 778 198|6004 .9 29.5 777 200|6258 .9 33.3 778 198|6499 .89 40.8 770 192"""
_B = """1498 .92 17.5 442 60|1750 .91 16.8 476 62|1999 .92 16.4 569 70|2246 .91 16.8 575 73|2496 .92 19.8 589 77|2753 .91 21.3 604 88|3001 .92 18.3 652 107|3251 .92 21.3 683 121
3501 .92 20.5 697 131|3750 .92 19.0 719 142|4003 .91 17.5 733 156|4250 .92 14.5 767 181|4499 .92 13.8 788 205|4752 .92 17.5 787 211|5002 .92 24.3 798 213|5252 .9 31.4 758 195
5502 .9 38.8 751 193|5753 .91 34.8 769 213|6004 .91 34.8 777 234|6252 .9 30.7 786 259|6502 .9 30.3 790 285"""


def _rows(text):
    return [[float(x) for x in r.split()] for r in text.replace("\n", "|").split("|")]


VW_POINTS = {  # variant -> rpm -> spark, lambda, T, p in Pa
    "baseline": {int(r[0]): dict(spark=r[1], lam=0.92 if r[0] <= 5000 else 0.90, T=r[2], p=r[3] * 1e3) for r in _rows(_BASE)},
    "testA_35.5mm": {int(r[0]): dict(spark=r[2], lam=r[1], T=r[3], p=r[4] * 100) for r in _rows(_A)},
    "testB_41mm": {int(r[0]): dict(spark=r[2], lam=r[1], T=r[3], p=r[4] * 100) for r in _rows(_B)},
}
AMBIENT = {"pressure": "1013 mbar", "temperature": "25 degC", "humidity": "30 %"}


def vw(variant, rpm):
    q = VW_POINTS[variant][rpm]
    short = {
        "name": f"VW 1.6 20V {variant}", "ambient": dict(AMBIENT), "simulation": {"rate": "32 kHz"},
        "engine": {
            "type": "four-stroke", "layout": "inline", "cylinders": 4, "bore": "81 mm", "stroke": "77.4 mm", "rod": "149 mm",
            "compression_ratio": 9.2 if variant == "baseline" else 9.715, "firing_order": [1, 3, 4, 2], "fuel": "gasoline", "octane": 95, "redline": "7000 rpm", "idle": "850 rpm", "tolerance": 0.0,
            "intake_valves": {"count": 3, "diameter": "27 mm", "lift": "8.62 mm", "opens": "19 deg", "closes": "80 deg"},
            "exhaust_valves": {"count": 2, "diameter": "30 mm", "lift": "10.4 mm", "opens": "64 deg", "closes": "37 deg"},
            "combustion": {"model": "flame", "lambda": q["lam"], "spark": f"{q['spark']} deg"}},
        "intake": {"type": "plenum", "runner": {"length": "758 mm", "diameter": "38 mm"}},  # profile follows; plenum, throttle, duct, airbox: defaults
        "exhaust": {"headers": {"style": "individual"}},
        "run": {"mode": "dyno", "rpm": f"{rpm} rpm", "throttle": 1.0}}
    cams = [dict(curve=lift_curve(LIFT_IN, 341, 620, 8.62), flow=flow_curve(CD_IN, 27.0, 8.62)), dict(curve=lift_curve(LIFT_EX, 116, 397, 10.4), flow=flow_curve(CD_OUT, 30.0, 10.4))]
    runner = [[float(x), round(eqd(a), 3)] for x, a in VW_RUNNER[variant]]
    pipe = [[float(x), round(eqd(a), 3)] for x, a in VW_EXHAUST]
    return finish(short, cams, runner, pipe, 85.0, (q["p"], q["T"]), short["name"])


# --- Nissan ----------------------------------------------------------------------------------------
NISSAN_POINTS = {  # runner length -> rpm -> spark, exhaust C, exhaust kPa gauge
    290: {2000: (22, 510, 6.5), 3000: (23, 623, 8.1), 4000: (29, 688, 25.8), 5000: (25, 688, 26.0)},
    390: {2000: (22, 510, 1.5), 3000: (25, 623, 9.1), 4000: (28, 688, 20.8), 5000: (23, 688, 21.0)},
    490: {2000: (22, 510, 1.5), 3000: (25, 623, 9.1), 4000: (26, 688, 17.8), 5000: (23, 700, 17.9)},
}
NISSAN_VARIANTS = [f"runner{n}_{d}" for d in ("drawing", "model30.8mm") for n in (290, 390, 490)]


def nissan(variant, rpm):
    length, dia = variant.removeprefix("runner").split("_")
    n = int(length)
    spark, T, p = NISSAN_POINTS[n][rpm]
    if dia == "drawing":
        t = n - 80.0  # tract; the last 80 mm are the port
        runner = [[0.0, 35.0], [40.0, 35.0], [41.0, 34.0], [t - 41.0, 34.0], [t - 40.0, 35.0], [float(n), 35.0]]
    else:
        d = round(eqd(745.0), 3)
        runner = [[0.0, d], [float(n), d]]
    short = {
        "name": f"Nissan 2.4 8V {variant}", "ambient": dict(AMBIENT), "simulation": {"rate": "32 kHz"},
        "engine": {
            "type": "four-stroke", "layout": "inline", "cylinders": 4, "bore": "89 mm", "stroke": "96 mm", "rod": "165 mm", "compression_ratio": 8.3, "firing_order": [1, 3, 4, 2],
            "fuel": "gasoline", "octane": 97, "redline": "6500 rpm", "idle": "850 rpm", "tolerance": 0.0,
            "intake_valves": {"count": 1, "diameter": "38 mm", "lift": "9.5 mm", "opens": "20 deg", "closes": "40 deg"},
            "exhaust_valves": {"count": 1, "diameter": "34 mm", "lift": "9.5 mm", "opens": "60 deg", "closes": "30 deg"},
            "combustion": {"model": "flame", "lambda": 1.05, "spark": f"{spark} deg", "flame_travel": 1.5}},
        "intake": {"type": "plenum", "runner": {"length": f"{n} mm", "diameter": "34 mm"}, "plenum": "5.0 L", "throttle": "54 mm", "duct": {"length": "150 mm", "diameter": "54 mm"}, "airbox": "0 L"},
        "exhaust": {"headers": {"style": "individual"}},
        "run": {"mode": "dyno", "rpm": f"{rpm} rpm", "throttle": 1.0}}
    cams = [dict(curve=lift_curve(LIFT_EX, 340, 580, 9.5), flow=flow_curve(CD_IN, 38.0, 9.5)), dict(curve=lift_curve(LIFT_EX, 120, 390, 9.5), flow=flow_curve(CD_OUT, 34.0, 9.5))]
    raw = finish(short, cams, runner, [[0.0, 35.0], [900.0, 35.0]], 80.0, (p * 1e3, T), short["name"])
    x, y = raw["parts"]["iv1"]["at"]
    raw["pipes"]["intake1"]["from"] = [x - 400, y]  # cylinder 1 breathes straight from the air
    return raw


def cases():
    for v, pts in VW_POINTS.items():
        for rpm in pts:
            yield "vw16-20v", v, rpm
    for v in NISSAN_VARIANTS:
        for rpm in (2000, 3000, 4000, 5000):
            yield "nissan24-8v", v, rpm


def raw_for(engine, variant, rpm):
    return (vw if engine.startswith("vw") else nissan)(variant, rpm)
