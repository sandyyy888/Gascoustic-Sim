# Describing an experiment

Everything is one text file (YAML). You rarely need to write it: the window builds it while you drag parts. But it is
handy for exact work, for comparing versions and for scripts.

```
gascoustic presets                      # list the examples
gascoustic new mine.yaml --cylinders 6 --layout v --induction turbo     # a complete engine to start from
gascoustic new mine.yaml --from flute   # or a copy of an example
gascoustic check mine.yaml              # look for mistakes
gascoustic gui mine.yaml                # open it
```

**Units** are allowed everywhere: `86 mm`, `3.4 in`, `1.2 bar`, `15 psi`, `90 degC`, `2 L`, `13 cm2`, `40 deg`, `3000 rpm`, `250 Nm`,
`30 %`. A number without a unit is SI (metre, pascal, kelvin, second); angles are in degrees. `barg` and `psig` are above
atmospheric. A misspelled setting is an error with a suggestion, never silently ignored.

A file describes one of three things:

| Top-level key | What it is |
| --- | --- |
| `parts:`, `pipes:`, `links:` | any machine or instrument made of parts: what the window shows |
| `engine:`, `intake:`, `exhaust:` | the short form for a normal engine |
| `field:` | a two-dimensional region of gas with walls of any shape |

## Parts, pipes and links

```yaml
name: Pumped bottle
variables: {neck: 40 mm, bore: "=neck/2"}        # numbers with a name; =... is a formula
parts:
  bottle: {type: volume, at: [300, 300], volume: 2 L}
  tap: {type: flap, at: [100, 200], diameter: "=bore", open: 0.5}
  air: {type: supply, at: [-200, 200], pressure: 0.3 bar}
  siren: {type: orifice, at: [500, 200], diameter: 8 mm}
pipes:
  feed: {from: air.port, to: tap.in, length: 0.8 m, diameter: "=bore"}
  neck: {from: tap.out, to: "bottle.port:0.25", length: "=neck*3", diameter: "=bore"}
  out: {from: "bottle.port:0.6", to: siren.in, length: 300 mm, diameter: 20 mm}
  tail: {from: siren.out, to: [700, 200], length: 200 mm, diameter: 20 mm}     # a free end is open to the air
links:
  - [vane.tip, feed@50%]                          # a sensor halfway along a pipe
  - [vane.out, rule.a]                            # its value (in Pa) goes into a formula
  - [rule.out, tap.position]                      # and the result moves the tap
probes:
  - {id: inside, part: bottle, quantity: pressure}
  - {id: jet, pipe: tail, x: 50 %, quantity: velocity, label: Speed in the tail}
microphones:
  - {id: near, distance: 0.5 m, angle: 30 deg}
simulation: {rate: 24 kHz}
```

```yaml
parts:
  vane: {type: sensor, at: [0, 60], quantity: pressure}
  rule: {type: math, at: [60, 60], formula: "1 - (a - 101325) / 30000"}      # closes the tap as the pressure rises
```

* `parts`: every part has a name of your choice, a `type` and `at`, its place on the drawing. All types and settings are in
  [PARTS.md](PARTS.md). `turn: 90`, `flip: true` and `label` are for the drawing only.
* `pipes`: `from` and `to` are a connection (`part.port`), a free end `[x, y]`, or a place on another pipe (`pipe@30%`, `pipe@120 mm`).
  Where ports sit along an edge, a number says where: `head:0.2`, `port:0.6`. The length is what you write; how the pipe is
  drawn does not matter.
* `links` join two ports without a pipe: shafts, mounted parts (plugs, valves, sensors), signals, and parts bolted together.
* `variables` can be used in every setting with `=`. Allowed: `+ - * / **`, brackets, `sqrt`, `sin`, `min`, `max` and so on.

## Settings for every 1D experiment

