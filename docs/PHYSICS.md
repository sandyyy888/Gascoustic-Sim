# What is simulated, and what is not

## The starting point: gas as a continuum

At atmospheric pressure a molecule of air travels about 70 nm between collisions. In a 40 mm pipe
the ratio of the two lengths (the Knudsen number) is about 0.000002, and even in the 0.1 mm gap of a
closing valve it is 0.0007. Below roughly 0.01 the average over the molecules obeys the
Navier–Stokes equations, so solving those equations *is* the first-principles description here. One
cylinder of a car engine holds about 10²² molecules; tracking them individually would add nothing
except about twenty orders of magnitude of work.

What does come from molecules enters as measured or computed properties: heat capacities,
viscosity, heat conduction, dissociation.

## Gas properties

* 30 species with NASA 7-coefficient polynomials (McBride, Gordon and Reno, NASA TM-4513), 200 to
  6000 K. Heat capacity, energy and speed of sound follow the temperature; nothing uses a fixed
  "gamma = 1.4".
* Viscosity from Chapman–Enskog theory with Lennard-Jones potentials, mixed with Wilke's rule.
* Three transported components per simulation. Engines use fresh air, burned gas and fuel vapour.
* Burned gas dissociates above 1400 K. The table comes from minimising the Gibbs energy of 12
  species, which is why the flame reaches 2290 K and not the 2435 K of complete combustion.
* In cylinders the molecules' own volume counts (Noble–Abel equation): about 1 % at 80 bar, 2 % in
  a diesel at 150 bar. In pipes it is below 0.1 % and left out.

## Pipes (1D solver)

Every pipe is divided into cells of a few millimetres to centimetres. For each cell the solver
balances mass, momentum, energy and two composition variables:

```
d(rho)/dt   + 1/A d(rho u A)/dx         = 0
d(rho u)/dt + 1/A d((rho u² + p) A)/dx  = p/A dA/dx - friction
d(E)/dt     + 1/A d((E + p) u A)/dx     = heat through the wall
```

The scheme is the piecewise parabolic method with sixth-order edges, a limiter that leaves smooth
peaks alone (after Colella and Sekora 2008), characteristic tracing and the HLLC flux (Toro et al. 1994). Sound
and shocks go through the same equations: a loud exhaust pulse steepens into a shock by itself, as
it does in a real pipe. The step size is checked after every step against the waves that actually
occurred; a step that was too long is thrown away and repeated.

**Walls** take energy out of sound through friction and heat conduction in a boundary layer thinner
than a hair. The exact solution for a round pipe (Kirchhoff; Zwikker and Kosten) needs the whole
history of the flow. It is replaced by 4, 6 or 8 relaxation modes per cell that reproduce it within
6, 1.3 or 0.2 %. Mean flow adds turbulent friction (Haaland) and heat transfer (Chilton–Colburn).
Exhaust pipes find their own wall temperature from the heat they receive and lose, with their
warm-up sped up so that you do not have to wait.

**Openings to the outside** carry the radiation impedance of an unflanged or flanged pipe (Silva et
al. 2009, after Levine and Schwinger), which sets end correction, damping and radiated sound.

**Junctions** have no volume: one pressure is found for which everything that flows in flows out,
including the momentum of streams meeting at an angle. **Valves, throttles, orifices** use
compressible nozzle flow with choking. **Perforated walls** and **tone holes** also carry the inertia
of the air in the hole.

## Cylinders

A cylinder is a volume whose size follows the crank mechanism (or the rotor of a Wankel engine).
The first law, with everything flowing through the valves, gives its pressure and temperature.

| Part | Model |
| --- | --- |
| Flame | turbulent entrainment (Blizard and Keck 1974, Tabaczynski) with the laminar flame speed of Metghalchi and Keck, spherical flame cut by piston and walls |
| Simpler burn | Wiebe function (also used for rotaries) |
| Diesel | ignition delay of Assanis et al. 2003, then a Wiebe burn |
| Heat to the walls | Woschni 1967 |
| Friction of the engine | Chen and Flynn 1965 |
| Knock | Livengood–Wu integral with the delay of Douaud and Eyzat 1978; shown, not fed back |
| Ignition | tunes itself so that half the fuel has burned 8° after top dead centre, like an engine control unit on a dynamometer |
| Two-stroke scavenging | between perfect mixing and perfect displacement, with the burned gas kept at its own temperature |

