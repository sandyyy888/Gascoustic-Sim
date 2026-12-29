"""Offline rendering of 2D fields: images (or a video if ffmpeg is installed), WAV and CSV."""
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

from ..audio.signal import write_wav
from ..progress import Progress
from ..units import ConfigError
from .picture import auto_range, to_index, to_rgb, write_png
from .sim import FieldSim


def resample_uniform(t, y, rate):
    """Average a non-uniformly sampled signal onto a uniform rate (a proper low-pass)."""
    n = max(int((t[-1] - t[0]) * rate), 1)
    e = t[0] + np.arange(n + 1) / rate
    c = np.concatenate([[0.0], np.cumsum(0.5 * (y[1:] + y[:-1]) * np.diff(t))])
    return np.diff(np.interp(e, t, c)) * rate


def render_field(project, args):
    s = FieldSim(project.raw)
    seconds = args.seconds or s.duration
    if not seconds:
        raise ConfigError("how long? Use --seconds, or set field.duration in the file")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    print(f"{project.name}: {s.nx} x {s.ny} cells of {s.dx * 1e3:g} mm on the {s.backend.device}")
    if s.backend_note:
        print("  " + s.backend_note)
    frames = 240
    T, S, rng, t0, forces = [], [], None, time.time(), []
    zoom = max(1, round(1100 / s.nx))
    show = Progress()
    for k in range(frames):
        t, o = s.advance(seconds / frames)
        T.append(t)
        S.append(o)
        if s.force_box:
            forces.append((s.t, *s.force(*s.force_box)))
        a, (div, unit, title) = s.image()
        rng = auto_range(a, div, rng, s.view)
        rgb = to_rgb(to_index(a, *rng), s.view)
        write_png(out / f"frame_{k:04d}.png", np.kron(rgb, np.ones((zoom, zoom, 1), np.uint8)))
        show((k + 1) / frames, f"{s.t * 1e3:.3f} / {seconds * 1e3:g} ms   ({s.steps} steps, {time.time() - t0:.0f} s)")
    show.done()
    if shutil.which("ffmpeg"):
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "24", "-i", str(out / "frame_%04d.png"), "-vf",
                            "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p", "-crf", "20", str(out / "field.mp4")])
        if r.returncode == 0:
            for f in out.glob("frame_*.png"):
                f.unlink()
            print(f"  {out / 'field.mp4'}")
    else:
        print(f"  {frames} images in {out} (install ffmpeg to get a video)")
    if forces:
        np.savetxt(out / "forces.csv", forces, delimiter=",", header="time_s,pressure_x_N_per_m,pressure_y_N_per_m,friction_x_N_per_m,friction_y_N_per_m", comments="", fmt="%.7g", encoding="utf-8")
        print(f"  {out / 'forces.csv'}")
    if s.probes:
        t, o = np.concatenate(T), np.concatenate(S)
        cols, names = [], []
        for k, p in enumerate(s.probes):
            y = s.probe_series(o, k, p["quantity"])
            cols.append(y)
            names.append(f"{p['id']}.{p['quantity']}")
            if p["quantity"] in ("sound", "pressure"):
                u = resample_uniform(t, y - y.mean(), 48000)
                write_wav(out / f"{p['id']}.wav", u, 48000)
        step = max(1, len(t) // 200000)
        np.savetxt(out / "probes.csv", np.column_stack([t, *cols])[::step], delimiter=",", header=",".join(["time_s", *names]), comments="", fmt="%.7g", encoding="utf-8")
        print(f"  {out / 'probes.csv'} and one WAV per pressure probe")
    return 0