```yaml
name: My engine
description: Shown in the window.
ambient: {pressure: 1.013 bar, temperature: 25 degC, humidity: 40 %}
simulation:
  rate: 48 kHz          # time and space resolution of recordings; cost grows with its square
  cfl: 0.92             # fraction of the largest stable time step
  loss_modes: 6         # 4, 6 or 8: accuracy of losses at pipe walls (default: engines 4, others 6)
  flow_noise: 1.0       # strength of all turbulence noise; 0 switches it off
  engine_noise: 1.0     # combustion, knock, valves and piston slap heard through the block
  shell_noise: 1.0      # sound that comes through the walls of pipes and mufflers
  turbulent_mixing: true
  duration: 3 s         # default length of `gascoustic render`
  warmup: 0.5 s         # simulated but not recorded
  seed: 1               # same seed, same result
probes:
  - {id: port, pipe: exhaust1, x: 30 mm, quantity: pressure, label: Exhaust port 1}
  - {id: middle, pipe: tailpipe, x: 50 %, quantity: velocity}
  - {id: inside, part: cyl1, quantity: temperature}
microphones:
  - {id: rear, distance: 0.5 m, angle: 45 deg}               # from the origin; exhaust points along +x
  - {id: tail, near: tailpipe, distance: 1 m, angle: 30 deg} # relative to one opening
  - {id: road, position: [7.5 m, 2 m, 1.2 m], ground: -0.3 m} # with an acoustic mirror below
automation:                                                   # controls that move by themselves
  - {at: 1 s, control: throttle, value: 1, over: 0.2 s}
```

Probe quantities in pipes: `pressure`, `sound` (pressure without its mean), `temperature`, `density`, `velocity`, `mach`, `mass_flow`,
`total_pressure`, `dynamic_pressure`, `sound_speed`, `turbulence`, `reynolds`, `gas1`, `gas2` (mass share of the second and third gas; in
engines burned gas and fuel vapour). Parts offer more, for example the lift of a valve or the speed of a turbo: see *Can be
measured* in [PARTS.md](PARTS.md).

Live controls are named after the part and its setting: `flap1.open`, `intake_cam.shift`. An engine also has `rpm`, `throttle`, `load`,
`spark`, `lambda`, `limit`, `ign`, `fuel`, `starter`. `gascoustic info FILE` prints everything a file contains.

**Instruments** can carry fingerings and a tune:

```yaml
notes:
  D4: {air.level: 0.2}
  A4: {air.level: 1}
score: [[D4, 0.4], [A4, 0.4], [null, 0.2]]        # name and seconds; null is a rest
```

## The short form for engines

A normal engine needs only a few lines. The program unfolds them into the same parts, pipes and links you would have
placed by hand (cylinder `cyl1`, valves `iv1` and `ev1`, pipes `intake1`, `exhaust1`, `tailpipe`, ...). Once you change the model
in the window, it is kept in the long form. `gascoustic unfold FILE` shows it.

