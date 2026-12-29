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

**Junctions** have no volume: one pressure is found for which everything that flows in flows out, including the momentum of streams meeting at
an angle. **Restrictions** (orifices, throttles, wastegates) use compressible nozzle flow with choking and lose what a widening jet loses
(Borda-Carnot). **Perforated walls** and **tone holes** also carry the inertia of the air in the hole. **Intake ports** in a cylinder head warm the
charge about twice as fast as a plain pipe (Depcik and Assanis 2002).

**Turbulence in pipes.** Each cell also transports the energy k of its eddies. Wall friction, bends and the jets behind valves feed it, eddies of the
pipe's size drain it. It drives mixing and heat transfer, and it is the source of the flow noise. This is a model with one extra equation; the
eddies themselves are not calculated.

## Machines

* **Valves on cams** are one mass on a spring, pushed by an elastic valve train that can push but not pull. Gas pressure acts on the head. They
  float above the speed their spring allows and bounce when they land too hard.
* **Compressor** maps come from the size of the wheel by a mean-line model whose constants were fitted to two published Garrett maps (1.3 % mean error
  there). You can enter a measured map. **Turbines** are nozzles with an efficiency that depends on blade speed. Both sit on a shaft with
  inertia, so there is lag; past the surge line the flow can reverse.
* **Roots and screw blowers** move a volume per turn, leak, and press their pulses into the pipe.
* **Shafts** are rigid; gears and belts fix ratios; clutches slip with friction. Every machine takes from its shaft what it gives to the gas.
* **Injectors** meter fuel to the passing air; part of it wets the port wall and evaporates later.
* **Muffler in three dimensions**: the box is divided into cells of 1 to 3 cm in which linear acoustics is solved in all three directions on top of
  the mean pressure. Right for sound, not for the flow pattern inside.
* **Sensors, controllers, control unit and driver** act every 2.5 ms.

## Cylinders

A cylinder is a volume whose size follows the crank mechanism (or the rotor of a Wankel engine). The first law, with everything flowing through the
valves, gives its pressure and temperature.

| Part | Model |
| --- | --- |
| Turbulence | jets through the valves make large-scale motion and tumble, which break up into turbulence near top dead centre (two-equation model after Poulos and Heywood 1983) |
| Flame | turbulent entrainment (Blizard and Keck 1974, Tabaczynski) with that turbulence and the laminar flame speed of Metghalchi and Keck; spherical flame cut by piston and walls; plug position counts |
| Simpler burn | Wiebe function (also used for rotaries) |
| Diesel | ignition delay of Assanis et al. 2003, premixed and mixing-controlled burn after Watson et al. 1980, optional pilot |
| Knock | Livengood-Wu integral with the delay of Douaud and Eyzat 1978. When it reaches 1, the rest of the fuel burns at once, the pressure rings across the bore, and knock control retards the ignition |
| Heat to the walls | Woschni 1967; head, piston and liner find their own temperature from what they receive and pass on to the coolant |
| Friction of the engine | Chen and Flynn 1965 |
| Ignition | tunes itself so that half the fuel has burned 8 degrees after top dead centre, as far as knock allows; or fixed, or from maps |
| Two-stroke scavenging | between perfect mixing and perfect displacement, with the burned gas kept at its own temperature |
| Wankel | three chambers per rotor with leaking apex seals |

Fuel that leaves unburned can catch fire in a hot exhaust (one-step kinetics of Westbrook and Dryer): that is where overrun pops and limiter bangs come from.

## Sound

No recording is used anywhere and no impulse response is convolved. A microphone hears:

| Source | How it is calculated |
| --- | --- |
| Every opening | the rate of change of its volume flow, delayed by distance, with the directivity of an opening of finite size and an optional reflection from the road |
| The jet from the tailpipe | random noise with the power of the ANOPP/SAE method: hot jets are louder than cold ones below Mach 0.7 |
| Flow inside | random forces where a jet meets walls (Nelson and Morfey 1981; IEC 60534 for fast jets) and random turbulent stress in pipes. They enter the gas equations, so pipes and mufflers colour them |
| The engine block | gas force, knock, valve landings and piston slap, passed through the *measured* attenuation of a small petrol engine |
| Pipe and muffler walls | the pressure inside, minus the loss of a steel shell (IEC 60534-8-3) |
| Driving past | every moment keeps its own delay and distance, which makes the Doppler shift |

The strengths of the last four are typical values, not values of your engine: expect 3 to 5 dB either way. No level is published for turbo whistle; it is off the
scale of anything we could check and set by ear.

## Instruments

A jet across an edge (flute, bottle), a reed or a pair of lips is a small nonlinear element attached
to a pipe or volume. The jet follows the jet-drive model used in flute research (receptivity,
convection at 0.4 of the jet speed, volume injection, vortex losses at the edge); reeds and lips are
spring-mass flaps driven by the pressure across them. Pitch and tone are not prescribed. They are
what the coupled system settles on: a clarinet model stays silent below a threshold, overblown
flutes jump an octave.

