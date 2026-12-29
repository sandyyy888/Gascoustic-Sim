# Assumptions of the blind models

Written before the first simulated torque was looked at. Source of all engine data: `geometry.md` only.
"SD" = the simulator's own default (frozen commit 7f1bb54). The section "Log" at the end lists what changed after the first run.

## Both engines

| Subject | Choice | Reason |
| --- | --- | --- |
| Firing order | 1-3-4-2, even 180 deg | missing in the sheet; standard for these fours, SD |
| Lift curve | the sheet's curve (every 4th of 100 points, so fraction = 4k/99), closed to zero at both ends, monotone cubic (PCHIP) to 1 deg steps | sheet has priority; smooth interpolation avoids kinks |
| Valve spring dynamics | off (valve follows the curve exactly) | the curve is given, spring data are not |
| Valve open area | seat cone frustum at 45 deg between inner seat diameter and head diameter (Blair), limited by the throat area; inner seat = throat = 0.88 x head diameter, stem = 0.22 x head diameter | the flow coefficients refer to "the smaller of seat-cone area and port area". 0.88 / 0.22 are the ratios inside the simulator's default valve. Cross-check on geometry only: total throat is 1247 mm2 (VW intake) and 1026 mm2 (VW exhaust), against 1200/1020 and 970 mm2 at the valve end of the sheet's pipes |
| Flow coefficients | column "pressure ratio 1.2", intake from the inflow table, exhaust from the outflow table, multiplied by the area above and divided by the curtain area (pi x d x lift) that `flow_curve` uses | sheet; instruction |
| Reverse flow | the same coefficients in both directions | the frozen simulator offers `cd_reverse`, but the setting is not used anywhere in its code, so the sheet's other-direction table cannot be applied |
| Ambient | 25 C, 1013 mbar, 30 % relative humidity | the sheet gives 25 C / 1013 mbar for the Nissan; used for the VW (missing) too as it is the same author. 30 % is about the 1 kPa vapour pressure of ISO 1585 |
| Throttle | wide open | full-load curves |
| Combustion | SD turbulent flame, efficiency 0.97, ca50 not used, turbulence 1.0, tumble 0.35, cycle variation 3 % | the author's 55 deg burn duration is a model input, not a measurement |
| Spark | fixed at the listed value at each speed, no knock control | sheet |
| Fuelling | port injection at 90 % of the runner, SD wall film | SD |
| Cylinder walls | SD: from the heat balance, coolant 90 C, heat factor 1.0 | missing |
| Friction | SD Chen-Flynn: constants of the simulator for four-strokes, accessories 0 kW | missing |
| Blow-by, crevice | SD | missing |
| Cylinder-to-cylinder spread | 0 | unknown, average should be zero |
| Intake runner | profile of the sheet, plenum to valve, no extra port; wall SD (ambient + 25 K); roughness SD; entry "rounded" (loss 0.1, SD); no bends (SD, not in the sheet) | sheet says the runner includes the port |
| Exhaust pipe | one separate pipe per cylinder with the sheet's profile from valve to first box, 90 deg of bends (SD for primaries), ending in a reservoir of burned gas at the listed back pressure and exhaust temperature | the junction layout is missing; the only known geometry is the path from valve to box, and the back pressure belongs to its end. Interaction of cylinders before the box is thereby neglected |
| Exhaust port wall | first 85 mm (VW, where the area table reaches the 38 mm pipe) or 80 mm (Nissan, as long as the intake port) at 480 K, the rest finds its own temperature | SD port wall temperature; the table starts at the valve, so no extra port length is added |
| Numerics | 32 kHz; warm-up of the simulator, then at least 2 s more so that the walls settle, then the mean of 12 cycles | wall time constants in the code are 0.4 to 0.7 s, longer than the simulator's own warm-up |

## Volkswagen 1.6 20V

