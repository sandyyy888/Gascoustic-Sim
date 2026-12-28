# Decisions, and why

None of these locks you in: each one can be changed later without starting over. Nothing was judged
critical enough to stop and ask.

## The big ones

| Decision | Reason | What was given up |
| --- | --- | --- |
| **Gas is a continuum, not particles** | One cylinder holds about 10²² molecules. At these densities and sizes (Knudsen number about 10⁻⁶) their average obeys the Navier–Stokes equations to far more digits than any measurement. Even the largest particle simulations ever run are about nine orders of magnitude short of one cylinder. | Nothing you could hear or measure. Particles would matter in a vacuum chamber or in gaps thinner than a micrometre. |
| **Two solvers** instead of one | Pipes are long and thin, so sound in them is a plane wave: a 1D solver is exact enough and runs in real time. A 2D solver shows what 1D cannot: jets, vortices, shock patterns, the inside of a muffler. | 2D runs in slow motion. A full 3D engine would need a cluster for days per second of sound. |
| **The processor does the 1D work, the graphics card is optional** | An engine is a few hundred cells advanced 20,000 to 100,000 times per second, one step after the other. Sending each tiny step to a GPU costs more than computing it. 2D fields have 10⁵ to 10⁶ cells per step, which is what GPUs are good at. | No GPU speed-up for the live engine view. |
| **Sound is computed, never sampled** | You asked for first principles. The microphone hears the flow leaving the openings. Programs like engine-sim shape simplified pulses with *recorded* impulse responses, which sounds full but cannot tell you what a different pipe would do. | Mechanical noise and room sound are missing, so it can sound barer than a game. |
| **Python, with the inner loops compiled by Numba** | You asked for Python. Numba turns the kernels into machine code on your computer, about as fast as C++, and you need no compiler. | The first start takes up to a minute to compile. |
| **The window is a local web page** | Nothing to install, good drawing and audio, works on Windows, macOS and Linux. The server listens on your computer only and refuses requests from other websites. | It opens in Edge or Chrome as an app window, not as a native program. |

## Numerics

* **Scheme of the 1D solver: PPM with sixth-order edges, HLLC flux.** Chosen by measuring four
  candidates. Loss per wavelength at 8 cells per wave: MUSCL 0.22 Np, WENO5 0.056, PPM with
  fourth-order edges 0.032, PPM with sixth-order edges 0.020, the last at about the same speed. For
  sound, low artificial damping matters more than anything else.
* **One flux per step at 92 % of the stability limit**, verified after the fact. Waves near that limit
  are carried almost without error, and a step that turns out too long is repeated.
* **Resolution follows one number**, the solver rate. The cell size comes from the speed of sound in
  each pipe. Double the rate: twice the bandwidth, four times the work. Live, the program picks the
  highest rate your computer manages.
* **Double precision** in 1D. A quiet flute is 0.01 Pa on top of 101,325 Pa; single precision would
  add audible noise. The 2D solver stores differences from the atmosphere instead, so single
  precision works on the GPU.
* **Walls: relaxation modes** instead of the exact history integral (which would need the whole past
  of every cell) or a constant loss (which gets the treble wrong).
* **Junctions without volume.** A first version gave each junction a small volume and reflected 8 % of
  every pulse; the final one is acoustically invisible between equal pipes.

## Physics

* **Gas properties from NASA polynomials and kinetic theory**, with dissociation. Fixed heat
  capacities would put combustion temperatures hundreds of degrees off.
* **Combustion with textbook models** (flame entrainment, Wiebe, diesel delay, Woschni, Chen–Flynn).
  These are the industry's standards for this kind of program. Detailed chemistry in 3D is not
  possible on a laptop.
* **Ignition tunes itself** to the efficient timing at each speed, as a calibrated engine control unit
  would, unless you set an angle.
* **Knock is shown but not acted on**, so that you see a bad setup instead of a silently corrected one.
* **Small random differences between cylinders** (1.5 %) and between cycles (3 %). Real engines have
  them and they give the sound its texture. Set `tolerance` and `variation` to 0 for a perfect one.
* **Turbulence noise is added statistically.** It is the only sound that is not resolved; without it,
  exhausts at high load sound too clean.
* **Boost is an ideal supply.** A real turbocharger needs compressor and turbine maps that
  manufacturers do not publish; a made-up one would only look accurate.
* **Rotary port timing is estimated.** Mazda published the R26B's dimensions, torque and power, but
  not the port details. With estimated ports the simulation gives 545 Nm and 497 kW against 608 Nm
  and 515 kW.

## Using it

* **YAML files with units and spell-checking.** Readable, easy to share, and a typo is an error with a
  suggestion instead of a silently ignored line.
* **What you place by hand is written into the file**, probes and drawn walls included.
* **Graphs, spectrum and figures refresh with every picture your screen can show**: 60, 120, 144 or
  240 per second. The simulation delivers every sample of every probe in blocks of 5 ms (200 per
  second), and the curves are drawn by a thread of their own, so menus and dialogs cannot slow them
  down. The header shows the rate that is really reached. Measured on a computer *without* any
  graphics chip: 240 per second on a 240 Hz screen, 0.7 ms of work per picture, and a moved slider
  shows in the figures after 14 to 18 ms. A window cannot show more pictures than the screen: on a
  60 Hz laptop display the limit is 60, and browsers reduce it further in battery-saving mode.
* **The coloured machine view may be slow, the graphs may not.** The machine is redrawn about 16 times
  per second from one captured cycle per second, replayed like under a timing light, because at
  3000 rpm the real motion is a blur.
* **Colour is reserved for the gas and the probes.** Blue is below, red above ambient pressure;
  everything made of metal is grey.
* **Default microphone 0.5 m from the tailpipe at 45°**, the usual position for stationary exhaust
  tests. The levels shown are true decibels for that place.
* **Automatic gain for listening only.** Real levels range from a flute to 130 dB next to a race car.
  Files can be written with a fixed scale (`--full-scale`), so recordings stay comparable.

## Found and fixed by checking

Worth knowing, because each of these produced plausible-looking results before a check caught it:

* The compiled health check could not see broken numbers (NaN), because Numba passed a "fast maths"
  switch on to it. A broken simulation would have gone unnoticed.
* Two-strokes trapped far too hot a charge and lost a quarter of their power, because the outgoing
  gas had the composition of burned gas but the average temperature.
* Two-stroke fuel consumption counted only the fuel that was burned, not what escaped through the
  exhaust port.
* Density probes in cylinders ignored the volume of the molecules themselves (1.5 % off).

## Left out on purpose

Turbochargers with maps, valve float, oil and coolant circuits, gearbox and vehicle, vibrating pipes
and panels, detailed chemistry and emissions, 3D. Some could follow (a turbocharger with your own
maps would be the most useful), others would not run on a laptop.
