"""Place the tone holes of a simple-system flute so that every note is in tune (developer tool).

The passive resonance seen by the air jet is computed with the frequency-domain solver; the bore
length and then each hole, from the foot upwards, is moved until the resonance hits its note.
Prints the numbers that are in src/gascoustic/presets/flute.yaml.
"""
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gascoustic.net.linear import LinearResponse, peaks  # noqa: E402
from gascoustic.net.network import Network  # noqa: E402

BORE, CORK, EMB_AREA, EMB_LEN = 0.019, 0.017, 60e-6, 0.005
HOLES = [0.0070, 0.0085, 0.0080, 0.0070, 0.0085, 0.0080]  # diameters from the foot upwards
WALL = 0.0042
NOTES = [("D4", 293.665), ("E4", 329.628), ("F#4", 369.994), ("G4", 391.995), ("A4", 440.0), ("B4", 493.883), ("C#5", 554.365)]
T = 293.15
UPPER = ("D5", "E5", "F#5", "G5", "A5", "B5")
BREATH = {}  # note: (blow, lip), found by playing the simulated flute (--calibrate)


def network(length, holes, opened):
    """holes: positions from the embouchure, foot first; opened: how many of them are open."""
    net = Network(T=T, loss_modes=6)
    kw = {"diameter": BORE, "wall_temperature": T}
    net.node("cork", "wall")
    net.node("emb", "junction")
    net.pipe("stub", "cork", "emb", length=CORK, **kw)
    net.neck("jet", "emb", "ambient", EMB_AREA, length=EMB_LEN, radiation="unflanged")
    prev, x0 = "emb", 0.0
    order = sorted(range(len(holes)), key=lambda i: holes[i])
    for k in order:
        net.node(f"h{k}", "junction")
        net.pipe(f"b{k}", prev, f"h{k}", length=holes[k] - x0, **kw)
        if k < opened:
            net.neck(f"hole{k}", f"h{k}", "ambient", math.pi / 4 * HOLES[k] ** 2, length=WALL, radiation="flanged")
        prev, x0 = f"h{k}", holes[k]
    net.pipe("foot", prev, "ambient", length=length - x0, **kw)
    return net


def pitch(length, holes, opened, guess):
    f = np.linspace(guess * 0.75, guess * 1.3, 2200)
    u = LinearResponse(network(length, holes, opened)).solve(f, pressure_in="jet")["u"]["jet"]
    return max(peaks(f, u), key=lambda q: q[1])[0]


def secant(fn, a, b, target):
    fa, fb = fn(a) - target, fn(b) - target
    for _ in range(30):
        c = b - fb * (b - a) / (fb - fa)
        a, fa, b = b, fb, c
        fb = fn(b) - target
        if abs(fb) < 0.005:
            break
    return b


def sounding_pitch(note, blow, lip, seconds=0.45, rate=48000):
    """Play one note in the time-domain solver and measure what comes out."""
    from gascoustic.config import load
    from gascoustic.session import Session

    p = load("flute")
    s = Session(p, rate)
    for k, v in {**p.notes[note], "blow": blow, "lip": lip}.items():
        s.sim.set(k, v, now=True)
    y = s.run(seconds).mics[0][-int(0.2 * rate):]
    X = np.abs(np.fft.rfft(y * np.hanning(len(y)), 1 << 17))
    f = np.fft.rfftfreq(1 << 17, 1 / rate)
    m = f > 100
    return float(f[m][X[m].argmax()]), float(np.sqrt(np.mean(y**2)))


def calibrate(item):
    """Breath pressure that puts a note in tune, by bisection (pitch rises with pressure)."""
    note, target, lips = item
    best = None
    for lip in lips:
        lo, hi = 0.35 * target / 500, 2.2 * target / 500
        for _ in range(7):
            b = math.sqrt(lo * hi)
            f, a = sounding_pitch(note, b, lip)
            cents = 1200 * math.log2(f / target)
            if a < 0.03:  # below ~64 dB the note is only a whisper: blow harder
                lo = b
                continue
            if abs(cents) < 150 and (best is None or abs(cents) < abs(best[2])):
                best = (b, lip, cents, a)
            if cents > 150 or (abs(cents) <= 150 and cents > 0):
                hi = b
            else:
                lo = b
        if best and abs(best[2]) < 4:
            break
    return note, best


if __name__ == "__main__":
    length = secant(lambda x: pitch(x, [], 0, NOTES[0][1]), 0.54, 0.52, NOTES[0][1])
    holes = []
    for k in range(6):
        target = NOTES[k + 1][1]
        x0 = (holes[-1] if holes else length) - 0.03
        holes.append(secant(lambda x: pitch(length, holes + [x], k + 1, target), x0, x0 - 0.02, target))
    # opening order changes the upper notes slightly: one more pass over all holes
    for _ in range(2):
        for k in range(6):
            target = NOTES[k + 1][1]

            def f(x, k=k, target=target):
                h = holes.copy()
                h[k] = x
                return pitch(length, h, k + 1, target)

            holes[k] = secant(f, holes[k], holes[k] - 0.004, target)
    print(f"length {length * 1e3:.2f} mm; holes from the foot: {[round(h * 1e3, 2) for h in holes]}")
    for k, (n, target) in enumerate(NOTES):
        got = pitch(length, holes, k, target)
        print(f"  {n:4s} {target:8.2f} Hz  resonance {got:8.2f} Hz  ({1200 * math.log2(got / target):+.2f} cents)")
    if "--calibrate" in sys.argv:
        from concurrent.futures import ThreadPoolExecutor

        sounding_pitch("D4", 0.5, 1.0, 0.01)  # compile once
        work = [(n, f, (1.0, 0.85)) for n, f in NOTES] + [(n, 2 * NOTES[k][1], (0.6, 0.7, 0.5)) for k, n in enumerate(UPPER)]
        with ThreadPoolExecutor(4) as ex:
            for n, b in ex.map(calibrate, work):
                print(f"  {n:4s}", "no stable setting" if b is None else f"blow {b[0]:.3f} lip {b[1]:.2f}: {b[2]:+.1f} cents, {20 * math.log10(b[3] / 2e-5):.0f} dB")
                if b:
                    BREATH[n] = b[:2]
    x = sorted([(h, i) for i, h in enumerate(holes)])
    print(f"\nbore length from the cork: {(length + CORK) * 1e3:.1f} mm; holes, measured from the cork:")
    for h, i in x:
        print(f"  hole {i + 1}: {(h + CORK) * 1e3:7.2f} mm, diameter {HOLES[i] * 1e3:g} mm")
    print("Put them into src/gascoustic/presets/flute.yaml (links and tone_hole parts).")
    if BREATH:
        print("blow and lip per note:", BREATH)
