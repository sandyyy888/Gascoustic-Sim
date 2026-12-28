# Describing an experiment

Everything is one YAML file. Start from an example and change it:

```
gascoustic presets                      # list the examples
gascoustic new i4_2.0 mine.yaml         # copy one
gascoustic gui mine.yaml                # open it
```

In the window, *Edit description* shows the same text. Probes you place and walls you draw are
written into it, so *Download file* always gives you the complete experiment.

**Units** are allowed everywhere: `86 mm`, `3.4 in`, `1.2 bar`, `15 psi`, `90 degC`, `2 L`, `13 cm2`,
`40 deg`, `3000 rpm`, `250 Nm`, `30 %`. A number without a unit is SI (metre, pascal, kelvin,
second); angles are in degrees. `barg` and `psig` are above atmospheric. A misspelled setting is an
error with a suggestion, never silently ignored.

A file describes one of three things:

| Top-level key | What it is | Solver |
| --- | --- | --- |
| `engine:` | an engine with its intake and exhaust | 1D |
| `pipes:`, `nodes:`, `holes:` | any network of pipes, volumes and openings: instruments, resonators, shock tubes | 1D |
| `field:` | a two-dimensional region of gas with walls of any shape | 2D |

## Settings for every 1D experiment

```yaml
name: My engine
description: Shown in the window.
ambient: {pressure: 1.013 bar, temperature: 25 degC, humidity: 40 %}
simulation:
  rate: 48 kHz          # time and space resolution of recordings; cost grows with its square
  cfl: 0.92             # fraction of the largest stable time step
  loss_modes: 6         # 4, 6 or 8: accuracy of losses at pipe walls (default: engines 4, others 6)
  flow_noise: 1.0       # strength of the turbulence noise of the exhaust jet; 0 switches it off
  turbulent_mixing: true
  duration: 3 s         # default length of `gascoustic render`
  warmup: 0.5 s         # simulated but not recorded
  seed: 1               # same seed, same result
probes:
  - {id: port, pipe: exhaust1, x: 30 mm, quantity: pressure, label: Exhaust port 1}
  - {id: middle, pipe: tailpipe, x: 50 %, quantity: velocity}
  - {id: inside, node: cyl1, quantity: temperature}
microphones:
  - {id: rear, distance: 0.5 m, angle: 45 deg}               # from the origin; exhaust points along +x
  - {id: tail, near: tailpipe, distance: 1 m, angle: 30 deg} # relative to one opening
  - {id: road, position: [7.5 m, 2 m, 1.2 m], ground: -0.3 m} # with an acoustic mirror below
automation:                                                   # controls that move by themselves
  - {at: 1 s, control: throttle, value: 1, over: 0.2 s}
```

Probe quantities: `pressure`, `sound` (pressure without its mean), `temperature`, `density`,
`velocity`, `mach`, `mass_flow`, `total_pressure`, `dynamic_pressure`, `sound_speed`, `reynolds`,
`gas1`, `gas2` (mass share of the second and third gas; in engines burned gas and fuel vapour).

`gascoustic info FILE` prints every pipe, node, control and sound source a file expands to.

## Engines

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
divides a line again. For plumbing the builder does not know, add a `network:` block with the
`nodes`, `pipes`, `holes` and `perforations` described next; its pipes may attach to any node of the
engine.

## Free networks

```yaml
gas: [air, helium]           # one gas, a mixture {N2: 0.8, O2: 0.2}, or a list of up to three gases
nodes:
  tee: junction              # pipes meet here without storing gas
  jar: {type: volume, volume: 1 L, pressure: 2 bar, temperature: 20 degC, gas: helium, wall_temperature: 20 degC, heat_loss: 0.5}
  lungs: {type: atmosphere, blow: {control: blow, pressure: 5 kPa, initial: 0.6}}
pipes:
  - id: bore
    from: tee                # a node, open, flanged or closed
    to: {node: jar, opening: {diameter: 8 mm, control: tap, initial: 1}, loss: 0.5}
    length: 600 mm
    diameter: [19 mm, 17 mm] # one value, evenly spaced values, or profile: [[x, d], ...]
    channels: 1              # number of identical parallel pipes
    wall_temperature: ambient    # ambient, adiabatic or a temperature
    roughness: 5 um
    friction: 1.0            # factors on wall friction, acoustic wall loss and heat transfer
    acoustic_loss: 1.0
    heat: 1.0
    bends: 90 deg
    packing: 0               # flow resistance of absorbing material inside, Pa s/m2
    cell: 5 mm               # fixes the grid instead of deriving it from the rate
    initial: {pressure: [[0 m, 2 bar], [0.6 m, 1 bar]], temperature: 293 K, velocity: 0, gas: [[0 m, air], [0.3 m, helium]]}
    path: [[0 m, 0 m], [0.3 m, 0.1 m]]   # only for the drawing
  - {id: core, from: tee, to: open, length: 300 mm, diameter: 50 mm}
  - {id: shell, from: closed, to: closed, length: 300 mm, diameter: 90 mm, packing: 9000}
holes:                       # short openings: tone holes, orifices, necks, leaks
  - {id: hole1, from: tee, to: open, diameter: 7 mm, length: 4 mm, control: hole1, initial: 0}
  - {id: neck, from: jar, to: flanged, area: 3 cm2, length: 50 mm, end_correction: 0.85}
perforations:                # two pipes side by side with a perforated wall between them
  - {a: core, b: shell, start_a: 0 mm, start_b: 0 mm, length: 300 mm, porosity: 0.2, hole: 3 mm, thickness: 1.5 mm}
```

Two kinds of hole make sound by themselves:

```yaml
holes:
  - id: mouth_hole           # an air jet across an edge: flutes, organ pipes, bottles, whistles
    from: tee
    to: open
    area: 60 mm2
    length: 5 mm
    jet: {control: breath, lip_control: lip, pressure: 500 Pa, window: 7.5 mm, height: 1 mm, offset: 0.1 mm, turbulence: 0.02}
  - id: reed                 # a spring flap the breath moves: clarinet (negative lift), lips (positive)
    from: lungs
    to: tee
    area: 12 mm2
    length: 2 mm
    reed: {frequency: 2400 Hz, damping: 0.25, rest: 0.75 mm, lift_per_pascal: -1.25e-7, width: 13 mm, max_lift: 1.2 mm}
```

Playable notes set several controls at once, and a tune is a list of notes with durations in seconds:

```yaml
notes:
  D4: {hole1: 0, breath: 0.65, lip: 1.0}
  E4: {hole1: 1, breath: 0.71, lip: 1.0}
score: [[D4, 0.4], [E4, 0.8]]
```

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