```yaml
engine:
  type: four-stroke          # four-stroke, two-stroke, rotary
  layout: inline             # inline, v, vr, w, flat, radial: sets default order, banks and drawing
  cylinders: 4
  bore: 86 mm
  stroke: 86 mm
  rod: 145 mm
  pin_offset: 0 mm
  compression_ratio: 10.5
  firing_order: [1, 3, 4, 2]
  firing_intervals: [180, 180, 180, 180]   # degrees after each cylinder in the order; adds up to 720
  banks: [[1, 2, 3, 4]]                    # which cylinders share an exhaust side
  fuel: gasoline             # gasoline, e10, e85, ethanol, methanol, methane, propane, hydrogen,
                             # ammonia, isooctane, diesel, or {species: moles}
  octane: 95                 # for the knock index
  redline: 7000 rpm
  idle: 850 rpm
  inertia: 0.17 kgm2
  tolerance: 0.015           # random spread between cylinders; 0 makes them identical
  intake_valves:  {count: 2, diameter: 33 mm, lift: 9.5 mm, opens: 12 deg, closes: 50 deg, cd: 0.75, profile: 1.6}
  exhaust_valves: {count: 2, diameter: 28 mm, lift: 9.0 mm, opens: 50 deg, closes: 14 deg, cd: 0.72, profile: 1.6}
  combustion:
    model: flame             # flame, wiebe, diesel, none
    spark: auto              # auto, or an angle before top dead centre
    ca50: 8 deg              # auto aims for half of the fuel burned this long after top dead centre
    lambda: 0.9              # 1 = exactly enough air
    fueling: port            # port, direct, premixed (carburettor)
    turbulence: 1.0          # how turbulent the charge is (tumble, squish): faster or slower flame
    flame_travel: 1.0        # above 1 for a spark plug at the edge of the chamber
    variation: 0.03          # cycle-to-cycle variation
    efficiency: 0.97         # share of the fuel that burns
    # wiebe: delay, duration, shape;   diesel: injection (deg before TDC), duration
  walls: {head: 490 K, piston: 530 K, liner: 420 K, heat_factor: 1.0}
  friction: {constant: 0.35 bar, pressure_factor: 0.005, speed: 9000, speed_squared: 90}
run: {mode: dyno, rpm: 3000 rpm, throttle: 1.0, load: 0 Nm}   # dyno holds the speed, free lets it rev
```

Valve angles are given the way cam cards do: intake opens before top and closes after bottom dead
centre, exhaust opens before bottom and closes after top. Negative numbers are allowed.

**Two-stroke** (`type: two-stroke`) has ports instead of valves:

```yaml
engine:
  type: two-stroke
  cylinders: 1
  bore: 54 mm
  stroke: 54.5 mm
  compression_ratio: 14
  crankcase_compression: 1.45
  exhaust_port: {opens: 86 deg, width: 47 mm, cd: 0.75}       # after top dead centre
  transfer_ports: {opens: 116 deg, width: 125 mm, cd: 0.72, duct_length: 90 mm, duct_diameter: 33 mm}
  scavenging: 0.55           # 0: fresh and burned gas mix at once, 1: fresh gas pushes burned gas out
intake:
  runner: {length: 100 mm, diameter: 39 mm}
  throttle: 39 mm
  reed: {area: 13 cm2, frequency: 330 Hz, lift: 9 mm, full_open_pressure: 6 kPa}
```

**Rotary** (`type: rotary`): `rotors`, `eccentricity`, `radius`, `width`, `chamber_volume`,
`compression_ratio`, `rotor_phases`, and `intake_port` / `exhaust_port` with `opens`, `closes`, `area`,
`cd`, `ramp`.

### Intake

```yaml
intake:
  type: plenum               # or individual: one throttle and bellmouth per cylinder
  runner: {length: 330 mm, diameter: 40 mm, entry_loss: 0.1}   # diameter may be a list: a taper
  plenum: 2.5 L
  shared_plenum: true        # false: one per bank
  throttle: 60 mm
  duct: {length: 400 mm, diameter: 68 mm}
  airbox: 7 L                # 0 leaves it out
  snorkel: {length: 200 mm, diameter: 68 mm}
  boost: 1.1 bar             # optional ideal supply of compressed air (no turbine, no lag)
  charge_temperature: 45 degC
```

### Exhaust

