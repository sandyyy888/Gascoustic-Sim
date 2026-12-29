# The tools

Everything here works in two ways: in the window under **Tools**, and as a command in the terminal.
While a tool calculates, the live simulation pauses, so that the tool gets the whole processor; it goes
on by itself afterwards. Every tool can be stopped, and tables can be saved as CSV files that any
spreadsheet opens.

| In the window | Command | What it is for |
| --- | --- | --- |
| Parameter study | `study` | change settings step by step and see what they do |
| Optimiser | `optimise` | let the computer find the best settings |
| Compare versions | `compare` | two versions side by side |
| Fit to measurements | `calibrate` | compare with your own data and adjust uncertain settings |
| Pipe from CAD | `import-pipe` | length and diameters from an STL, OBJ or CSV file |
| Live pressure-volume diagram | | the work of every cycle while the engine runs |
| Cylinder analysis | `analyse` | burn rate, energy balance, exhaust gas |
| Load map | `map` | consumption or any result over speed and load |
| Live spectrogram | | tones and engine orders as they happen |
| Noise over speed | `noise` | levels, orders, third octaves, loudness |
| Wave diagram | | how pressure waves travel and return |
| Silencer | `muffler` | what a silencer keeps back |
| Report | `report` | everything in one printable file |

`gascoustic study --help` (and so on) lists all options of a command.

## How to name things

* **A setting** is named by the way through the description: `engine.bore`,
  `exhaust.headers.primary.length`, `exhaust.system[2].muffler.shell` (counting starts at 0).
  `*` stands for anything: `parts.iv*.opens`. In the window, just type part of the name.
* **A live control** has a plain name: `rpm`, `throttle`, `spark`, `lambda`.
* **Values**: `engine.bore=84:88:2 mm` means from 84 to 88 in steps of 2; `84:88/5 mm` means five
  values; `rpm=2000,4000,6000` is a list.
* **A result**: `torque`, `power`, `bmep`, `bsfc`, `ve`, `pmax`, `knock`, `spark`, `ca50`; `dba`, `spl`,
  `sone` at a microphone (`dba@tailpipe_mic`; without a name the first one); `order2` for an engine
  order; `exhaust1:30mm:temperature:max` for anything a probe can measure
  (`mean`, `min`, `max`, `swing`, `rms`).

## Parameter study

    gascoustic study i4_2.0 --vary "engine.bore=84:88:2 mm" --vary rpm=2000:6000:1000 --read torque dba -o study.csv

runs 15 simulations. `--plan one --vary engine.compression_ratio --vary exhaust.headers.primary.length`
changes one setting at a time by 10 % up and down and tells you which one matters more.
`--plan random --points 80` spreads points evenly when there are many settings. With `--store study.json`
an interrupted study continues where it stopped.

## Optimiser

    gascoustic optimise i4_2.0 --vary "exhaust.headers.primary.length=250:900 mm" --goal "max torque at rpm=3000:6000:1000" -o better.yaml

Goals: `max X`, `min X` (mean over the listed speeds; `max worst X` for the worst speed), limits
`X <= 95`, `power >= 100 kW at rpm=6000`, and targets `torque ~ 120 Nm`. A design that keeps all limits
always beats one that does not. If the result sits at the edge of its range, the tool says so; widen it.
The search method is CMA-ES with restarts, followed by a Nelder-Mead fine search.

## Fit to measurements

    gascoustic calibrate mine.yaml --data dyno.csv --fit "engine.friction.constant=0.2:0.7 bar" --fit engine.intake_valves.cd=0.6:0.9 -o fitted.yaml

Without `--fit` the data are only compared. Files that can be read:

* **CSV or text tables** with a column of engine speed, crank angle (0 = firing dead centre) or time, and
  at least one measured column. Units may stand in the heading (`Torque [lb-ft]`) or in a line below it.
  Semicolons, tabs, decimal commas and comment lines are understood. Common names are recognised;
  others can be explained with `--column "T3=exhaust1:30mm:temperature [degC]"`.
* **WAV recordings** at constant speed (`--at rpm=4000`). Only the pattern of the engine orders is
  compared, because the level of a recording is usually unknown.