Fuel that leaves unburned can catch fire in a hot exhaust (one-step kinetics of Westbrook and Dryer):
that is where overrun pops and limiter bangs come from.

## Sound

No recording is used anywhere and no impulse response is convolved. The microphone hears the rate of
change of the volume flow out of every opening, delayed by distance, with the directivity of an
opening of finite size and an optional reflection from the road. Turbulence noise is the one part
that is *added*: random noise whose power follows the scaling laws of jet noise (sixth to eighth
power of the speed), because resolving turbulence would take a supercomputer.

## Instruments

A jet across an edge (flute, bottle), a reed or a pair of lips is a small nonlinear element attached
to a pipe or volume. The jet follows the jet-drive model used in flute research (receptivity,
convection at 0.4 of the jet speed, volume injection, vortex losses at the edge); reeds and lips are
spring-mass flaps driven by the pressure across them. Pitch and tone are not prescribed. They are
what the coupled system settles on: a clarinet model stays silent below a threshold, overblown
flutes jump an octave.

## 2D fields

The compressible Navier–Stokes equations on a square grid, planar or axisymmetric: parabolic
reconstruction, HLLC flux, Strang splitting. The solver stores differences from the resting
atmosphere, so a whisper of 0.001 Pa next to 100,000 Pa keeps its digits even in the single precision
of a graphics processor. Walls follow the cells (stair steps).

## Limits you should know

1. **One-dimensional pipes carry plane waves.** Above 0.59 × speed of sound / diameter real sound also
   travels across the pipe, and the 1D solver does not know it. That is 4 kHz in a cold 50 mm pipe
   and 7 kHz in a hot one, but only 1.3 kHz (cold) to 2.2 kHz (hot) in a 150 mm muffler shell. Use the
   2D solver to look inside a muffler.
2. **Treble depends on the grid.** The live view runs at whatever your computer manages, often 16 to
   32 kHz, and starts to dull sounds above roughly an eighth of that rate. *Record* calculates at
   full detail.
3. **You hear gas only.** No valve train, no gears, no vibrating metal, no engine mounts, no room.
   A real car sounds of all of these too.
4. **Combustion is a calibrated model**, not chemistry in 3D. With default constants torque is
   typically right within 10 to 15 %; a dynamometer curve would pin down the constants.
5. **Turbulence noise is statistical**, its strength is an estimate. Scale it with
   `simulation.flow_noise`.
6. **No turbochargers.** `intake.boost` is an ideal compressed-air supply: no turbine in the
   exhaust, no lag, no compressor map.
7. **2D is slow motion.** A millisecond takes seconds. It is a laboratory, not an instrument to play.
   Planar 2D is a slice of something infinitely deep; `axisymmetric: true` is truly round. Turbulence
   that lives in 3D is not reproduced by either.
8. **Knock, valve float, oil, temperature of the oil, emissions** are not simulated beyond the knock
   index shown.

## Sources

* P. Colella, M. D. Sekora, *A limiter for PPM that preserves accuracy at smooth extrema*, J. Comput. Phys. 227 (2008)
* E. F. Toro, M. Spruce, W. Speares, *Restoration of the contact surface in the HLL-Riemann solver*, Shock Waves 4 (1994)
* F. Silva et al., *Approximation formulae for the acoustic radiation impedance of a cylindrical pipe*, J. Sound Vib. 322 (2009), <https://arxiv.org/abs/0811.3625>
* C. Zwikker, C. W. Kosten, *Sound Absorbing Materials* (1949)
* J. B. Heywood, *Internal Combustion Engine Fundamentals* (1988)
* G. Woschni, SAE 670931 (1967); S. K. Chen, P. F. Flynn, SAE 650733 (1965); A. M. Douaud, P. Eyzat, SAE 780080 (1978)
* N. C. Blizard, J. C. Keck, SAE 740191 (1974); M. Metghalchi, J. C. Keck, Combust. Flame 48 (1982)
* D. N. Assanis et al., J. Eng. Gas Turbines Power 125 (2003)
* R. Auvray et al., *Time-domain simulation of flute-like instruments*, <https://arxiv.org/abs/1402.3143>
* Junction balances: theory manual of MOOSE's thermal-hydraulics module, <https://mooseframework.inl.gov>
* Programs looked at for ideas (no code was copied): AngeTheGreat's engine-sim, <https://github.com/ange-yaghi/engine-sim>; OpenWAM, <https://openwam.webs.upv.es>; Openwind, <https://openwind.inria.fr>