```yaml
exhaust:
  port: {length: 70 mm, diameter: 36 mm, wall_temperature: 480 K}
  headers:
    style: 4-2-1             # 4-1, 4-2-1, log, individual, custom (follows groups); "4" stands for all cylinders of a bank
    primary: {length: 380 mm, diameter: 40 mm, lengths: [380 mm, 400 mm, 390 mm, 410 mm]}  # lengths: one per cylinder
    secondary: {length: 350 mm, diameter: 46 mm}
    groups: [[1, 4], [2, 3]] # which primaries meet first
    merge_angle: 15 deg
  system:                    # any number of elements, from the collector to the tailpipe
    - catalyst: {length: 100 mm, diameter: 110 mm, cpsi: 400}
    - pipe: {length: 1.3 m, diameter: 57 mm, bends: 90 deg}
    - resonator: {volume: 1.5 L, neck_diameter: 35 mm, neck_length: 50 mm}
    - quarter_wave: {length: 500 mm, diameter: 50 mm}
    - muffler: {type: absorptive, length: 450 mm, shell: 150 mm, core: 57 mm, porosity: 0.3, hole: 3.5 mm, packing: 9000}
    - muffler: {type: chamber, length: 400 mm, shell: 180 mm, chambers: 2, tube: 60 mm, tube_length: 60 mm, extend_in: 50 mm, extend_out: 50 mm}
    - pipe: {length: 500 mm, diameter: 57 mm}      # the last one must be a pipe
```

Any pipe can have a shape instead of a diameter: `profile: [[0 mm, 41 mm], [190 mm, 44 mm], ...]`.
With two banks every element is applied to both sides; `x_pipe: {length, angle}`,
`h_pipe: {length, diameter}` and `y_pipe: {length, angle}` connect them, and `split: {count: 2}`
divides a line again. Anything else: add `parts:`, `pipes:` and `links:` to the file; they are added to the engine and may connect to any of its parts.

## 2D fields

```yaml
gas: air
ambient: {pressure: 1.013 bar, temperature: 20 degC}
field:
  x: [0 mm, 420 mm]
  y: [-90 mm, 90 mm]
  cell: 1 mm                 # half the cell: four times the cells, eight times the work
  axisymmetric: false        # true: y is the radius, y = 0 the axis; the result is truly round
  borders: {left: open, right: open, top: wall, bottom: wall}   # open, wall or axis
  walls:                     # drawn in order; gas: true cuts an opening into earlier walls
    - {x: [0 mm, 90 mm], y: [20 mm, 23 mm]}
    - {shape: circle, center: [50 mm, 0 mm], radius: 10 mm}
    - {shape: ring, center: [50 mm, 0 mm], radius: 20 mm, inner_radius: 18 mm}
    - {shape: polygon, points: [[0 mm, 0 mm], [10 mm, 0 mm], [5 mm, 8 mm]]}
    # shape: outside with points makes everything outside the outline a wall
    - {shape: line, points: [[0 mm, 60 mm], [230 mm, 0 mm]], thickness: 38 mm, gas: true}
  initial:                   # the state at the start
    - {x: [0 mm, 45 mm], y: [0 mm, 20 mm], pressure: 2.5 bar, temperature: 900 K, velocity: [0 m/s, 0 m/s], dye: 1}
    - {pulse: {center: [100 mm, 0 mm], overpressure: 1 kPa, width: 5 mm}}
  sources:                   # cells whose state is prescribed
    - {x: [0 mm, 2 mm], y: [0 mm, 22 mm], velocity: [25 m/s, 0 m/s], overpressure: 0 Pa, temperature: 250 degC,
       signal: train, frequency: 220 Hz, plane_wave: true, dye: 1, label: Exhaust pulses}
  viscosity: 1.0             # factor on the real viscosity
  no_slip: true              # gas sticks to walls
  sponge: 24                 # cells of absorbing layer at open borders
  cfl: 0.8
  show: pressure             # pressure, velocity, vorticity, schlieren, temperature, dye
  duration: 2 ms
probes:
  - {id: a, at: [90 mm, 37 mm], quantity: sound, label: In the pipe}
```

Source signals: `steady` (with `ramp`), `sine`, `noise`, `train` (steep puffs, like an exhaust) with
`frequency`, and `pulse` with `duration`. `plane_wave: true` adds the pressure that belongs to the
velocity, so the source launches a wave instead of a jet. Probe quantities: `sound`, `pressure`,
`velocity`, `velocity_x`, `velocity_y`, `temperature`, `density`.

More settings (second gas, wind, smooth walls, turbulence, forces) and all checks: [parts/2d.md](parts/2d.md).