The answer says how certain each value is and names settings the data cannot tell apart. A single
reading that contradicts all others is left out, and you are told which. **A good fit shows that the model
can reproduce your data, not that it is right.** Keep some measurements back and check against them.
In the window, files may be up to 3 MB; the command has no limit.

## Pipe from CAD

    gascoustic import-pipe primary.stl --unit mm

Export the *inside* of one pipe, with square-cut or open ends. Bends and tapers are fine; manifolds have to
be imported branch by branch. In the window you can put the shape straight into the model.

## Cylinder analysis

    gascoustic analyse i4_2.0 --rpm 3000 -o cylinder.csv

With `--trace measured.csv` it analyses the pressure of a real engine instead, using trapped mass and
residual gas of the simulation. The burn rate comes from the energy balance with real gas properties,
dissociation and Woschni's wall heat transfer.

The exhaust gas is an **estimate**: carbon monoxide, hydrogen and oxygen as the equilibrium that freezes at
1700 K, nitrogen oxides by the Zeldovich mechanism (good for trends; expect a factor of about 1.5),
hydrocarbons only roughly. For diesels only carbon dioxide and oxygen are given.

## Silencer

    gascoustic muffler i4_2.0 --rpm 3000 --without muffler

*Transmission loss* is the part of the sound power the silencer itself keeps back. It is calculated in
under a second, with the gas temperatures and flow at the given speed. `--without muffler` also runs the engine
with plain pipe in its place and shows the difference at the microphone, which is what you will hear. Above
the frequency that is printed, sound no longer travels as a plane wave and nothing is shown.

## Noise, maps, waves, comparison, report

    gascoustic noise v8_crossplane --rpm 1000:6500:250 -o waterfall.svg
    gascoustic map i4_2.0 --read bsfc ve -o map.svg
    gascoustic compare i4_2.0 mine.yaml --read torque dba
    gascoustic report i4_2.0 -o report.html

Loudness follows ISO 532-1 (Zwicker), sharpness DIN 45692. The report contains curves, pressure and
burn rate, energy balance, waves, noise, all dimensions, and a plausibility check that points out numbers no
real engine reaches. It is one file; print it from the browser for a PDF.

## The two live tools

They take every sample from the running simulation and draw in a thread of their own, as fast as the screen
shows pictures. The pressure-volume diagram needs a pressure probe in the cylinder and offers to place
one. The spectrogram can run the engine through all speeds: engine orders fan out from the corner,
resonances of the pipes stay upright.

## Checked against known answers

| Tool | Check | Result |
| --- | --- | --- |
| Optimiser | four mathematical functions with known optima, 8 starts each | error below 0.000002 |
| Optimiser | single 450 cc, two pipe and valve settings, against a grid of 63 designs | 44.73 against 44.66 Nm |
| Calibration | valve flow and combustion efficiency from noisy synthetic data with one wrong reading and a pressure trace | 0.698 (true 0.700), 0.921 (0.920); wrong reading found |
| Calibration | friction in the same case | 0.51 bar (true 0.55), so weakly determined |
| Calibration | 95 % intervals, 300 random data sets | true value inside in 93 to 100 % |
| Burn rate | from pressure alone, against the simulation's own burn | within 3 % during, 0.1 % at the end |
| Energy balance | against the enthalpy flowing through the valves | closes to 0.2 % of the fuel |
| Transmission loss | expansion chamber, exact formula | within 0.02 dB |
| Transmission loss | perforated and packed tubes, against the time-domain solver | 0.8 dB packed; 2.9 dB unpacked, shrinking to 0.65 dB as that solver's grid is refined four times |
| Loudness | ISO 532-1 test signals (three tones, pink noise) | within 1 % (5 % allowed) |
| Pipe from CAD | generated bent, tapered, oval and helical pipes | length within 0.04 %, area within 0.4 % on average |

## Limits

* Every result is as good as the simulation behind it; no tool adds accuracy.
* The straight-line effects of a study are a summary; the text says when they do not fit.
* Transmission loss leaves out the convection of sound by the flow (a few per cent at usual speeds)
  and flow noise. The difference at the microphone includes both.
* Loudness tables end at 120 dB per third octave.
* The hydrocarbon figure and the diesel exhaust are no basis for emission work.
