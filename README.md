# Gascoustic-Sim

A workbench for engines, exhausts and wind instruments that you can **hear**. Drag cylinders, valves, turbos, pipes and mufflers onto a
board, connect them, and the machine runs: the program calculates how the gas really moves, thousands of times per second. Power,
fuel consumption and sound all come out of that calculation. Nothing you hear is a recording.

![A turbocharged four-cylinder on the workbench](docs/img/turbo.png)

**New to this?** Read [Install](#install) and [Your first ten minutes](#your-first-ten-minutes). Everything else can wait.

- [What you can do with it](#what-you-can-do-with-it)
- [Install](#install)
- [Your first ten minutes](#your-first-ten-minutes)
- [The window](#the-window)
- [Build your own machine](#build-your-own-machine)
- [All the parts](#all-the-parts)
- [The tools](#the-tools)
- [The examples](#the-examples)
- [All commands](#all-commands)
- [How far can I trust it?](#how-far-can-i-trust-it)
- [When something goes wrong](#when-something-goes-wrong)
- [Words used here](#words-used-here)
- [Documents and development](#documents-and-development)

## What you can do with it

- **Build engines**: one cylinder or sixteen; inline, V or flat; four-stroke, two-stroke, diesel, Wankel, opposed pistons; with throttles,
  cams, turbochargers, superchargers, intercoolers, wastegates, catalysts and mufflers. Also ones nobody has ever built.
- **Drive them**: on a dynamometer, revving freely, or in a car with clutch and gears.
- **Listen**: at the tailpipe, at the intake, beside the road as it drives past, or *inside* a pipe or cylinder.
- **Measure anywhere**: pressure, temperature, speed, sound and much more, as live curves and spectrum.
- **Improve them**: parameter studies, an optimiser, fitting to your own measurements, reports.
- **Play instruments**: a flute, a clarinet, a trumpet or a bottle, from the same physics.
- **Watch gas in two dimensions**: shock waves, vortices and jets in slow motion, with walls you draw with the mouse.

## Install

You need a computer with Windows, macOS or Linux, and [Python](https://www.python.org/downloads/) 3.10 or newer. On Windows, tick
**"Add python.exe to PATH"** in the Python installer. A graphics card is not needed.

1. **Get the files.** On the GitHub page press the green **Code** button, choose **Download ZIP** and unpack it.
   (Or `git clone` the repository.)
2. **Open a terminal in the unpacked folder.** Windows: open the folder, click into the address bar, type `cmd`, press Enter.
   macOS: right-click the folder, *New Terminal at Folder*. Linux: right-click, *Open in Terminal*.
3. **Type these lines**, one after the other:

   Windows
   ```
   python -m venv .venv
   .venv\Scripts\pip install .
   .venv\Scripts\gascoustic
   ```
   macOS and Linux
   ```
   python3 -m venv .venv
   .venv/bin/pip install .
   .venv/bin/gascoustic
   ```

The last line starts the program. **The very first start takes one to two minutes**, because it prepares the solver for your
processor; after that it takes a few seconds. A window opens in Edge or Chrome (otherwise open the address shown in the terminal in
your browser). Nothing leaves your computer. To quit, press Ctrl+C in the terminal.

Next time only the last line is needed. If you have a graphics card, `pip install ".[gpu]"` lets the two-dimensional view use it.

## Your first ten minutes

1. **Press Sound** at the top right. A two-litre four-cylinder runs at full throttle, and you stand half a metre behind the tailpipe.
2. **Open *Controls*** on the right and move the engine speed and the throttle. Choose *Rev freely* and hold the accelerator.
3. **Click a pipe.** The panel on the right shows its settings. Change the length: the engine runs on, and the sound changes.
4. **Listen inside.** Press **Listen** beside "Cylinder 1 pressure" in the graphs at the bottom.
5. **Drag a part in.** Take an *Absorption muffler* or a *Quarter-wave tube* from the left and drop it onto the tailpipe.
   It builds itself into the pipe. Ctrl+Z takes it out again.
6. **Measure the power.** *Tools* and *Simulation* in the menu hold the power curve, studies and the optimiser.
7. **Try another machine** with *File, Open example*: the car, the flute, the opposed-piston engine.

*Help* in the menu has a short guide and all keyboard shortcuts.

## The window

| Where | What |
| --- | --- |
| Left | **Parts** to drag onto the board, with a search field. **Model**: a list of everything in the model |
| Middle | **The board.** Colours show the live pressure, temperature, speed, gas or turbulence. The slider below sets the slow motion |
| Right | **Settings** of what you selected; **Controls** that act while it runs |
| Bottom | **Graphs** of all probes, the spectrum, and the figures of the engine. **Messages** lists problems in plain words |

| Do this | How |
| --- | --- |
| Move around | drag the empty board; mouse wheel to zoom; `0` or the frame button to see everything |
| Connect | drag from a dot on one part to a dot on another |
| Branch a pipe | drop the end of a pipe onto another pipe |
| Turn, mirror, delete | select the part, then `R`, `F` or `Del` |
| Undo, redo | Ctrl+Z, Ctrl+Y |
| Copy, paste, duplicate | Ctrl+C, Ctrl+V, Ctrl+D |
| Measure | *Probe* in the toolbar, then click a pipe or part |
| Save, open | Ctrl+S; projects are kept in *Documents/Gascoustic* |
| See the model as text | Ctrl+E; changes there also change the drawing |

You can type any unit: `380 mm`, `15 in`, `1.2 bar`, `15 psi`. You can also type a formula, `=primary*1.1`, with your own variables.

The graphs draw every picture your screen can show. Measured on a 240 Hz screen *without* any graphics chip:
about 200 per second, and 140 to 185 while you drag parts around or zoom. The rate in the bottom right corner tells you what you get. Browsers slow down in battery-saving mode.

## Build your own machine

The quick way is *File, New engine*: choose cylinders, layout, bore, stroke, turbo and exhaust, and you get a complete running engine to
change. To start from nothing, choose *New empty workbench* and:

1. Drag in a **Cylinder**. Drop two **Poppet valves** onto its head and set one to *Exhaust*. Add a **Spark plug** on the head.
2. Drag in a **Crankshaft** and a **Dynamometer**. Connect the cylinder's rod to the crankshaft and the crankshaft to the dynamometer.
3. Drag a pipe out of each valve into the open. Drop a **Fuel injector** onto the intake pipe.

It starts as soon as nothing is missing. If something is, *Messages* says what, and a click takes you there.

![Two pistons in one cylinder, two crankshafts](docs/img/opposed.png)

Rules worth knowing:

- An open pipe end is open to the air, and you hear it.
- The **length you type** counts, not how long the pipe looks on the drawing.
- Parts can be joined with a pipe or directly to each other.
- Signals are wires too: a *Sensor* can feed a *PID controller* that moves a *Flap*.
- Impossible machines are allowed. If they do not run, that is an honest answer.

## All the parts

| Group | Parts |
| --- | --- |
| Engine | cylinder, opposed-piston cylinder, Wankel rotor, crankshaft, camshaft with phaser, spark plug, fuel injector, carburettor, engine control unit |
| Valves and ports | poppet valve, port in the cylinder wall, rotary or disc valve, reed valve, throttle, flap, wastegate or blow-off valve |
| Pipes and volumes | pipe of any shape, junction, collector, X-pipe, volume, restrictor, end cap |
| Exhaust and silencers | catalytic converter, particulate filter, absorption muffler, chamber muffler, muffler in three dimensions, Helmholtz resonator, quarter-wave tube |
| Charging and cooling | compressor wheel, turbine wheel (also with variable vanes), Roots or screw blower, intercooler, air filter |
| Shafts and loads | dynamometer, load, flywheel, gear or belt, clutch, gearbox and vehicle, electric motor |
| Sensors and control | knob, sensor, PID controller, lookup table, formula, switch, signal generator, lag |
| Instruments | blown edge, reed mouthpiece, brass mouthpiece, tone hole |
| Openings and measuring | open air, pressure supply, loudspeaker, microphone, probe |

Valves are real moving masses on springs: they bounce, and they float if the spring is too weak. Turbo wheels need time to spin up.
Walls warm up. Petrol knocks if the compression is too high for it. [docs/PARTS.md](docs/PARTS.md) explains every setting of every part.

## The tools

In the window under **Tools**; nearly all of them also as a command.

| Tool | What it answers |
| --- | --- |
| Power curve | How much torque and power at every speed? |
| Parameter study | What happens if I change this length step by step? |
| Optimiser | Which lengths give the most torque without knocking? |
| Compare versions | Is the new one better? |
| Fit to measurements | How well does the model match my dyno run, and which setting is off? |
| Pipe from CAD | Can I use the pipe I have drawn? (STL, OBJ, CSV) |
| Live pressure-volume diagram | How much work does each cycle do? |
| Cylinder analysis | How fast does it burn, and where does the energy go? |
| Load map | Where is it most efficient? |
| Live spectrogram, noise over speed | Which tones, how loud, at which speed? |
| Wave diagram | When do the pressure waves come back? |
| Silencer | What does my muffler really keep back? |
| Report | Everything in one page to print or send |

Details and examples: [docs/parts/tools.md](docs/parts/tools.md).

## The examples

| Name | What it is |
| --- | --- |
| `i4_2.0`, `i4_2.0_boosted`, `turbo_i4` | two-litre fours: plain, with ideal boost, with a real turbocharger |
| `sports_car` | the two-litre in a car: hold the accelerator |
| `v8_crossplane`, `v8_flatplane`, `blown_v8` | V8s that burble, scream, and whine |
| `single_450`, `vtwin_45`, `boxer4_unequal`, `i6_3.0`, `v10_f1` | a big single, a V-twin, a rumbling boxer, a straight six, a grand prix V10 |
| `diesel_i4`, `two_stroke_125`, `rotary_4rotor`, `opposed_piston` | diesel, two-stroke racer, four-rotor Wankel, two pistons in one cylinder |
| `flute`, `clarinet`, `trumpet`, `bottle` | instruments; click the notes |
| `shock_tube` | the classic test of gas dynamics |
| `2d_...` | gas in two dimensions: muffler, collector, nozzle, bend, hot exhaust, tailpipe blast, organ pipe, singing wire |

## All commands

Write `.venv\Scripts\gascoustic` on Windows and `.venv/bin/gascoustic` elsewhere (or activate the environment first and
write just `gascoustic`). `gascoustic COMMAND --help` lists all options of a command.

| Command | What it does | Example |
| --- | --- | --- |
| `gui` | opens the window (also without any command) | `gascoustic gui mine.yaml` |
| `presets` | lists the examples | `gascoustic presets --long` |
| `new` | writes a file to start from | `gascoustic new v6.yaml --cylinders 6 --layout v --induction turbo` |
| `parts` | lists all parts, or the settings of one | `gascoustic parts turbine` |
| `check` | looks for mistakes | `gascoustic check mine.yaml` |
| `unfold` | turns the short form of an engine into parts | `gascoustic unfold i4_2.0 -o parts.yaml` |
| `info` | shows all pipes, controls and probes | `gascoustic info v8_crossplane` |
| `render` | calculates sound and curves in full quality (WAV, CSV, video for 2D) | `gascoustic render v8_crossplane --rpm 1500:6000 --seconds 8 -o out` |
| `sweep` | torque, power and noise over speed | `gascoustic sweep i4_2.0 --rpm 1000:7000:500 -o curve.csv` |
| `study` | changes settings step by step | `gascoustic study i4_2.0 --vary "engine.bore=84:88:2 mm" --read torque dba -o study.csv` |
| `optimise` | finds the best settings | `gascoustic optimise i4_2.0 --vary "exhaust.headers.primary.length=250:900 mm" --goal "max torque at rpm=3000:6000:1000" -o better.yaml` |
| `calibrate` | compares with measurements and fits | `gascoustic calibrate mine.yaml --data dyno.csv --fit engine.intake_valves.cd=0.6:0.9 -o fitted.yaml` |
| `analyse` | burn rate and energy balance | `gascoustic analyse i4_2.0 --rpm 3000 -o cylinder.csv` |
| `noise` | levels, loudness, engine orders | `gascoustic noise v8_crossplane --rpm 1000:6500:250 -o waterfall.svg` |
| `muffler` | what a silencer keeps back | `gascoustic muffler i4_2.0 --rpm 3000 --without muffler` |
| `map` | consumption over speed and load | `gascoustic map i4_2.0 --read bsfc ve -o map.svg` |
| `import-pipe` | measures a pipe from a CAD file | `gascoustic import-pipe primary.stl --unit mm` |
| `compare` | two versions side by side | `gascoustic compare i4_2.0 mine.yaml --read torque dba` |
| `report` | a printable report | `gascoustic report i4_2.0 -o report.html` |
| `validate` | repeats the comparisons with exact solutions and measurements | `gascoustic validate` |
| `bench` | how fast is this computer? | `gascoustic bench` |

## How far can I trust it?

**Well proven**, against exact solutions and published laws, and you can repeat it with `gascoustic validate`: shock waves, sound in pipes, pitch of
instruments, mufflers (in 3D up to the first cross modes), choked flow, compression, jet noise, energy on the turbo shaft.

**Engines: good for comparing, not for promising a number.** We gave two published engines to somebody who only got the
dimensions, not the measured results. Without any adjustment:

- a 1.6 litre Volkswagen with five valves per cylinder came out **13 to 16 % too strong** (worst point 32 %). The shape of its torque curve was right
  to 5 to 10 %. The model breathes too well; what it makes of the air was right within about 3 %.
- a 2.4 litre Nissan was within 10 % at 2000 and 3000 rpm and then **failed**: 24 to 33 % too weak at 4000 rpm and 58 to 67 % at 5000. The published
  valve sizes let too little air through in the model.

So trust the direction and size of a *change* ("50 mm longer gives more torque at 3000 rpm") much more than an absolute figure. If you have
a dyno run, use *Fit to measurements*; then absolute figures become useful too.

**Not included**: a real 3D flow calculation of ports and cylinders, fuel spray, bearing and gear noise, and exact emissions
(nitrogen oxides are an estimate, good to a factor of about 1.5). No program built on pipes and volumes replaces a test bench, and results
must not be used where people's safety depends on them.

**Sound of a real engine.** For a 125 cc motorcycle engine measured by A. D. Jones and G. L. Brown (NASA report, 1981), the overall loudness 5 m away came out 2 to 7 dB too high with the load guessed, and
within 1 to 4 dB once the load matched the measured cylinder pressure. The pressure waves in the pipe were then within 4 % at seven of eight places. Single frequency bands can be 5 to 15 dB off.

All numbers: [docs/VALIDATION.md](docs/VALIDATION.md). All models and limits: [docs/PHYSICS.md](docs/PHYSICS.md).

## When something goes wrong

| Problem | Answer |
| --- | --- |
| `python` is not found | Install Python and tick "Add python.exe to PATH", or try `py` instead of `python` |
| The first start seems stuck | It is preparing the solver. Give it two minutes; the terminal shows a message |
| No sound | Press *Sound*; browsers only allow sound after a click. Check the volume slider |
| The bottom line says less than 100 % of real time | Your computer cannot keep up. The sound does not break: it repeats engine cycles, with the right pitch, but revving up takes longer than in reality. *Detail: Automatic* already chose the coarsest grid that helps; closing other programs or plugging in the charger may do more. *Record* is always in full quality |
| "graphs 60 per s" on a fast screen | Plug in the charger and switch off the browser's energy saver |
| The engine does not run | Look at *Messages*. Common: no spark plug, no injector, no crankshaft, valves both set to *Intake* |
| "Knocking" | The fuel explodes by itself. Lower the compression ratio, raise the octane number, or use less boost |
| Port already in use | `gascoustic gui --port 8900` |

## Words used here

- **Bore, stroke**: diameter of the cylinder and travel of the piston.
- **Compression ratio**: how far the piston squeezes the gas, 10.5 means to a tenth or so of its volume.
- **Header or primary**: the first exhaust pipe behind each cylinder. **Collector**: where several meet.
- **Lambda**: air in the mixture; 1 is exactly enough, 0.9 a little rich, 1.1 a little lean.
- **Filling** (volumetric efficiency): how much air the cylinder catches, compared with its size.
- **BMEP**: torque per litre as a pressure; fair for comparing engines of different size. About 12 bar is a good engine without turbo.
- **Knock**: the last of the mixture explodes instead of burning.
- **Wastegate**: lets exhaust bypass the turbine so that the boost does not rise forever.
- **dB(A)**: loudness as the ear weighs it.
- **Order**: a tone tied to engine speed; order 2 sounds twice per turn of the crankshaft.

## Documents and development

- [docs/PARTS.md](docs/PARTS.md): every part and every setting
- [docs/CONFIG.md](docs/CONFIG.md): models as text files
- [docs/parts/tools.md](docs/parts/tools.md): the tools
- [docs/parts/2d.md](docs/parts/2d.md): gas in two dimensions
- [docs/PHYSICS.md](docs/PHYSICS.md): the physics and its limits
- [docs/VALIDATION.md](docs/VALIDATION.md): comparison with exact solutions and measurements
- [docs/DECISIONS.md](docs/DECISIONS.md): what was decided and why
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): how the program is made

```
pip install -e ".[dev]"
pytest
```

## Licence

[MIT](LICENSE): use, change and share it freely, also commercially, as long as the licence text stays with it. The font in the window, Barlow Semi Condensed, has its own licence (SIL Open Font
License, see `src/gascoustic/gui/static/fonts`).
