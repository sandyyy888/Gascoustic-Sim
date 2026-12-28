# How well does it agree with reality?

`gascoustic validate` repeats every comparison below on your computer in about a minute (the first
time a little longer). The same checks are part of the test suite. The tables were written by
`gascoustic validate --markdown`.

In short:

* **Against exact solutions** (shocks, sound in pipes, mufflers, choked flow) errors are mostly below
  0.3 %. The largest is 5 % too much damping of a 4 kHz tone on a 4 mm grid; it shrinks with the cell
  size. Mass and energy are conserved to the last digit.
* **Against real engines** expect 5 to 15 %. That is the uncertainty of the combustion and friction
  models and of dimensions nobody published, not of the gas dynamics.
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
| the same: mass and energy lost | 3.33e-16  | 0  | +3.3e-16 | 1e-12 |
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
| temperature at top dead centre | 829.9 K | 829.9 K | -0.01 % | 0.3 % |
| pressure at top dead centre | 35.16 bar | 35.16 bar | -0.01 % | 0.3 % |

### Modern 2.0 litre petrol engine at full load, 3000 rpm

Reference: typical published ranges (Heywood; port-injected engines with 10-11:1).

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| mean effective pressure | 12.62 bar | 12 bar | +5.15 % | 12 % |
| fuel consumption | 251.6 g/kWh | 255 g/kWh | -1.34 % | 10 % |
| volumetric efficiency | 97.15 % | 95 % | +2.26 % | 10 % |
| peak pressure | 84.26 bar | 80 bar | +5.32 % | 20 % |

### Mazda R26B four-rotor racing engine

Reference: published: 608 Nm at 6500 rpm, 515 kW at 9000 rpm; port details are estimates.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| torque at 6500 rpm | 545.6 Nm | 608 Nm | -10.27 % | 15 % |
| power at 9000 rpm | 496.9 kW | 515 kW | -3.52 % | 15 % |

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
| along x: mass lost | 0  | 0  | +0 | 1e-12 |
| along y: pressure behind the shock | 276.1 kPa | 276.1 kPa | +0.00 % | 0.3 % |
| along y: speed behind the shock | 219.6 m/s | 219.6 m/s | +0.00 % | 0.3 % |
| along y: mass lost | 0  | 0  | +0 | 1e-12 |

### A quiet pulse spreads as a circle

Reference: exact solution of the 2D wave equation (Fourier-Bessel integral).

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| along the grid: radius of the crest | 74.45 mm | 74.44 mm | +0.01 % | 0.2 % |
| along the grid: height of the crest | 0.1258 Pa | 0.1255 Pa | +0.24 % | 1 % |
| along the diagonal: radius of the crest | 74.4 mm | 74.44 mm | -0.06 % | 0.2 % |
| along the diagonal: height of the crest | 0.125 Pa | 0.1255 Pa | -0.42 % | 1 % |

### Graphics processor against processor

Reference: the same scheme in single and in double precision.

| Quantity | Result | Reference | Error | Allowed |
| --- | ---: | ---: | ---: | ---: |
| largest difference at a probe, against the peak | 7.95e-05  | 0  | +8e-05 | 0.002 |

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

## What has not been compared

No dynamometer sheet or sound recording of a real car was available. The best next step for a real
engine: enter its true dimensions, compare torque with a measured curve, then adjust `turbulence`,
`efficiency`, valve `cd` and `friction` until they meet. A recording made 0.5 m from the tailpipe
would show how much of the real sound comes from the gas and how much from the machine around it.