## 2D fields

The compressible Navier-Stokes equations on a square grid, planar or axisymmetric: parabolic reconstruction, HLLC flux, Strang splitting. Heat capacity,
viscosity and conductivity follow the local temperature and mixture, as in the 1D solver, and a second gas can flow in. **Slanted and curved walls are smooth**: cells that a
wall cuts keep their true volume and faces instead of becoming stair steps. A shock on a 15 degree wedge at Mach 2.5 stands at 36.93 degrees (theory 36.94; stair steps gave 37.66).
The solver stores differences from the resting atmosphere, so a whisper of 0.001 Pa next to 100,000 Pa keeps its digits even in single precision. A subgrid turbulence model (Vreman) can be
switched on; it does not turn two dimensions into three. The graphics processor handles fields with straight walls; with slanted walls the processor takes over by itself.
[parts/2d.md](parts/2d.md) has all settings and checks.

## Limits you should know

1. **One-dimensional pipes carry plane waves.** Above 0.59 x speed of sound / diameter real sound also travels across the pipe, and the 1D solver does not know
   it. That is 4 kHz in a cold 50 mm pipe and 7 kHz in a hot one, but only 1.3 to 2.2 kHz in a 150 mm muffler. The *muffler in three dimensions* goes further.
2. **Treble depends on the grid.** The live view runs at whatever your computer manages, often 14 to 32 kHz, and starts to dull sounds above roughly an eighth of
   that rate. *Record* calculates at full detail. *Empty* perforated tubes read up to 4 dB too high below 1.3 kHz at live quality; packed ones are within 2 dB.
3. **Breathing is the weakest point for engines.** Valve and port flow is a table of coefficients. In the blind test one engine filled 9 % too well and another choked far
   too early. Measured flow-bench data (setting *Measured flow*) help more than anything else.
4. **Combustion is a calibrated model**, not chemistry in 3D. No fuel spray, no squish shape, no cold start.
5. **All turbulence is modelled**, not resolved. Its noise is statistical.
6. **Compressor maps from the wheel size** are a good guess for ordinary automotive wheels. Surge is only roughly right.
7. **The structure does not move.** Pipes and shells do not vibrate in their own modes; shafts do not twist; bearings and gears are silent.
8. **2D is slow motion.** A millisecond takes seconds. Planar 2D is a slice of something infinitely deep; `axisymmetric: true` is truly round.
9. **Emissions** are estimates in the cylinder analysis, for trends only.

## Sources

* P. Colella, M. D. Sekora, *A limiter for PPM that preserves accuracy at smooth extrema*, J. Comput. Phys. 227 (2008)
* E. F. Toro, M. Spruce, W. Speares, *Restoration of the contact surface in the HLL-Riemann solver*, Shock Waves 4 (1994)
* F. Silva et al., *Approximation formulae for the acoustic radiation impedance of a cylindrical pipe*, J. Sound Vib. 322 (2009), <https://arxiv.org/abs/0811.3625>
* C. Zwikker, C. W. Kosten, *Sound Absorbing Materials* (1949)
* J. B. Heywood, *Internal Combustion Engine Fundamentals* (1988)
* G. Woschni, SAE 670931 (1967); S. K. Chen, P. F. Flynn, SAE 650733 (1965); A. M. Douaud, P. Eyzat, SAE 780080 (1978)
* N. C. Blizard, J. C. Keck, SAE 740191 (1974); M. Metghalchi, J. C. Keck, Combust. Flame 48 (1982)
* D. N. Assanis et al., J. Eng. Gas Turbines Power 125 (2003); N. Watson et al., SAE 800029 (1980); S. Poulos, J. B. Heywood, SAE 830334 (1983)
* C. Depcik, D. Assanis, *A universal heat transfer correlation for intake and exhaust flows*, SAE 2002-01-0372
* P. A. Nelson, C. L. Morfey, J. Sound Vib. 79 (1981); D. J. Oldham, A. U. Ukpoho, J. Sound Vib. 140 (1990); IEC 60534-8-3:2010
* W. E. Zorumski, *Aircraft Noise Prediction Program Theoretical Manual*, NASA TM-83199 (1982); SAE ARP876
* N. Lalor, E. C. Grover, T. Priede, SAE 800402 (1980); J. Yoon, Y. Yoon, Int. J. Vehicle Design 37 (2005): noise and attenuation of petrol engines
* R. Auvray et al., *Time-domain simulation of flute-like instruments*, <https://arxiv.org/abs/1402.3143>
* Junction balances: theory manual of MOOSE's thermal-hydraulics module, <https://mooseframework.inl.gov>
* Programs looked at for ideas (no code was copied): AngeTheGreat's engine-sim, <https://github.com/ange-yaghi/engine-sim>; OpenWAM, <https://openwam.webs.upv.es>; Openwind, <https://openwind.inria.fr>
