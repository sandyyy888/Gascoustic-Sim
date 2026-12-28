# Gascoustic-Sim

Simulates gas from the conservation laws of physics and lets you hear it: car engines with their
complete intake and exhaust, flutes and clarinets, mufflers, shock tubes, jets.

![A V8 under the timing light, with probes, spectrum and live controls](docs/img/v8.png)

Nothing you hear is a recording. Change a header length, a cam or a muffler, and both the power curve
and the sound change because the gas behaves differently.

* **Engines**: any number of cylinders, inline, V, flat, W, radial; four-stroke, two-stroke, diesel,
  Wankel; any firing order; headers, X- and H-pipes, catalysts, mufflers, resonators; boost.
* **Instruments and experiments**: tone holes, jets, reeds and lips on any network of pipes and
  volumes, in any mixture of gases.
* **Two-dimensional flow**: shocks, vortices and jets in slow motion. Draw walls with the mouse while
  it runs. Uses the graphics card if there is a usable one.
* **Probes anywhere**: pressure, sound, temperature, density, velocity, Mach number, mass flow and more.
  See them as curves, hear them, or save them as WAV and CSV.

## Install

You need [Python](https://www.python.org/downloads/) 3.10 or newer. In a terminal, inside this folder:

Windows
```
python -m venv .venv
.venv\Scripts\pip install .
.venv\Scripts\gascoustic
```
macOS, Linux
```
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/gascoustic
```

The first start compiles the solver for your processor, which takes up to a minute or two on a slow
laptop. After that it starts in seconds. The window opens in Edge or Chrome and talks only to your own
computer.

For the graphics card (2D only) install with `pip install ".[gpu]"`. Integrated graphics work too.

## First steps

1. Press **Turn sound on**. You hear a two-litre four-cylinder at full load, half a metre from the
   tailpipe.
2. Choose **Rev freely** and hold the accelerator (or the up arrow key).
3. Click a pipe to place a probe. Press **Listen** next to it to hear the inside of the pipe.
4. Calculate the **Power curve**. Then open **Edit description**, change the headers from
   `primary: {length: 380 mm` to 800 mm, press **Apply** and calculate it again: a little more torque
   below 5000 rpm, less above. The earlier curve stays visible in grey.
5. Click the name at the top left for the other engines, the flute and the 2D experiments.

## Without the window

Write `.venv\Scripts\gascoustic` (or `.venv/bin/gascoustic`) unless the environment is activated.

```
gascoustic render v8_crossplane --rpm 1500:6000 --seconds 8 -o out     # WAV and CSV of a pull
gascoustic render flute --probe bore1:50%:velocity -o out              # with an extra probe
gascoustic render 2d_muffler -o out                                    # video (if ffmpeg is installed), WAV, CSV
gascoustic sweep i4_2.0 --rpm 1000:7000:500 -o curve.csv               # torque, power, noise
gascoustic new i4_2.0 mine.yaml                                        # a copy to edit
gascoustic validate                                                    # check the physics on your computer
gascoustic bench                                                       # how fast is this computer?
```

## How good is it?

Shocks, sound in pipes, mufflers and choked flow agree with exact solutions, mostly within 0.3 %.
Engines land within about 5 to 15 % of published torque and power without calibration. All
comparisons are in [docs/VALIDATION.md](docs/VALIDATION.md), and `gascoustic validate` repeats them.

What it does **not** do: valve train and gear noise, vibrating metal, turbochargers with maps, 3D.
Pipes are one-dimensional, so very high tones in wide mufflers are only approximate.
[docs/PHYSICS.md](docs/PHYSICS.md) lists the models and all limits.

## Speed

One second of sound costs, on one core of a 2.3 GHz server processor (a current laptop core is usually
faster):

| Example | Cells | Time at a 24 kHz grid | Finest live grid |
| --- | ---: | ---: | ---: |
| Single 450 cc | 81 | 0.3 s | 38 kHz |
| Inline-four 2.0 L | 317 | 0.7 s | 24 kHz |
| V8 5.0 L | 514 | 1.1 s | 20 kHz |

The live view picks the finest grid your computer can follow. *Record* and `render` always
calculate at full detail, however long that takes.

## Documentation

* [docs/CONFIG.md](docs/CONFIG.md): every setting, with examples
* [docs/PHYSICS.md](docs/PHYSICS.md): the models, their sources and their limits
* [docs/DECISIONS.md](docs/DECISIONS.md): what was decided and why
* [docs/VALIDATION.md](docs/VALIDATION.md): comparison with exact solutions and published data

![A flute playing A4](docs/img/flute.png)
![A blast wave leaving a tailpipe, with its vortex ring](docs/img/blast.png)

## Development

```
pip install -e ".[dev]"
pytest
```

The solver kernels are in `src/gascoustic/net` (1D) and `src/gascoustic/field2d` (2D), gas properties in
`gas`, engine geometry in `engine`, the window in `gui`. The font in the window is Barlow Semi
Condensed (SIL Open Font License, see `gui/static/fonts`).
