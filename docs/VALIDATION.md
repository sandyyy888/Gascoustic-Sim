# How well does it agree with reality?

`gascoustic validate` repeats every comparison below on your computer in about a minute (the first
time a little longer). The same checks are part of the test suite. The tables were written by
`gascoustic validate --markdown`.

In short:

* **Against exact solutions** (shocks, sound in pipes, mufflers, choked flow) errors are mostly below
  0.3 %. The largest is 5 % too much damping of a 4 kHz tone on a 4 mm grid; it shrinks with the cell
  size. Mass and energy are conserved to the last digit.
* **Against real engines**, blind and without any adjustment: one engine 13 to 16 % too strong with the right shape of the curve; another within 10 % up to 3000 rpm and far off
  above. See [the blind test](#the-blind-test-with-two-real-engines).
* **Extreme states** stay stable, but are less exact: with a pressure ratio of 100,000 at 5000 K the
  shock arrives 4 % early.

## Results

### Properties of air

Reference: speed of sound: Cramer 1993; viscosity and conductivity: CRC Handbook.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| speed of sound at 20 °C | 343.2 m/s | 343.2 m/s | +0.01 % | 0.1 % |
| viscosity at 300 K | 18.67 µPa s | 18.6 µPa s | +0.36 % | 2 % |
| heat conductivity at 300 K | 25.46 mW/m K | 26.2 mW/m K | -2.84 % | 10 % |
| viscosity at 600 K | 30.67 µPa s | 30.8 µPa s | -0.42 % | 2 % |
| heat conductivity at 600 K | 43.22 mW/m K | 45.7 mW/m K | -5.42 % | 10 % |

### Heating value and flame temperature

Reference: standard enthalpies of formation; Turns, An Introduction to Combustion, app. B.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| methane: lower heating value | 50.03 MJ/kg | 50 MJ/kg | +0.05 % | 0.5 % |
| methane: air for complete burning | 17.24 kg/kg | 17.2 kg/kg | +0.24 % | 1 % |
| methane: flame temperature with dissociation | 2,225 K | 2,226 K | -0.02 % | 0.5 % |
| propane: lower heating value | 46.33 MJ/kg | 46.35 MJ/kg | -0.03 % | 0.5 % |
| propane: air for complete burning | 15.68 kg/kg | 15.6 kg/kg | +0.52 % | 1 % |
| propane: flame temperature with dissociation | 2,266 K | 2,267 K | -0.04 % | 0.5 % |
| hydrogen: lower heating value | 120 MJ/kg | 120 MJ/kg | -0.03 % | 0.5 % |
| hydrogen: air for complete burning | 34.3 kg/kg | 34.3 kg/kg | +0.00 % | 1 % |

### Shock tube, 1D solver

Reference: exact solution of the Riemann problem (argon).

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| 10:1: pressure behind the shock | 27.61 kPa | 27.61 kPa | +0.00 % | 0.2 % |
| 10:1: speed behind the shock | 219.6 m/s | 219.6 m/s | +0.00 % | 0.2 % |
| 10:1: position of the shock | 0.8988 m | 0.9005 m | -0.20 % | 0.5 % |
| 10:1: mass and energy lost | 2.22e-16  | 0  | +2.2e-16 | 1e-12 |
| 1000:1 at 3000 K: pressure behind the shock | 449.5 kPa | 449.6 kPa | -0.01 % | 0.2 % |
| 1000:1 at 3000 K: speed behind the shock | 1,414 m/s | 1,415 m/s | -0.02 % | 0.2 % |
| 1000:1 at 3000 K: position of the shock | 0.8888 m | 0.888 m | +0.08 % | 0.5 % |
| 1000:1 at 3000 K: mass and energy lost | 4.44e-16  | 0  | +4.4e-16 | 1e-12 |

### Extreme states stay physical

Reference: conservation laws; exact Riemann solution.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| 1000 bar, 5000 K against 0.01 bar: shock position | 0.9988 m | 0.9579 m | +4.26 % | 5 % |
| the same: mass and energy lost | 2.22e-16  | 0  | +2.2e-16 | 1e-12 |
| tearing gas apart at Mach 3: lowest pressure is positive | 1  | 1  | +0.00 % | 0 % |
| the same: mass lost | 2.22e-16  | 0  | +2.2e-16 | 1e-09 |

### Emptying a vessel through a choked hole

Reference: isentropic blowdown with constant discharge coefficient.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| pressure left after 80 ms | 12.6 bar | 12.6 bar | -0.00 % | 0.5 % |
| temperature left after 80 ms | 249.4 K | 249.4 K | -0.00 % | 0.5 % |

### Reflection at walls, open ends, steps and junctions

Reference: linear acoustics.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| rigid wall: reflected wave | 0.9974  | 1  | -0.0026 | 0.005 |
| same pipe on both sides: reflected wave | -4.19e-05  | 0  | -4.2e-05 | 0.005 |
| same pipe on both sides: transmitted wave | 0.9972  | 1  | -0.28 % | 0.5 % |
| step to 4 times the area: reflected wave | -0.5981  | -0.6  | +0.0019 | 0.005 |
| step to 4 times the area: transmitted wave | 0.3989  | 0.4  | -0.27 % | 0.5 % |
| step to a quarter of the area: reflected wave | 0.5983  | 0.6  | -0.0017 | 0.005 |
| step to a quarter of the area: transmitted wave | 1.596  | 1.6  | -0.26 % | 0.5 % |
| one pipe into two: reflected wave | -0.3323  | -0.3333  | +0.001 | 0.005 |
| one pipe into two: transmitted wave | 0.6648  | 0.6667  | -0.29 % | 0.5 % |

### Friction and heat conduction at pipe walls

Reference: Zwikker and Kosten, exact solution for a round pipe.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| loss at 500 Hz over 2 m of 12 mm pipe | 1.941 dB | 1.949 dB | -0.41 % | 6 % |
| loss at 1500 Hz over 2 m of 12 mm pipe | 3.388 dB | 3.358 dB | +0.89 % | 6 % |
| loss at 4000 Hz over 2 m of 12 mm pipe | 5.752 dB | 5.468 dB | +5.20 % | 6 % |

### Pitch and decay of a pipe, closed at one end

Reference: exact complex eigenfrequency with wall losses and radiation (Silva 2009).

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| pitch, time domain | 139.6 Hz | 139.6 Hz | +0.00 % | 0.06 % |
| decay rate | 12.7 1/s | 12.71 1/s | -0.01 % | 3 % |
| pitch, frequency-domain solver | 139.6 Hz | 139.6 Hz | +0.00 % | 0.05 % |

### Bottle resonance

Reference: Helmholtz formula with end corrections 0.82 r and 0.6 r.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| pitch of 1 litre with a 5 cm neck | 120.8 Hz | 120.8 Hz | +0.00 % | 1 % |

### Expansion chamber muffler

Reference: transmission loss 10 lg(1 + (m - 1/m)² sin²(kL)/4).

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| attenuation at 100 Hz | 12.63 dB | 12.62 dB | +0.00065 | 0.4 |
| attenuation at 286 Hz | 18.1 dB | 18.1 dB | +0.00076 | 0.4 |
| attenuation at 450 Hz | 14.07 dB | 14.07 dB | +0.00067 | 0.4 |
| attenuation at 800 Hz | 17.66 dB | 17.65 dB | +0.0022 | 0.4 |

### Compression in a cylinder without heat loss

Reference: isentrope of a Noble-Abel gas with temperature-dependent heat capacity.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| temperature at top dead centre | 839.2 K | 839.3 K | -0.01 % | 0.3 % |
| pressure at top dead centre | 34.87 bar | 34.88 bar | -0.01 % | 0.3 % |

### Modern 2.0 litre petrol engine at full load, 3000 rpm

Reference: typical published ranges (Heywood; port-injected engines with 10-11:1).

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| mean effective pressure | 12.5 bar | 12 bar | +4.15 % | 12 % |
| fuel consumption | 253.6 g/kWh | 255 g/kWh | -0.56 % | 10 % |
| volumetric efficiency | 97.89 % | 95 % | +3.05 % | 10 % |
| peak pressure | 71.05 bar | 80 bar | -11.19 % | 20 % |

### Mazda R26B four-rotor racing engine

Reference: published: 608 Nm at 6500 rpm, 515 kW at 9000 rpm; port details are estimates.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| torque at 6500 rpm | 530 Nm | 608 Nm | -12.84 % | 15 % |
| power at 9000 rpm | 512.9 kW | 515 kW | -0.41 % | 15 % |

### Muffler in three dimensions with offset pipes

Reference: exact sum over the cross modes of the box; plane-wave theory is 15 dB off here.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| transmission loss at 200 Hz | 16.87 dB | 16.95 dB | -0.083 | 1 |
| transmission loss at 400 Hz | 16.4 dB | 16.33 dB | +0.066 | 1 |
| transmission loss at 600 Hz | 3.501 dB | 3.239 dB | +0.26 | 1 |
| transmission loss at 1000 Hz | 5.74 dB | 5.935 dB | -0.2 | 1 |
| middle error from 50 to 1100 Hz | 0.1601 dB | 0 dB | +0.16 | 1 |

### Compressor map from wheel size alone

Reference: published maps of two Garrett turbochargers (GT1544, GT3076R), 13 points read off; the model's constants were fitted to these maps.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| 44 mm wheel, 190000 rpm: pressure ratio | 2.121  | 2.11  | +0.51 % | 5 % |
| 76 mm wheel, 144956 rpm: pressure ratio | 3.477  | 3.43  | +1.37 % | 5 % |
| mean error of all points | 0.9473 % | 0 % | +0.95 | 3 |

### Noise of flow through constrictions and out of pipes

Reference: Nelson and Morfey (1981) for ducts; ANOPP/SAE ARP876 for free jets.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| plate in a 200 mm duct, 10 m/s: sound power | 76.14 dB | 74.5 dB | +1.6 | 3 |
| throttle in a 60 mm pipe, 25 m/s: sound power | 87.4 dB | 89.5 dB | -2.1 | 4 |
| cold jet, 137 m/s, 50 mm: sound power | 94.88 dB | 94.9 dB | -0.023 | 1 |
| jet of 800 K, 137 m/s, 50 mm: sound power | 98.77 dB | 98.8 dB | -0.025 | 1 |
| jet of 800 K, 300 m/s, 50 mm: sound power | 120.8 dB | 120.8 dB | -0.02 | 1 |

### Sound of the engine block at 1 m

Reference: Lalor, Grover and Priede (1980), petrol engine 91 x 77 mm; valve seating speeds from the literature.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| level at 1000 rpm | 76.31 dB(A) | 75 dB(A) | +1.3 | 4 |
| valves touch down at 1000 rpm | 0.03776 m/s | 0.06 m/s | -0.022 | 0.05 |
| level at 3000 rpm | 90.12 dB(A) | 90 dB(A) | +0.12 | 4 |

### Pitch of a horn that passes a microphone

Reference: Doppler's law.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| coming closer | 1,094 Hz | 1,094 Hz | -0.00 % | 0.2 % |
| going away | 921.7 Hz | 921.7 Hz | -0.00 % | 0.2 % |

### Turbocharged engine in balance

Reference: conservation of energy on the turbo shaft; typical figures of 2.0 litre turbo engines.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| work of the turbine against the compressor | 1.005  | 1  | +0.49 % | 3 % |
| compressor work | 9.415 kW | 11 kW | -14.41 % | 40 % |
| mean effective pressure at 4000 rpm | 20.13 bar | 20 bar | +0.65 % | 20 % |
| fuel consumption | 274.3 g/kWh | 265 g/kWh | +3.49 % | 12 % |

### Flute played at A4

Reference: equal temperament, 440 Hz.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| sounding pitch | 439.9 Hz | 440 Hz | -0.02 % | 0.9 % |

### Shock tube, 2D solver, along both axes

Reference: exact solution of the Riemann problem.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| along x: pressure behind the shock | 276.1 kPa | 276.1 kPa | +0.00 % | 0.3 % |
| along x: speed behind the shock | 219.6 m/s | 219.6 m/s | +0.00 % | 0.3 % |
| along x: mass lost | 2.65e-10  | 0  | +2.7e-10 | 1e-07 |
| along y: pressure behind the shock | 276.1 kPa | 276.1 kPa | +0.00 % | 0.3 % |
| along y: speed behind the shock | 219.6 m/s | 219.6 m/s | +0.00 % | 0.3 % |
| along y: mass lost | 1.66e-09  | 0  | +1.7e-09 | 1e-07 |

### A quiet pulse spreads as a circle

Reference: exact solution of the 2D wave equation (Fourier-Bessel integral).

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| along the grid: radius of the crest | 74.45 mm | 74.44 mm | +0.01 % | 0.2 % |
| along the grid: height of the crest | 0.1258 Pa | 0.1255 Pa | +0.24 % | 1 % |
| along the diagonal: radius of the crest | 74.4 mm | 74.44 mm | -0.06 % | 0.2 % |
| along the diagonal: height of the crest | 0.125 Pa | 0.1255 Pa | -0.42 % | 1 % |

### Graphics processor against processor

Reference: the same scheme, once in WebGPU and once in Numba.

Skipped on this computer: no graphics processor was found.

### Hot gas and gas that changes its heat capacity, 2D

Reference: NASA heat capacities; exact Riemann problem of a gas with variable heat capacity.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| speed of sound in air at 900 K | 589.6 m/s | 589.2 m/s | +0.06 % | 0.2 % |
| speed of sound in air at 2000 K | 863.2 m/s | 863.1 m/s | +0.02 % | 0.2 % |
| pressure behind the shock | 6.779 bar | 6.782 bar | -0.05 % | 0.3 % |
| temperature behind the shock | 614.8 K | 616.5 K | -0.27 % | 0.6 % |
| false noise of a drifting border helium/air, share of 1 atm | 3.20e-06  | 0  | +3.2e-06 | 1e-05 |

### Oblique shock on a wedge, with slanted walls on a square grid

Reference: theory of oblique shocks (theta-beta-M relation).

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| angle of the shock | 36.93 deg | 36.94 deg | -0.05 % | 0.5 % |
| pressure ratio | 2.469  | 2.468  | +0.05 % | 0.5 % |

### Sound in a pipe that lies 30 degrees to the grid

Reference: a straight pipe of any direction carries sound unchanged at the speed of sound.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| speed | 344.2 m/s | 343.2 m/s | +0.28 % | 0.6 % |
| height after 30 cm (15 pipe widths) | 0.9897  | 1  | -1.03 % | 2 % |
| change of the pulse's mass | 5.63e-08  | 0  | +5.6e-08 | 0.0001 |

### Friction and heat conduction, 2D

Reference: slowest eddy in a square box (Stokes eigenvalue 52.34); exact decay of a temperature wave.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| decay constant of the eddy | 52.27  | 52.34  | -0.14 % | 1 % |
| decay of a temperature wave, exponent | 0.4976  | 0.5  | -0.48 % | 1 % |

### Vortex street behind a round wire at Reynolds number 100

Reference: C. H. K. Williamson, J. Fluid Mech. 206 (1989): St = 0.164.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| Strouhal number | 0.167  | 0.164  | +1.82 % | 5 % |
| drag coefficient (free stream: 1.32 to 1.36; here in a tunnel) | 1.418  | 1.34  | +5.82 % | 10 % |

### The turbulence model knows when to be silent

Reference: A. W. Vreman, Phys. Fluids 16 (2004): zero in plain shear, C (cell)^2 |a| / sqrt(2) in plane strain.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| turbulent viscosity in plain shear, against the formula | 0  | 0  | +0 | 1e-06 |
| turbulent viscosity in plane strain, against the formula | 1  | 1  | -0.00 % | 0.1 % |

## Measured separately

These take longer or were only needed once.

* **Pipe end in 2D.** The open end of a pipe in the axisymmetric solver has an end correction of
  0.645 radii; theory for that wall thickness gives 0.652 (Dalmont et al. 2001). Reflected waves are 2 to 4 %
  weaker than thin-wall theory up to ka = 1.
* **Shock tube with a pressure ratio of 100,000 at 5000 K**: stable, conservative, but the plateau
  behind the shock is a few percent off. This is a known weak spot of schemes that do not track the
  contact surface.
* **Gas data against Cantera**: speed of sound to 5 digits, heat capacity within 0.1 % above 300 K,
  viscosity of air within 0.5 %, heat conductivity 3 to 9 % low. Equilibrium compositions agree within
  5 % for every species that matters.
* **Flute**: every note from D4 to G5 sounds within 1 cent of equal temperament after the hole
  positions and lip settings were calculated with `tools/design_flute.py`; the two highest notes are
  14 and 26 cents flat, which players correct with the lips.
* **Mufflers**: the table above tests the textbook expansion chamber. Absorptive mufflers use
  a flow resistance you have to know; the default (9000 Pa s/m²) is typical for packed glass fibre.

## The blind test with two real engines

The checks above say little about engines, because whoever knows the answer can choose the open numbers so that it fits. So the solver was frozen (commit 7f1bb54), and the
two models were built by an assistant that got a sheet with dimensions, valve lifts, ignition and back pressure, but **not** the measured torque. All assumptions were written down
before the first result. The comparison was made once. Data: P. N. T. Williams, *Modeling of internal combustion engine thermodynamics, valve dynamics and valve
flow*, MScEng thesis, University of Stellenbosch 2002, <https://scholar.sun.ac.za/handle/10019.1/52939>, and the author's files at <https://github.com/pangtuwi/ESA.NET>.
Models, assumptions and all 86 results are in `validation/blind`.

One slip belongs in the record: the person who developed the solver saw the measured torque by mistake before the test. That is why somebody else built the models; the solver was not
changed in between.

**Volkswagen 1.6 litre, 5 valves per cylinder, full load** (torque in Nm)

| Speed, rpm | Baseline: measured | simulated | Runner 35.5 mm: measured | simulated | Runner 41 mm: measured | simulated |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1500 | 106 | 136 | 111 | 136 | 108 | 133 |
| 2000 | 116 | 137 | 128 | 135 | 129 | 136 |
| 2500 | 117 | 129 | 122 | 137 | 120 | 126 |
| 3000 | 126 | 156 | 133 | 162 | 134 | 150 |
| 3500 | 141 | 163 | 145 | 166 | 139 | 157 |
| 4000 | 152 | 174 | 150 | 159 | 144 | 170 |
| 4500 | 136 | 152 | 143 | 155 | 151 | 146 |
| 5000 | 129 | 145 | 131 | 152 | 140 | 147 |
| 5500 | 129 | 155 | 127 | 156 | 123 | 160 |
| 6000 | 114 | 135 | 113 | 129 | 124 | 155 |
| 6500 |  |  | 90 | 98 | 122 | 121 |

| | Mean error | Scatter around it | Worst point |
| --- | ---: | ---: | ---: |
| Baseline | +16.2 % | 4.5 % | +28 % (1500 rpm) |
| Runner 35.5 mm | +13.6 % | 5.7 % | +22 % (5500 rpm) |
| Runner 41 mm | +12.7 % | 10.0 % | +32 % (5750 rpm) |

Where does it come from? In the test with 35.5 mm runners the fuel flow was measured too, so filling and burning can be separated. The simulated engine takes in **9 % more air** than the real one on average
(from +1 to +18 %). The work it makes from each gram of air is right within 3 % at most speeds, up to 5 % off. The throttle, plenum and air filter of the test bench are not published; they were taken as ordinary ones.

**Nissan 2.4 litre, 2 valves per cylinder, three intake lengths** (torque in Nm)

| Speed, rpm | 290 mm: measured | simulated | 390 mm: measured | simulated | 490 mm: measured | simulated |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2000 | 189 | 205 | 193 | 209 | 197 | 210 |
| 3000 | 189 | 176 | 193 | 182 | 201 | 184 |
| 4000 | 168 | 127 | 170 | 124 | 171 | 114 |
| 5000 | 138 | 58 | 134 | 48 | 128 | 42 |

Good at 2000 and 3000 rpm (+9 to -8 %), **useless at 5000 rpm** (-58 to -67 %). With the published single 38 mm valve and 9.5 mm lift the simulated engine cannot breathe at high speed. The author's own files name
another valve size (42 mm) elsewhere, and his cam curve is borrowed from the Volkswagen, so the data may be wrong; the model may be too. We do not know. The trend with intake length is right at 2000, 3000 and 5000 rpm
(longer: more torque at 2000 and 3000, less at 5000); at 4000 rpm the measurement hardly changes and the simulation falls.

After the test one effect was added that the model lacked and that is known from the literature: intake ports in the hot head warm the charge twice as fast as a pipe. It lowers the torque by 1.3 %. Nothing was tuned.

## Exhaust noise and pressure waves of a real motorcycle engine

A. D. Jones and G. L. Brown measured a Suzuki TS125 (two-stroke, 123 cc) with three exhausts: pressure at up to four places along the pipe and the noise 5 m away (*Determination of two-stroke engine
exhaust noise by the method of characteristics*, NASA TM-84061, 1981, <https://ntrs.nasa.gov/citations/19820005954>). Model, assumptions and numbers are in `validation/noise`.

The prediction was stored before the measured curves were looked at; only three peak values of the sound were known from the text. The solver was not changed. The paper says "high load", which was taken as full throttle.
Its figures then showed that the cylinder held only 290 to 350 kPa when the exhaust opened, half of the simulated 560 to 584 kPa: the real engine worked much less hard. So there is a **second step** in
which only the throttle was changed until this pressure agreed. That step is no longer blind.

| 4000 rpm | Measured | Prediction, full throttle | Second step, same cylinder pressure |
| --- | ---: | ---: | ---: |
| 0.4 m pipe: overall level at 5 m | 98.8 dB | 105.7 dB | 99.9 dB |
| 0.4 m pipe: highest sound pressure | 12 Pa | 15.5 Pa | 6.9 Pa |
| Tuned chamber: overall level at 5 m | 91.9 dB | 93.8 dB | 88.2 dB |
| Tuned chamber: highest sound pressure | 6 Pa | 9.0 Pa | 2.8 Pa |
| Highest pressure in the pipes, eight places | 108 to 117 kPa | 3 to 15 % too high | from 4 % too low to 8 % too high |
| First wave arrives (chamber, four places) | 0.9, 1.2, 2.9, 2.6 ms | 0.6, 0.8, 2.1, 1.9 ms | 0.9, 1.2, 2.5, 2.6 ms |

What this shows:

* **Waves in the pipe are good.** With the right load, seven of eight pressure peaks are within 4 % and most arrive within 0.1 ms. The exception is the end of the 1.3 m pipe (118 instead of 109 kPa); the
  authors' own calculation is too high there as well.
* **Overall loudness is right within about 1 to 4 dB** with the right load, and 2 to 7 dB too loud when the load is guessed.
* **Single third-octave bands are much less certain**: typically 5 to 7 dB off among the loud bands, at worst about 15 dB.
* **The sharp crack is too weak** in the second step: about half of the measured peak. At full throttle it is too strong. The simulated pulse is probably too round at small load; the cause was not found.
* The 1.3 m pipe at 6000 rpm and "light load" cannot be judged: between 15 and 40 % throttle the predicted peak goes from 9.7 to 18.7 Pa (measured 22), and the load is not published.

Nothing was tuned to these results.

## What has not been compared

No sound recording of a real car was available, only the published spectra of the motorcycle engine above, and nothing was compared with an engine on our own test bench. The best next step for a real
engine: enter its true dimensions, compare torque with a measured curve, then adjust `turbulence`,
`efficiency`, valve `cd` and `friction` until they meet. A recording made 0.5 m from the tailpipe
would show how much of the real sound comes from the gas and how much from the machine around it.
