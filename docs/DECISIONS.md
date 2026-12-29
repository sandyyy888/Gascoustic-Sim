# Decisions, and why

None of these locks you in: each one can be changed later without starting over. Nothing was judged
critical enough to stop and ask.

## The workbench

| Decision | Reason | What was given up |
| --- | --- | --- |
| **Everything is parts, pipes and links** | One description for the drawing, the text file and the physics. A library file defines each part once; the sidebar, the settings panel, the checks, the reference and the tests are all made from it. | The older free form with `nodes:` and `holes:` is gone; the program says so and points to the guide. |
| **The board is also the live view** | You see what a change does where you make it. Edits rebuild the solver in about a tenth of a second and carry the state of the gas over, so the engine runs on. | |
| **Nothing is forbidden, everything is explained** | You asked for machines "which normally would not exist". Only things without meaning are refused (a shaft on a gas port), with the reason. Every part is tested alone, between pipes and in random chains. | A strange machine may simply not run. That is an answer, not an error. |
| **The short form for engines stays** | Ten lines are easier to write and to compare than two hundred. It unfolds into parts. | |
| **Drawn length is not real length** | Pipes are bent in space; a drawing to scale would be unreadable. | |

## New physics

* **Compressors from wheel size, not from invented maps.** Makers rarely publish maps as data. A mean-line model gives a usable map from the diameters; a measured one can be typed in.
* **Turbulence as one transported quantity (k).** Enough to drive mixing, flame, heat transfer and flow noise, cheap enough for real time. Resolving eddies would need a
  supercomputer.
* **Flow noise goes into the gas equations**, not on top of the sound, so that a muffler treats it like any other sound.
* **The block's sound uses measured attenuation without a fitted factor.** It then hits the published 75 and 90 dB(A) at 1000 and 3000 rpm within 1.3 dB, and is 6 dB low at 6000
  because bearings and gears are missing. We left it so.
* **Knock now has consequences.** Before, it was only shown. Now the end gas explodes and the ignition retreats, as with a knock sensor.
* **Muffler in three dimensions as linear acoustics on a coarse lattice.** Real-time, and right where plane-wave theory is 15 dB off.
* **We did not adjust anything after the blind test**, except for one effect that belongs there anyway (hot intake ports, 1.3 % less filling).

## Speed

* **No reference counting in the kernels.** Numba counts references to arrays with atomic operations. Switching that off (the kernels never allocate) made the solver almost twice as fast. With all the
  new physics it is faster than before.

## The big ones

| Decision | Reason | What was given up |
| --- | --- | --- |
| **Gas is a continuum, not particles** | One cylinder holds about 10²² molecules. At these densities and sizes (Knudsen number about 10⁻⁶) their average obeys the Navier–Stokes equations to far more digits than any measurement. Even the largest particle simulations ever run are about nine orders of magnitude short of one cylinder. | Nothing you could hear or measure. Particles would matter in a vacuum chamber or in gaps thinner than a micrometre. |
| **Two solvers** instead of one | Pipes are long and thin, so sound in them is a plane wave: a 1D solver is exact enough and runs in real time. A 2D solver shows what 1D cannot: jets, vortices, shock patterns, the inside of a muffler. | 2D runs in slow motion. A full 3D engine would need a cluster for days per second of sound. |
| **The processor does the 1D work, the graphics card is optional** | An engine is a few hundred cells advanced 20,000 to 100,000 times per second, one step after the other. Sending each tiny step to a GPU costs more than computing it. 2D fields have 10⁵ to 10⁶ cells per step, which is what GPUs are good at. | No GPU speed-up for the live engine view. |
| **Sound is computed, never sampled** | You asked for first principles. The microphone hears the flow leaving the openings. Programs like engine-sim shape simplified pulses with *recorded* impulse responses, which sounds full but cannot tell you what a different pipe would do. | Room sound is missing, so it can sound barer than a game. |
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
* **Small random differences between cylinders** (1.5 %) and between cycles (3 %). Real engines have
  them and they give the sound its texture. Set `tolerance` and `variation` to 0 for a perfect one.
* **Rotary port timing is estimated.** Mazda published the R26B's dimensions, torque and power, but
  not the port details. With estimated ports the simulation gives about 530 Nm and 510 kW against 608 Nm
  and 515 kW.

## Using it

* **YAML files with units and spell-checking.** Readable, easy to share, and a typo is an error with a
  suggestion instead of a silently ignored line.
* **What you place by hand is written into the file**, probes and drawn walls included.
* **Graphs, spectrum and figures refresh with every picture your screen can show**: 60, 120, 144 or
  240 per second. The simulation delivers every sample of every probe in blocks of 5 ms (200 per
  second), and the curves are drawn by a thread of their own, so menus and dialogs cannot slow them
  down. The header shows the rate that is really reached. Measured on a computer *without* any
  graphics chip and a 240 Hz screen: about 200 per second at rest, 140 to 185 while parts are dragged or the board is zoomed, about 1 ms of work per picture. A window cannot show more pictures than the screen: on a
  60 Hz laptop display the limit is 60, and browsers reduce it further in battery-saving mode.
* **The sound never waits for the simulation.** A user's recording showed silence twice a second: their laptop reached 42 % of real time, and the player paused whenever its reserve was used up. Now it goes back
  by whole engine cycles (or periods of a tone) and blends over at the matching point. Pitch and rhythm stay right; changes take longer. The price: at 42 % each cycle is heard two or three times.
* **One step per sample in the live view.** The grid was so tight that a sample often needed 1.02 to 1.2 steps, which means two. Live cells are now 17 % longer, pipes shorter than a cell count as one cell, and
  steps may use 98 % of the stability limit. Together with a second thread for sound and graphs this halves the load. Full-load torque on the coarsest live grid differs from the fine one by less than 1 % for
  five of seven engines and by 2 to 5 % for two small ones. Recordings and studies keep the old grid.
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

* Every array of the model that compiled code touched was reference-counted, which cost half of the computing time.
* A closed valve resting on its seat was counted as landing at every step, 30 times too loud.
* Fuel on the intake walls had not settled after the warm-up, so everything measured right after it ran lean.
* The crank angle of half-burned fuel was known only to a whole time step, which made the automatic ignition hunt.
* A separate review of the parts, the solver, the live server and the sound, done by an assistant that had not written the code, listed 28 problems, ten of them serious. Examples: a restrictor between
  two pipes created up to 30 % mass, a blower heated its own inlet without limit, brakes pushed a car that rolled backwards, parts bolted to a 3D muffler were ignored, some edits were undone by the
  next rebuild. They are corrected; most have a test in `tests/test_review.py`. One setting that could not be honoured (efficiency of a gear) was removed instead. The review did not cover the 2D solver, the
  engine wizard, long runs or races between the tools and the live view.
* Four settings that the window offered had no effect. A test now looks for such settings.

## Left out on purpose

A real 3D flow calculation, fuel spray, detailed chemistry and certified emissions, vibration of the metal, bearings and gears, reading of STEP files, nested sub-assemblies. Some would not run on a
laptop; none can be faked honestly.