| Subject | Choice | Reason |
| --- | --- | --- |
| Valves | intake count 3, exhaust count 2 | sheet |
| Angles | intake opens 341, closes 620; exhaust opens 116, closes 397 deg after firing TDC | 19 BTDC / 80 ABDC / 64 BBDC / 37 ATDC |
| Runner length baseline | 758 mm (area table), not 765 mm | the table is more specific |
| Plenum | 1.28 L (0.8 x displacement) | missing, SD |
| Throttle | 64.5 mm | missing, SD formula |
| Duct, airbox, snorkel | 450 x 72 mm, 6 L, 250 x 72 mm | missing, SD |
| Lambda, baseline | 0.92 up to 5000 rpm, 0.90 above | not measured; the two runner tests on the same engine family and same laboratory average 0.918 up to 5000 and 0.90 above |
| Spark, back pressure, baseline | table "Operating points, baseline engine" | sheet |
| Spark, lambda, T and p, tests A and B | the tables of the tests; spark as run, not the knock limit | sheet |
| Fuel | gasoline, octane 95 | sheet |
| Spark plug | central (SD) | five-valve head has a central plug |
| Red line | 7000 rpm | only sets the limiter; above all tested speeds |

## Nissan 2.4 8V

| Subject | Choice | Reason |
| --- | --- | --- |
| What is modelled | all four cylinders; runner of cylinder 1 open to the air, 2 to 4 on the plenum; all four runners have the tested length | test arrangement in the sheet; torque of an engine on a dynamometer is that of all four cylinders |
| Extra output | `results_cylinders.csv` lists each cylinder's own imep and VE, so that cylinder 1 alone can be compared if the measurement turns out to be of cylinder 1 | the sheet does not say which torque was measured |
| Cam | the VW exhaust lift shape for both valves, 9.5 mm, stretched over the stated opening periods (intake 340 to 580, exhaust 120 to 390 deg) | the sheet says the author did the same; engine's own cam is missing. The stated angles are taken as the ends of the whole period |
| Flow coefficients | the VW table over lift / maximum lift with the Nissan valve sizes (38 / 34 mm) | sheet, author's choice |
| Runner, main result ("drawing") | port 80 mm at 35 mm; tract 35 mm stubs of 40 mm at both ends, 34 mm between them | drawing says 35 mm stubs and 34 mm extension pipes; stub length 40 mm is a guess with little effect |
| Runner, second set ("model30.8") | constant 745 mm2 = 30.8 mm over the full length | author's model |
| Plenum | 5.0 L | sheet (derived) |
| Throttle | 54 mm, short 150 x 54 mm inlet pipe open to the air, no airbox | neck bore from the sheet; experimental manifold, no air cleaner mentioned |
| Exhaust | 900 x 35.0 mm at every cylinder | the sheet gives it for cylinder 1; the others are unknown, so the same |
| Lambda | 1.05 | the only value in the sheet (author's model input); sheet has priority over my own guess of about 0.9 for full load |
| Fuel | gasoline, octane 97 | sheet |
| Spark plug | half-way to the cylinder wall (position 0.5) | two valves leave no room for a central plug |
| Red line | 6500 rpm | above all tested speeds |
| Back pressure, spark | the table of each runner length, also for the second set | sheet |

## Outputs

`results.csv` (engine figures, mean of 12 cycles), `results_cylinders.csv` (imep and VE per cylinder; cylinder 1 of the Nissan is the one open to the air),
`checks.csv` (speed held, reservoir state, misfires, drift of the wall temperatures over the 12 averaged cycles). `knock_index` is the highest of the four cylinders.

## Log

No assumption in the tables above was changed after the first run. Items 1 and 2 were script errors found before anything had been simulated, item 3 is a check, items 4 and 5 concern only the output files.

1. Before the first simulation (the model did not build): the gas of the exhaust reservoirs is called `burned` in the simulator, not `burned gas`.
2. Before the first simulation (the model did not build): the short form adds a probe on its own tailpipe, which no longer exists; its probes are removed.
3. Check of the built model before the first simulation: duration above 1 mm lift 206.5 / 210.0 deg (sheet 207 / 210), firing phases 0/540/180/360 for cylinders 1 to 4, displacement 1595.4 and 2388.9 cc, profiles, reservoirs and spark as intended. No change needed.
4. After the runs: the script that joins the partial files first put rows of `results_cylinders` into `results.csv` (file name pattern too wide). Only the joining was repeated, no simulation.
5. After the runs: the plenum column of `checks.csv` was renamed. It is a sample at one crank angle per cycle, not a mean pressure.

## Blindness

- No measured torque was seen: not in `geometry.md`, and nothing else under the scratchpad folder, no session log and no web page was opened.
- Simulated values were first seen when the finished `results.csv` was checked. Nothing was adjusted afterwards.
- `geometry.md` does contain measured operating data (spark, lambda, exhaust pressure and temperature by speed) and names the engines. No torque or power figure remembered from elsewhere was used for any choice.
