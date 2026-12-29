# All parts and their settings

Written by `python tools/make_docs.py` from the library itself, so it always matches the program.
You see the same texts in the window when you select a part. The same list in the terminal: `gascoustic parts`, `gascoustic parts cylinder`.

A setting left out takes the value in the column *Default*. "automatic" means the program works it out from the rest of the model. Settings marked ● act at once while the simulation runs; the others rebuild the model, which takes about a tenth of a second.

- [Engine](#engine): Cylinder, Opposed-piston cylinder, Wankel rotor, Crankshaft, Camshaft with phaser, Spark plug, Fuel injector, Carburettor, Engine control unit
- [Valves and ports](#valves-and-ports): Poppet valve, Port in the cylinder wall, Rotary or disc valve, Reed valve, Throttle, Flap or on-off valve, Wastegate or blow-off valve
- [Pipes and volumes](#pipes-and-volumes): Junction, Collector, X-pipe, Volume, Restrictor, End cap
- [Exhaust and silencers](#exhaust-and-silencers): Catalytic converter, Particulate filter, Absorption muffler, Chamber muffler, Muffler in three dimensions, Helmholtz resonator, Quarter-wave tube
- [Charging and cooling](#charging-and-cooling): Compressor wheel, Turbine wheel, Roots or screw blower, Intercooler, Air filter
- [Shafts and loads](#shafts-and-loads): Dynamometer, Load (fan, propeller, pump), Flywheel, Gear or belt drive, Clutch, Gearbox and vehicle, Electric motor
- [Sensors and control](#sensors-and-control): Knob, Sensor, PID controller, Lookup table, Formula, Switch with hysteresis, Signal generator, Lag
- [Instruments](#instruments): Blown edge, Reed mouthpiece, Brass mouthpiece, Tone hole
- [Openings and measuring](#openings-and-measuring): Open air, Pressure supply, Loudspeaker, Microphone, Probe

### Pipe (`pipe`)

Drag from one port to another and a pipe appears between them. Its length and diameter decide when waves come back; the way it is drawn does not matter. A free end is open to the air.

| Setting | Meaning | Default |
| --- | --- | --- |
| `length` | Length. Along the centre line | 500 mm |
| `diameter` | Diameter. Inside, at the start | 50 mm |
| `diameter_end` | Diameter at the end. Leave empty for a straight pipe; a different value makes a cone | automatic |
| `profile` | Shape along the pipe. Any shape: megaphones, expansion chambers, bells. Overrides length and diameter. table with Position, Diameter | empty |
| `bends` | Bends in total. Sum of all bends; adds flow losses | 0 deg |
| `edges` | Edges where it opens. Where the pipe draws gas from a volume or the open air: a sharp edge costs half the dynamic pressure, a bellmouth next to nothing. `sharp` Sharp; `rounded` Rounded; `bell` Bellmouth | rounded |
| `channels` | Parallel channels. Number of identical pipes side by side | 1 |
| `wall` | Wall temperature. Finds its own: heated by the gas, cooled by the air around it. `auto` Finds its own; `ambient` Same as the surroundings; `fixed` Fixed value; `none` No heat loss | auto |
| `wall_temperature` | Fixed wall temperature. Used when the wall temperature is fixed | 20 °C |
| `thickness` | Wall thickness. For the wall temperature and for sound that radiates through the wall | 1.5 mm |
| `insulation` | Insulation. 0: bare metal, 100 %: no heat reaches the surroundings | 0 % |
| `roughness` | Roughness. Drawn tube 2, cast port 50 to 250 | 15 um |
| `friction` | Friction factor. Multiplies wall friction | 1 |
| `acoustic_loss` | Acoustic wall loss factor. Multiplies the damping of sound at the wall | 1 |
| `heat` | Heat transfer factor | 1 |
| `packing` | Absorbing material. Flow resistance of wool filling the pipe | 0 Pa.s/m2 |
| `breakout` | Sound through the wall. Noise radiated by the pipe's own wall; 100 % is the estimate for steel, 0 switches it off | 100 % |
| `start` | Gas at the start. Pressure and temperature along the pipe when the simulation begins, for example for a shock tube. Empty: the surroundings. table with Position, Pressure, Temperature | empty |
| `start_gas` | Which gas at the start. Name of one of the gases of this model | empty |
| `cell` | Cell size. Leave empty: chosen from the level of detail | automatic |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`), velocity (`velocity`), mach number (`mach`), mass flow (`mass_flow`), sound pressure (`sound`), turbulence (fluctuating speed) (`turbulence`).

## Engine

### Cylinder (`cylinder`)

Piston, rod and combustion chamber. Dock valves, a spark plug and an injector on its head and link it to a crankshaft. Leave the plug away and it only pumps.

Connections: `head` (Head: valves, plug, injector, pipes), `crank` (Connecting rod), `side` (Cylinder wall: ports that the piston uncovers), `side2` (Cylinder wall, other side), `under` (Space under the piston: link a volume here (two-stroke crankcase). Its volume counts with the piston at the top).

| Setting | Meaning | Default |
| --- | --- | --- |
| `bore` | Bore. Cylinder diameter | 86 mm |
| `stroke` | Stroke. Piston travel | 86 mm |
| `rod` | Rod length. Between the bearing centres; empty: 1.7 times the stroke | automatic |
| `pin_offset` | Pin offset | 0 mm |
| `compression_ratio` | Compression ratio. Largest to smallest volume | 10.5 |
| `cycle` | Working cycle. Decides how often it fires and what the valve angles refer to. `four-stroke` Four-stroke, 720°; `two-stroke` Two-stroke, 360°; `six-stroke` Six-stroke, 1080° | four-stroke |
| `fires_at` | Fires at. Crank angle of this cylinder's firing top dead centre. Even firing: 720° divided by the number of cylinders apart | 0 deg |
| `combustion` | Combustion. A flame needs a spark plug and fuel. `flame` Spark ignition, turbulent flame; `wiebe` Spark ignition, prescribed burn (Wiebe); `diesel` Compression ignition; `none` None (pump, compressor, expander) | flame |
| `ca50` | Half burned at ●. Crank angle after top dead centre that automatic ignition aims for; about 8° is most efficient, later avoids knock | 8 deg |
| `efficiency` | Combustion efficiency. Share of the fuel that burns | 97 % |
| `variation` | Cycle-to-cycle variation. Real engines never burn two cycles alike | 3 % |
| `turbulence` | Turbulence factor. Multiplies the turbulence calculated from the inflow | 1 |
| `tumble` | Tumble. How well the ports make the charge roll. It keeps turbulence alive until ignition and speeds up the flame | 35 % |
| `burn_delay` | Ignition delay. Prescribed burn only | 12 deg |
| `burn_duration` | Burn duration. Prescribed burn and diesel | 50 deg |
| `burn_shape` | Shape exponent. Prescribed burn only | 2 |
| `wall_model` | Wall temperatures. `auto` From the heat balance; `fixed` Fixed values | auto |
| `coolant` | Coolant temperature | 90 °C |
| `head_temperature` | Head and valves. Start value, or the fixed value | 216.9 °C |
| `piston_temperature` | Piston crown | 256.9 °C |
| `liner_temperature` | Liner | 146.9 °C |
| `heat_factor` | Heat transfer factor. Multiplies Woschni's heat transfer | 1 |
| `coating` | Coating. Ceramic lets the surface run hotter. `none` Plain metal; `ceramic` Ceramic on piston and head | none |
| `blowby` | Leak past the rings. Equivalent hole; 0.2 to 0.6 mm² is a healthy engine, 2 and more is worn | 0.35 mm2 |
| `crevice` | Crevice volume. Gap above the top ring; empty: 1 % of the clearance volume. Source of unburned fuel | automatic |
| `piston_mass` | Piston, pin and small end. Reciprocating mass for the shaking force and piston slap; empty: estimated from the bore | automatic |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`), volume (`volume`), fuel burned (`burned`), turbulence in the cylinder (`turbulent_speed`), knock index (`knock`), piston side force (`side_force`), heat to the walls (`wall_heat`).

### Opposed-piston cylinder (`opposed_cylinder`)

Two pistons in one bore, each on its own crank or on two pins of one. No head at all: gas enters and leaves through ports.

Connections: `bore_side` (Middle of the bore: plug, injector, valves), `bore_side2` (Middle of the bore, other side), `crank_a` (Crank of the lower piston), `crank_b` (Crank of the upper piston).

| Setting | Meaning | Default |
| --- | --- | --- |
| `bore` | Bore | 80 mm |
| `stroke` | Stroke, lower piston | 80 mm |
| `stroke_b` | Stroke, upper piston | 80 mm |
| `rod` | Rod length | automatic |
| `compression_ratio` | Compression ratio | 15 |
| `cycle` | Working cycle. `four-stroke` Four-stroke, 720°; `two-stroke` Two-stroke, 360°; `six-stroke` Six-stroke, 1080° | two-stroke |
| `fires_at` | Fires at | 0 deg |
| `lead` | Exhaust piston leads by. The upper piston runs ahead by this angle and opens the exhaust first | 8 deg |
| `combustion` | Combustion. A flame needs a spark plug and fuel. `flame` Spark ignition, turbulent flame; `wiebe` Spark ignition, prescribed burn (Wiebe); `diesel` Compression ignition; `none` None (pump, compressor, expander) | flame |
| `ca50` | Half burned at ●. Crank angle after top dead centre that automatic ignition aims for; about 8° is most efficient, later avoids knock | 8 deg |
| `efficiency` | Combustion efficiency. Share of the fuel that burns | 97 % |
| `variation` | Cycle-to-cycle variation. Real engines never burn two cycles alike | 3 % |
| `turbulence` | Turbulence factor. Multiplies the turbulence calculated from the inflow | 1 |
| `tumble` | Tumble. How well the ports make the charge roll. It keeps turbulence alive until ignition and speeds up the flame | 35 % |
| `burn_delay` | Ignition delay. Prescribed burn only | 12 deg |
| `burn_duration` | Burn duration. Prescribed burn and diesel | 50 deg |
| `burn_shape` | Shape exponent. Prescribed burn only | 2 |
| `wall_model` | Wall temperatures. `auto` From the heat balance; `fixed` Fixed values | auto |
| `coolant` | Coolant temperature | 90 °C |
| `head_temperature` | Head and valves. Start value, or the fixed value | 216.9 °C |
| `piston_temperature` | Piston crown | 256.9 °C |
| `liner_temperature` | Liner | 146.9 °C |
| `heat_factor` | Heat transfer factor. Multiplies Woschni's heat transfer | 1 |
| `coating` | Coating. Ceramic lets the surface run hotter. `none` Plain metal; `ceramic` Ceramic on piston and head | none |
| `blowby` | Leak past the rings | 0.5 mm2 |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`), volume (`volume`), fuel burned (`burned`), turbulence in the cylinder (`turbulent_speed`), knock index (`knock`), piston side force (`side_force`), heat to the walls (`wall_heat`).

### Wankel rotor (`rotor`)

One rotor in its housing: three chambers that each run a full cycle in three turns of the shaft. Several rotors on one shaft make a 13B or an R26B.

Connections: `intake` (Intake port), `exhaust` (Exhaust port), `shaft` (Eccentric shaft), `wall` (Spark plugs, injector).

| Setting | Meaning | Default |
| --- | --- | --- |
| `eccentricity` | Eccentricity | 15 mm |
| `radius` | Rotor radius. Centre to corner | 105 mm |
| `width` | Rotor width | 80 mm |
| `compression_ratio` | Compression ratio | 9.7 |
| `fires_at` | Fires at. Shaft angle at which its first chamber fires | 0 deg |
| `intake_type` | Intake port. Decides the opening angles below, if they are left empty. `side` Side port (street); `peripheral` Peripheral port (racing) | side |
| `intake_opens` | Intake opens before TDC. Empty: 32 for a side port, 80 for a peripheral port | automatic |
| `intake_closes` | Intake closes after BDC. Empty: 50 for a side port, 60 for a peripheral port | automatic |
| `intake_area` | Intake port area | 11 cm2 |
| `intake_cd` | Intake flow coefficient | 0.72 |
| `intake_ramp` | Opening ramp | 70 deg |
| `exhaust_opens` | Exhaust opens before BDC | 75 deg |
| `exhaust_closes` | Exhaust closes after TDC | 48 deg |
| `exhaust_area` | Exhaust port area | 9 cm2 |
| `exhaust_cd` | Exhaust flow coefficient | 0.7 |
| `exhaust_ramp` | Exhaust ramp | 45 deg |
| `seal_leak` | Apex seal leak. Per seal; leaks into the neighbouring chamber | 0.4 mm2 |
| `ca50` | Half burned at ● | 10 deg |
| `burn_delay` | Ignition delay | 10 deg |
| `burn_duration` | Burn duration | 80 deg |
| `efficiency` | Combustion efficiency | 95 % |
| `variation` | Cycle-to-cycle variation | 3 % |
| `wall_model` | Wall temperatures. `auto` From the heat balance; `fixed` Fixed values | auto |
| `coolant` | Coolant temperature | 90 °C |
| `head_temperature` | Head and valves. Start value, or the fixed value | 216.9 °C |
| `piston_temperature` | Piston crown | 256.9 °C |
| `liner_temperature` | Liner | 146.9 °C |
| `heat_factor` | Heat transfer factor. Multiplies Woschni's heat transfer | 1 |
| `coating` | Coating. Ceramic lets the surface run hotter. `none` Plain metal; `ceramic` Ceramic on piston and head | none |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`), volume (`volume`), fuel burned (`burned`), turbulence in the cylinder (`turbulent_speed`), knock index (`knock`), piston side force (`side_force`), heat to the walls (`wall_heat`).

### Crankshaft (`crankshaft`)

Turns the push of the pistons into rotation. Link cylinders to it; connect a dynamometer, a gearbox or a blower to its free end.

Connections: `pins` (Crank pins), `out` (Flywheel end), `front` (Front end: belts, blower).

| Setting | Meaning | Default |
| --- | --- | --- |
| `inertia` | Moment of inertia. Crank, flywheel and what turns with them; empty: estimated from the displacement | automatic |
| `redline` | Red line ●. The limiter cuts in 3 % above | 7000 rpm |
| `idle` | Idle speed ● | 900 rpm |
| `starter` | Starter motor. Turns the engine over when it stands still | on |
| `friction_constant` | Friction, constant part. Friction mean pressure after Chen and Flynn; empty: typical for the engine type | automatic |
| `friction_pressure` | Friction per peak pressure | automatic |
| `friction_speed` | Friction per piston speed. Pa per m/s | automatic |
| `friction_speed2` | Friction per speed squared. Pa per (m/s)² | automatic |
| `accessories` | Accessories. Alternator, pumps and so on, at 6000 rpm; grows with speed | 0 kW |

Can be measured: speed (`speed`), torque (`torque`), angle (`angle`), power (`power`).

### Camshaft with phaser (`camshaft`)

Shifts the timing of all valves linked to it while the engine runs, and can switch them to a second, taller cam.

Connections: `valves` (To the valves), `shift` (Angle command), `switch` (Tall cam on/off).

| Setting | Meaning | Default |
| --- | --- | --- |
| `shift` | Shift ●. Positive is later (retarded), in crank degrees | 0 deg |
| `lift_scale` | Lift factor of the second cam | 1.25 |
| `extra_duration` | Extra duration of the second cam | 20 deg |
| `tall` | Second cam engaged ● | off |
| `response` | Response time. How long the phaser needs | 150 ms |

### Spark plug (`spark_plug`)

Lights the mixture. Dock it on a cylinder head. Two plugs burn faster than one.

Connections: `tip` (Tip).

| Setting | Meaning | Default |
| --- | --- | --- |
| `timing` | Timing. `auto` Finds the best timing; `fixed` Fixed angle; `ecu` From the engine control unit | auto |
| `advance` | Fixed advance ●. Before top dead centre | 25 deg |
| `position` | Distance from the centre. 0: in the middle, 100 %: at the cylinder wall, where the flame has twice as far to go | 10 % |

### Fuel injector (`injector`)

Meters fuel to the air that passes. Dock it on a cylinder (direct injection), on a pipe (port injection) or on a volume.

Connections: `tip` (Nozzle), `rich` (Mixture command).

| Setting | Meaning | Default |
| --- | --- | --- |
| `lambda` | Air/fuel ratio (lambda) ●. 1 = exactly enough air, below 1 is rich. Diesel: smallest allowed value | 0.9 |
| `start` | Start of injection. Direct injection: crank angle after firing TDC (420 = early in the intake stroke); diesel: before TDC | automatic |
| `duration` | Injection lasts | 40 deg |
| `wall_film` | Fuel that wets the wall. Port injection: this share first forms a film and evaporates later. Matters when the throttle moves | 30 % |
| `film_time` | Film evaporation time. For a warm engine; ten times longer when cold | 250 ms |
| `pilot` | Pilot share. Diesel: small early injection that softens the knock | 0 % |
| `pilot_lead` | Pilot lead | 12 deg |

### Carburettor (`carburettor`)

Throttle and fuel in one: the air sucks its fuel through a venturi, so the mixture drifts with air flow.

Connections: `in` (Air), `out` (Mixture), `position` (Throttle command).

| Setting | Meaning | Default |
| --- | --- | --- |
| `diameter` | Bore | 38 mm |
| `venturi` | Venturi | 32 mm |
| `lambda` | Lambda at full flow ● | 0.88 |
| `richening` | Richer at small flow | 5 % |
| `idle_opening` | Idle opening | 0.3 % |

Can be measured: mass flow (`mass_flow`), pressure ratio (`pressure_ratio`).

### Engine control unit (`ecu`)

Ignition, mixture, boost, idle, limiter and knock control for the whole engine, with maps you can edit. Without one the engine runs on simple automatic settings.

Connections: `boost` (Wastegate duty), `cam` (Cam shift), `flap` (Exhaust flap), `pedal` (Pedal).

| Setting | Meaning | Default |
| --- | --- | --- |
| `ignition_map` | Ignition map. Rows of speed, load and advance; empty: automatic. table with Speed, Load, Advance | empty |
| `lambda_map` | Mixture map. table with Speed, Load, Lambda | empty |
| `boost_map` | Boost target. table with Speed, Load, Boost | empty |
| `cam_map` | Cam shift map. table with Speed, Load, Shift | empty |
| `knock_control` | Knock control. Retards ignition when the engine knocks | on |
| `knock_step` | Retard per knock | 2 deg |
| `limiter` | Rev limiter ●. Empty: 3 % above the red line | automatic |
| `limiter_type` | Limiter. `spark` Cuts ignition (bangs); `fuel` Cuts fuel (soft) | spark |
| `launch` | Launch control ●. Second, lower limiter while the clutch is open; 0 switches it off | 0 rpm |
| `overrun_cut` | Fuel cut on overrun | on |
| `overrun_fuel` | Overrun crackle ●. Keeps some fuel and late ignition on overrun: pops and bangs | 0 % |
| `anti_lag` | Anti-lag ●. Late ignition and extra air keep the turbine spinning off throttle | off |
| `boost_p` | Boost control, P | 1.5 |
| `boost_i` | Boost control, I | 3 |

## Valves and ports

### Poppet valve (`valve`)

The valve of nearly every four-stroke. Dock its seat on a cylinder (or on any volume) and a pipe on its port. Its spring can lose control: it floats at high speed.

Connections: `seat` (Seat: cylinder side), `port` (Port: pipe side), `cam` (Camshaft).

| Setting | Meaning | Default |
| --- | --- | --- |
| `role` | Used as. Decides how opening and closing angles are read. `intake` Intake valve; `exhaust` Exhaust valve; `free` Anything else | intake |
| `count` | Number of valves. Identical valves side by side | 2 |
| `diameter` | Head diameter. Inner seat diameter | 33 mm |
| `lift` | Maximum lift | 9.5 mm |
| `opens` | Opens. Intake: before top dead centre. Exhaust: before bottom dead centre. Anything else: after firing top dead centre | 12 deg |
| `closes` | Closes. Intake: after bottom dead centre. Exhaust: after top dead centre. Anything else: after firing top dead centre | 50 deg |
| `profile` | Cam shape. 1 is a plump sine, 2 a gentle one | 1.6 |
| `lift_curve` | Measured lift curve. Replaces angles and shape. Angles after firing top dead centre. table with Crank angle, Lift | empty |
| `shift` | Shift ●. Moves the whole curve; positive is later | 0 deg |
| `drive` | Opened by. `cam` Cam and spring; `electric` Electric or hydraulic actuator (no spring) | cam |
| `dynamics` | Spring dynamics. Calculates bounce and float instead of following the cam exactly | on |
| `mass` | Moving mass per valve. Valve, retainer, a third of the spring, follower; empty: estimated from the size | automatic |
| `spring_seat` | Spring force, closed. Empty: enough for 10 % above the red line | automatic |
| `spring_rate` | Spring rate. Empty: chosen with the seat force | automatic |
| `lash` | Clearance. Gap in the valve train; 0 for hydraulic followers. It ticks | 0 mm |
| `stiffness` | Valve train stiffness. Bucket 25 to 40 kN/mm, pushrod 5 to 10 kN/mm | 2.5e+04 N/mm |
| `cd` | Flow coefficient. On the curtain area at small lift; empty: typical curve over lift | automatic |
| `flow_curve` | Flow bench data. Flow coefficient on the curtain area (pi x diameter x lift) per lift. table with Lift, Flow coefficient | empty |
| `port_length` | Length of the port in the head. The channel between valve and flange, cooled by the head; 0: none | 70 mm |
| `port_diameter` | Port diameter. Empty: matches the valves | automatic |
| `port_wall` | Port wall temperature. Empty: 480 K for exhaust, 363 K for intake | automatic |
| `flow_cfm` | Flow bench data in cfm. For all valves of this part together. table with Lift, Flow at 28 inH2O | empty |

Can be measured: lift (`lift`), mass flow (`mass_flow`), seating speed (`seating`), open area (`area`).

### Port in the cylinder wall (`piston_port`)

A window that the piston uncovers: exhaust, transfer and intake ports of two-strokes, or the ports of an opposed-piston engine.

Connections: `cylinder` (Cylinder side), `port` (Pipe side).

| Setting | Meaning | Default |
| --- | --- | --- |
| `role` | Used as. Exhaust ports lose burned gas first. `exhaust` Exhaust port; `transfer` Transfer port (fresh charge); `free` Anything else | exhaust |
| `opens` | Opens after top dead centre | 86 deg |
| `width` | Total width. Sum of all windows, along the bore | 45 mm |
| `cd` | Flow coefficient | 0.75 |
| `piston` | Uncovered by. Opposed pistons: which one. `a` The piston (lower one); `b` The upper piston | a |
| `scavenging` | Displacement scavenging. Exhaust port: 0 fresh and burned gas mix at once, 100 % the fresh gas pushes the burned gas out | 55 % |
| `power_valve` | Power valve ●. 1: port at full height, 0: lowered by the height below | 1 |
| `valve_drop` | Power valve lowers the port by | 0 mm |

Can be measured: open area (`area`), mass flow (`mass_flow`).

### Rotary or disc valve (`rotary_valve`)

Opens and closes at any crank angle, not tied to the piston: disc inlets of racing two-strokes, rotary valves, sleeve valves.

Connections: `in` (Side 1), `out` (Side 2), `shaft` (Drive).

| Setting | Meaning | Default |
| --- | --- | --- |
| `opens` | Opens. Angle of the driving shaft | 220 deg |
| `closes` | Closes | 435 deg |
| `area` | Port area | 9 cm2 |
| `cd` | Flow coefficient | 0.8 |
| `ramp` | Ramp. Angle to open fully | 30 deg |
| `ratio` | Turns with. `1` The shaft; `0.5` Half the shaft speed; `0.25` A quarter of the shaft speed | 1 |

Can be measured: open area (`area`), mass flow (`mass_flow`).

### Reed valve (`reed_valve`)

Springy flaps that let gas pass one way: two-stroke intakes, secondary air, pulse jets, compressors.

Connections: `in` (In), `out` (Out).

| Setting | Meaning | Default |
| --- | --- | --- |
| `area` | Largest open area | 10 cm2 |
| `lift` | Largest lift | 9 mm |
| `frequency` | Natural frequency of the reeds | 330 Hz |
| `full_open_pressure` | Fully open at | 7 kPa |
| `damping` | Damping | 0.12 |

Can be measured: lift (`lift`), mass flow (`mass_flow`).

### Throttle (`throttle`)

Controls how much air gets in. Follows the pedal unless you connect a signal.

Connections: `in` (In), `out` (Out), `position` (Position command).

| Setting | Meaning | Default |
| --- | --- | --- |
| `diameter` | Bore | 60 mm |
| `kind` | Kind. `butterfly` Butterfly; `slide` Slide or barrel (nothing in the way) | butterfly |
| `idle_opening` | Leak when closed | 0.15 % |
| `cd` | Flow coefficient | 0.88 |

Can be measured: mass flow (`mass_flow`), pressure ratio (`pressure_ratio`).

### Flap or on-off valve (`flap`)

A valve you or a signal can move while everything runs: exhaust flaps, EGR valves, switchable intake runners, taps.

Connections: `in` (In), `out` (Out), `position` (Position command).

| Setting | Meaning | Default |
| --- | --- | --- |
| `diameter` | Bore | 50 mm |
| `open` | Open ● | 100 % |
| `response` | Response time | 50 ms |
| `cd` | Flow coefficient | 0.85 |
| `leak` | Leak when closed | 0 % |

Can be measured: mass flow (`mass_flow`), pressure ratio (`pressure_ratio`).

### Wastegate or blow-off valve (`relief_valve`)

Opens by itself when a pressure gets high enough: wastegates, blow-off valves, pop-off valves, check valves.

Connections: `in` (In), `out` (Out), `sense` (Control pressure), `duty` (Boost control).

| Setting | Meaning | Default |
| --- | --- | --- |
| `diameter` | Bore | 26 mm |
| `watches` | Watches. `sense` The control pressure line (against ambient); `inlet` Its own inlet (against ambient); `drop` Inlet against outlet (check valve); `vacuum` Vacuum in the control line (blow-off valve) | sense |
| `opens_at` | Starts to open at ● | 0.7 bar |
| `full_at` | Fully open ● | 1 bar |
| `response` | Response time | 20 ms |
| `cd` | Flow coefficient | 0.8 |

Can be measured: opening (`lift`), mass flow (`mass_flow`).

## Pipes and volumes

### Junction (`junction`)

Pipes meet here. Streams that arrive at a shallow angle help each other along; the angles are taken from the drawing.

Connections: `port` (Any number of pipes).

| Setting | Meaning | Default |
| --- | --- | --- |
| `angles` | Angles. `drawn` As drawn; `none` Ignore (plain T) | drawn |
| `volume` | Volume. 0: just the meeting point | 0 cc |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Collector (`collector`)

Merges several pipes into one at a small angle, as in a tuned header.

Connections: `in` (Primaries), `out` (Outlet).

| Setting | Meaning | Default |
| --- | --- | --- |
| `merge_angle` | Merge angle. Half the cone the primaries come from | 15 deg |
| `volume` | Volume | 0 cc |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### X-pipe (`x_pipe`)

Two pipes touch and part again: the banks of a V engine even out each other's pulses.

Connections: `in1` (gas), `in2` (gas), `out1` (gas), `out2` (gas).

| Setting | Meaning | Default |
| --- | --- | --- |
| `diameter` | Diameter | 63 mm |
| `length` | Length of each leg | 120 mm |
| `angle` | Crossing angle | 30 deg |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Volume (`volume`)

A box that stores gas: plenum, airbox, tank, crankcase, bottle, room.

Connections: `port` (Anywhere on its edge).

| Setting | Meaning | Default |
| --- | --- | --- |
| `volume` | Volume | 2.5 L |
| `wall_temperature` | Wall temperature. Empty: ambient | automatic |
| `cooling` | Heat exchange. Heat flow per degree between gas and wall | 2 W/K |
| `pressure` | Pressure at the start. Empty: ambient | automatic |
| `temperature` | Temperature at the start | automatic |
| `gas` | Gas at the start. Name of one of the gases of this model | empty |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Restrictor (`orifice`)

A plate with a hole. Racing series use one to limit power; it chokes.

Connections: `in` (In), `out` (Out).

| Setting | Meaning | Default |
| --- | --- | --- |
| `diameter` | Hole diameter | 34 mm |
| `cd` | Flow coefficient. 0.6 for a sharp plate, 0.95 or more for a nozzle | 0.95 |

Can be measured: mass flow (`mass_flow`), pressure ratio (`pressure_ratio`).

### End cap (`cap`)

Closes a pipe or a port with a rigid wall.

Connections: `port` (gas).

## Exhaust and silencers

### Catalytic converter (`catalyst`)

Thousands of narrow channels. Cleans the gas, costs some pressure and swallows treble.

Connections: `in` (In), `out` (Out).

| Setting | Meaning | Default |
| --- | --- | --- |
| `length` | Brick length | 100 mm |
| `diameter` | Brick diameter | 105 mm |
| `cpsi` | Cells per square inch | 400 |
| `wall` | Cell wall | 0.11 mm |
| `cone` | Cone length | 60 mm |
| `active` | Burns off leftovers. Oxidises unburned fuel and CO when hot | on |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Particulate filter (`filter_dpf`)

A catalyst whose channels are plugged at alternate ends, so the gas must pass through porous walls.

Connections: `in` (In), `out` (Out).

| Setting | Meaning | Default |
| --- | --- | --- |
| `length` | Length | 150 mm |
| `diameter` | Diameter | 143 mm |
| `cpsi` | Cells per square inch | 200 |
| `drop` | Pressure loss at 300 kg/h, 600 °C. Clean 3 to 6 kPa, loaded 15 kPa and more | 6 kPa |
| `cone` | Cone length | 60 mm |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Absorption muffler (`absorber`)

A perforated pipe straight through a shell packed with wool. Little back pressure, quietens the treble.

Connections: `in` (In), `out` (Out).

| Setting | Meaning | Default |
| --- | --- | --- |
| `length` | Length | 450 mm |
| `shell` | Shell diameter | 150 mm |
| `core` | Core diameter | 57 mm |
| `porosity` | Open area of the core | 30 % |
| `hole` | Hole diameter | 3.5 mm |
| `packing` | Packing. Flow resistance: glass wool 5000 to 20000, empty shell 0 | 9000 Pa.s/m2 |
| `thickness` | Shell thickness | 1.2 mm |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Chamber muffler (`chamber_muffler`)

One or more expansion chambers in a row. Reflects sound back; tubes that reach inside add quarter-wave traps.

Connections: `in` (In), `out` (Out).

| Setting | Meaning | Default |
| --- | --- | --- |
| `length` | Length | 400 mm |
| `shell` | Shell diameter | 180 mm |
| `chambers` | Chambers | 1 |
| `tube` | Tubes between chambers. Diameter; empty: same as the pipe | automatic |
| `tube_length` | Length of those tubes | 50 mm |
| `extend_in` | Inlet tube reaches in | 0 mm |
| `extend_out` | Outlet tube reaches in | 0 mm |
| `thickness` | Shell thickness | 1.2 mm |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Muffler in three dimensions (`box_muffler`)

A chamber resolved in 3D, so sound may also travel across it. Place inlets, outlets and baffles where they really are; right up to the frequencies where plane-wave mufflers go wrong.

Connections: `in` (Inlet 1), `in2` (Inlet 2), `out` (Outlet 1), `out2` (Outlet 2).

| Setting | Meaning | Default |
| --- | --- | --- |
| `shape` | Cross-section. `round` Round; `oval` Oval; `box` Rectangular | round |
| `length` | Length | 400 mm |
| `width` | Width | 200 mm |
| `height` | Height. Oval and rectangular | 200 mm |
| `in_y` | Inlet 1, sideways. From the centre | 0 mm |
| `in_z` | Inlet 1, up | 50 mm |
| `in_depth` | Inlet 1 reaches in | 0 mm |
| `out_y` | Outlet 1, sideways | 0 mm |
| `out_z` | Outlet 1, up | -50 mm |
| `out_depth` | Outlet 1 reaches in | 0 mm |
| `in2_y` | Inlet 2, sideways | 0 mm |
| `in2_z` | Inlet 2, up | -50 mm |
| `out2_y` | Outlet 2, sideways | 0 mm |
| `out2_z` | Outlet 2, up | 50 mm |
| `baffles` | Baffle plates. Evenly spaced walls | 0 |
| `baffle_open` | Open area of the baffles. Holes or tubes, on alternating sides | 15 % |
| `packing` | Packing. Wool filling the whole box | 0 Pa.s/m2 |
| `cell` | Cell size. Smaller cells: higher frequencies, more computing. Empty: chosen from the level of detail | automatic |
| `thickness` | Shell thickness | 1.2 mm |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Helmholtz resonator (`resonator`)

A bottle on the side of the pipe that cancels one frequency.

Connections: `in` (In), `out` (Out).

| Setting | Meaning | Default |
| --- | --- | --- |
| `volume` | Volume | 1.5 L |
| `neck_diameter` | Neck diameter | 35 mm |
| `neck_length` | Neck length | 50 mm |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Quarter-wave tube (`quarter_wave`)

A dead-end branch that cancels the note whose quarter wavelength fits into it.

Connections: `in` (In), `out` (Out).

| Setting | Meaning | Default |
| --- | --- | --- |
| `length` | Length | 500 mm |
| `diameter` | Diameter | 50 mm |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

## Charging and cooling

### Compressor wheel (`compressor`)

The cold side of a turbocharger, or a centrifugal supercharger when a crankshaft drives it. Surges when it delivers more pressure than flow.

Connections: `in` (Air in), `out` (Compressed air out), `shaft` (Shaft).

| Setting | Meaning | Default |
| --- | --- | --- |
| `wheel` | Wheel outer diameter. Exducer | 60 mm |
| `inducer` | Inlet diameter. Inducer | 43.5 mm |
| `efficiency` | Best efficiency | 76 % |
| `backsweep` | Blade backsweep | 35 deg |
| `blades` | Full blades. Sets the pitch of its whine | 6 |
| `inertia` | Moment of inertia. Empty: estimated from the wheel size | automatic |
| `map` | Measured map. Replaces the calculated map. Any number of points per speed line. table with Corrected speed, Corrected flow, Pressure ratio, Efficiency | empty |
| `whine` | Whine. Loudness of the wheel's own tone, 45 dB at 1 m and full speed for 1. No published levels exist: a guess, tune it by ear | 1 |

Can be measured: speed (`speed`), torque (`torque`), angle (`angle`), mass flow (`mass_flow`), pressure ratio (`pressure_ratio`), efficiency (`efficiency`), distance to surge (`surge`).

### Turbine wheel (`turbine`)

The hot side of a turbocharger: takes energy from the exhaust and drives whatever sits on its shaft.

Connections: `in` (Exhaust in), `out` (Exhaust out), `shaft` (Shaft), `vanes` (Vane position).

| Setting | Meaning | Default |
| --- | --- | --- |
| `wheel` | Wheel diameter. Inducer | 54 mm |
| `throat` | Flow area of the housing. Smaller: earlier boost, more back pressure (small A/R) | 5 cm2 |
| `efficiency` | Best efficiency | 70 % |
| `variable` | Variable vanes. The vane signal scales the flow area between 30 and 100 % | off |
| `vane_open` | Vanes open ● | 100 % |
| `blades` | Blades | 11 |
| `inertia` | Moment of inertia | automatic |
| `map` | Measured map. Flow and efficiency over the pressure ratio. table with Pressure ratio, Corrected flow, Efficiency | empty |

Can be measured: speed (`speed`), torque (`torque`), angle (`angle`), mass flow (`mass_flow`), pressure ratio (`pressure_ratio`), efficiency (`efficiency`).

### Roots or screw blower (`blower`)

A supercharger that moves a fixed volume per turn. Boost from idle, whine included.

Connections: `in` (Air in), `out` (Air out), `shaft` (Pulley).

| Setting | Meaning | Default |
| --- | --- | --- |
| `kind` | Kind. `roots` Roots (compresses at the outlet); `screw` Twin screw (compresses inside) | roots |
| `displacement` | Displacement per turn | 1.5 L |
| `internal_ratio` | Built-in pressure ratio. Twin screw only | 1.3 |
| `leakage` | Leakage. Back flow through the gaps at 1 bar boost and 10000 rpm | 10 % |
| `mechanical` | Mechanical efficiency | 92 % |
| `lobes` | Lobes per rotor. Pitch of the whine: pulses per turn | 4 |
| `pulsation` | Pulsation. Strength of the back-flow pulses at the outlet | 1 |
| `inertia` | Moment of inertia | 0.002 kgm2 |

Can be measured: speed (`speed`), torque (`torque`), angle (`angle`), mass flow (`mass_flow`), pressure ratio (`pressure_ratio`).

### Intercooler (`cooler`)

Cools compressed air (or recirculated exhaust) in many flat tubes: denser charge, less knock.

Connections: `in` (In), `out` (Out).

| Setting | Meaning | Default |
| --- | --- | --- |
| `tubes` | Tubes. Including the passages between fins | 300 |
| `tube_diameter` | Hydraulic diameter | 4 mm |
| `core_length` | Tube length. Along the charge air | 500 mm |
| `coolant` | Cooling medium. Air or water temperature; empty: ambient | automatic |
| `tanks` | Volume of each end tank | 1.2 L |
| `heat` | Heat transfer factor. Fins and turbulators | 1.6 |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Air filter (`air_filter`)

Airbox with a filter element between its dirty and clean side.

Connections: `in` (In), `out` (Out).

| Setting | Meaning | Default |
| --- | --- | --- |
| `volume` | Box volume | 7 L |
| `drop` | Pressure loss at 300 kg/h. Clean paper element 300 to 600 Pa | 400 Pa |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

## Shafts and loads

### Dynamometer (`dyno`)

A brake that holds the engine at the speed you choose and measures torque. Switch it off and the engine revs freely.

Connections: `shaft` (Shaft).

| Setting | Meaning | Default |
| --- | --- | --- |
| `hold` | Holds the speed ● | on |
| `speed` | Speed ● | 3000 rpm |

Can be measured: speed (`speed`), torque (`torque`), angle (`angle`), power (`power`).

### Load (fan, propeller, pump) (`load`)

Takes torque that grows with speed.

Connections: `shaft` (Shaft).

| Setting | Meaning | Default |
| --- | --- | --- |
| `torque` | Torque at the reference speed ● | 20 Nm |
| `reference` | Reference speed | 3000 rpm |
| `exponent` | Grows with speed to the power. 2: fan, propeller, water pump. 0: constant | 2 |
| `inertia` | Moment of inertia | 0.01 kgm2 |

Can be measured: speed (`speed`), torque (`torque`), angle (`angle`).

### Flywheel (`flywheel`)

Inertia on a shaft.

Connections: `a` (shaft), `b` (shaft).

| Setting | Meaning | Default |
| --- | --- | --- |
| `inertia` | Moment of inertia | 0.1 kgm2 |

Can be measured: speed (`speed`), torque (`torque`), angle (`angle`).

### Gear or belt drive (`gear`)

Connects two shafts at a fixed ratio: blower belts, second crankshafts, reduction gears.

Connections: `a` (Side A), `b` (Side B).

| Setting | Meaning | Default |
| --- | --- | --- |
| `ratio` | B turns per turn of A. Negative reverses the direction | 2 |
| `efficiency` | Efficiency | 98 % |
| `inertia` | Moment of inertia at A | 0 kgm2 |

Can be measured: speed (`speed`), torque (`torque`), angle (`angle`).

### Clutch (`clutch`)

Connects or separates two shafts while they turn.

Connections: `a` (Engine side), `b` (Driven side), `engage` (Engage).

| Setting | Meaning | Default |
| --- | --- | --- |
| `torque` | Largest torque | 400 Nm |
| `engaged` | Engaged ● | 100 % |

Can be measured: speed (`speed`), torque (`torque`), angle (`angle`).

### Gearbox and vehicle (`vehicle`)

Clutch, gears and a car (or bike) to push: the engine pulls through the gears and you hear it shift.

Connections: `shaft` (Engine).

| Setting | Meaning | Default |
| --- | --- | --- |
| `mass` | Mass | 1300 kg |
| `wheel_radius` | Tyre radius | 310 mm |
| `gears` | Gear ratios. First to last, separated by commas | 3.6, 2.1, 1.45, 1.1, 0.9, 0.75 |
| `final_drive` | Final drive | 4.1 |
| `drag_area` | Drag area (Cd x A) | 0.65 m2 |
| `rolling` | Rolling resistance | 1.2 % |
| `driveline` | Driveline efficiency | 92 % |
| `shifting` | Shifting. `auto` By itself; `manual` With the gear control | auto |
| `shift_up` | Shifts up at. Empty: at the red line | automatic |
| `shift_time` | Shift time | 180 ms |
| `gear` | Gear ●. `0` Neutral; `1` 1; `2` 2; `3` 3; `4` 4; `5` 5; `6` 6; `7` 7; `8` 8 | 1 |
| `brake` | Brake ● | 0 % |
| `slope` | Uphill ● | 0 % |

Can be measured: speed (`speed`), torque (`torque`), angle (`angle`), road speed (`road_speed`), gear (`gear`).

### Electric motor (`motor`)

Drives or brakes a shaft: hybrid boost, electric turbo, starter-generator.

Connections: `shaft` (Shaft), `demand` (Demand).

| Setting | Meaning | Default |
| --- | --- | --- |
| `torque` | Largest torque | 50 Nm |
| `power` | Largest power | 20 kW |
| `demand` | Demand ●. 1: full drive, -1: full braking | 0 |
| `inertia` | Moment of inertia | 0.001 kgm2 |

Can be measured: speed (`speed`), torque (`torque`), angle (`angle`).

## Sensors and control

### Knob (`knob`)

A slider that appears in the control panel and sends its value anywhere.

Connections: `out` (Value).

| Setting | Meaning | Default |
| --- | --- | --- |
| `name` | Name | Knob |
| `value` | Value ● | 0.5 |
| `lo` | Smallest | 0 |
| `hi` | Largest | 1 |
| `unit` | Unit shown | empty |

### Sensor (`sensor`)

Reads a value from the pipe or part it is mounted on.

Connections: `tip` (Measuring point), `out` (Value).

| Setting | Meaning | Default |
| --- | --- | --- |
| `quantity` | Measures | pressure |
| `filter` | Averages over. Smooths out single pulses | 20 ms |

### PID controller (`pid`)

Moves its output until the measured value meets the target.

Connections: `target` (Target), `measured` (Measured), `out` (Output).

| Setting | Meaning | Default |
| --- | --- | --- |
| `target` | Target if not connected ● | 0 |
| `kp` | P ● | 1 |
| `ki` | I (per second) ● | 1 |
| `kd` | D (seconds) ● | 0 |
| `lo` | Smallest output | 0 |
| `hi` | Largest output | 1 |
| `start` | Output at the start | 0 |

### Lookup table (`lookup`)

Turns one or two inputs into an output by a curve or map.

Connections: `x` (Input), `y` (Second input), `out` (Output).

| Setting | Meaning | Default |
| --- | --- | --- |
| `curve` | Curve. table with Input, Output | empty |
| `map` | Map. Used when the second input is connected. table with Input, Second input, Output | empty |

### Formula (`math`)

Calculates its output from up to four inputs, for example  a * 0.5 + max(b, 2).

Connections: `a` (a), `b` (b), `c` (c), `d` (d), `out` (Output).

| Setting | Meaning | Default |
| --- | --- | --- |
| `formula` | Formula. + - * / ** ( ) min max abs sqrt sin cos exp log clip(x, lo, hi) step(x) and t, the time in seconds | a |

### Switch with hysteresis (`relay`)

Switches on above one value and off below another.

Connections: `in` (Input), `out` (Output).

| Setting | Meaning | Default |
| --- | --- | --- |
| `on_at` | On above ● | 1 |
| `off_at` | Off below ● | 0.8 |
| `on` | Output when on | 1 |
| `off` | Output when off | 0 |

### Signal generator (`generator`)

Steps, ramps, sines or a table over time.

Connections: `out` (Output).

| Setting | Meaning | Default |
| --- | --- | --- |
| `shape` | Shape. `table` Table over time; `sine` Sine; `square` Square; `ramp` Ramp | table |
| `curve` | Table. table with Time, Value | empty |
| `offset` | Middle | 0 |
| `amplitude` | Amplitude | 1 |
| `frequency` | Frequency | 1 Hz |
| `repeat` | Repeats | off |

### Lag (`delay`)

Smooths a signal like a slow actuator.

Connections: `in` (Input), `out` (Output).

| Setting | Meaning | Default |
| --- | --- | --- |
| `time` | Time constant ● | 0.1 s |

## Instruments

### Blown edge (`mouth_hole`)

An air jet across a hole with a sharp edge: flutes, organ pipes, bottles, whistles.

Connections: `bore` (Into the pipe or bottle).

| Setting | Meaning | Default |
| --- | --- | --- |
| `area` | Hole area | 60 mm2 |
| `length` | Hole depth | 5 mm |
| `blow` | Blowing pressure ●. In multiples of the full pressure below | 1 |
| `pressure` | Full pressure | 500 Pa |
| `window` | Distance lips to edge | 7.5 mm |
| `height` | Jet thickness | 1 mm |
| `offset` | Jet offset | 0.1 mm |
| `lip` | Lip position ● | 1 |
| `turbulence` | Breath noise | 2 % |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Reed mouthpiece (`reed_mouth`)

A cane reed that the breath pushes shut: clarinet, saxophone.

Connections: `bore` (Into the bore).

| Setting | Meaning | Default |
| --- | --- | --- |
| `pressure` | Full breath pressure | 5 kPa |
| `blow` | Breath ● | 0.62 |
| `area` | Opening at rest | 12 mm2 |
| `frequency` | Reed frequency | 2400 Hz |
| `damping` | Damping | 0.25 |
| `rest` | Rest opening | 0.75 mm |
| `closing_pressure` | Pressure that closes it. Pa | 6000 |
| `width` | Reed width | 13 mm |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Brass mouthpiece (`lips`)

The player's lips, pushed open by the breath: trumpet, trombone, tuba.

Connections: `bore` (Into the bore).

| Setting | Meaning | Default |
| --- | --- | --- |
| `pressure` | Full breath pressure | 6 kPa |
| `blow` | Breath ● | 1 |
| `frequency` | Lip frequency | 220 Hz |
| `tension` | Lip tension ● | 1 |
| `damping` | Damping | 0.12 |
| `rest` | Rest opening | 0.1 mm |
| `lift_per_pascal` | Opening per pascal. m/Pa | 2e-07 |
| `width` | Lip width | 12 mm |
| `max_lift` | Largest opening | 3 mm |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Tone hole (`tone_hole`)

A finger hole: open it and the pipe gets shorter.

Connections: `bore` (On the pipe).

| Setting | Meaning | Default |
| --- | --- | --- |
| `diameter` | Diameter | 7 mm |
| `length` | Depth | 4 mm |
| `open` | Open ●. 0 closed, 1 open | 1 |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

## Openings and measuring

### Open air (`open_air`)

The atmosphere. Sound leaves here and reaches the microphones. A free pipe end does the same; use this part to set the kind of opening.

Connections: `port` (Opening).

| Setting | Meaning | Default |
| --- | --- | --- |
| `opening` | Opening. `unflanged` Free pipe end; `flanged` Flush in a wall; `none` Silent (no sound radiated) | unflanged |
| `pressure` | Pressure. Empty: ambient | automatic |
| `temperature` | Temperature. Empty: ambient | automatic |

### Pressure supply (`supply`)

Air (or any gas) at a pressure you set: compressed air line, lungs, boost from elsewhere.

Connections: `port` (Outlet), `level` (Pressure command).

| Setting | Meaning | Default |
| --- | --- | --- |
| `pressure` | Pressure above ambient | 1 bar |
| `level` | Level ●. Scales the pressure | 1 |
| `temperature` | Temperature. Empty: ambient | automatic |
| `gas` | Gas. Name of one of the gases of this model | empty |

Can be measured: pressure (`pressure`), temperature (`temperature`), density (`density`), share of burned gas (`gas1`), share of fuel vapour (`gas2`).

### Loudspeaker (`speaker`)

Test sound: sweeps, tones or noise, for measuring mufflers and resonances.

Connections: `port` (Into the pipe).

| Setting | Meaning | Default |
| --- | --- | --- |
| `sound` | Sound. `sweep` Sweep; `sine` Tone; `noise` Noise; `pulse` Pulses | sweep |
| `frequency` | Frequency (or start of the sweep) ● | 50 Hz |
| `frequency_end` | End of the sweep | 3000 Hz |
| `period` | Sweep time | 2 s |
| `level` | Volume flow ●. m³/s, peak | 0.001 |

### Microphone (`microphone`)

Hears every opening, the engine block and thin walls, each with its distance and direction.

| Setting | Meaning | Default |
| --- | --- | --- |
| `name` | Name | Microphone |
| `near` | Near. Name of the opening it is placed at; empty: the exhaust | empty |
| `distance` | Distance | 0.5 m |
| `angle` | Angle to the axis | 45 deg |
| `height` | Height above the ground. Empty: no ground | automatic |
| `pass_speed` | Drives past at. Not zero: the vehicle passes the microphone, with Doppler shift | 0 km/h |

### Probe (`probe`)

Shows a value as a curve and lets you hear it. Drop it on a pipe or part.

Connections: `tip` (Measuring point).

| Setting | Meaning | Default |
| --- | --- | --- |
| `quantity` | Shows | pressure |
| `name` | Name | empty |

