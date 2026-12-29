# Exhaust noise of a Suzuki TS125: what was given and what was assumed

Source: A. D. Jones and G. L. Brown, *Determination of two-stroke engine exhaust noise by the method of characteristics*, NASA TM-84061, June 1981,
<https://ntrs.nasa.gov/citations/19820005954> (public use permitted). Written before the measured curves (figures 7 to 14) were looked at. Known beforehand, because the text mentions
them: the measured peaks of the radiated sound are 12 Pa (0.4 m pipe), 22 Pa (1.3 m pipe) and 6 Pa (tuned chamber). The solver was not changed for this test.

**Given:** bore x stroke 56 x 50 mm, compression ratio 6.7, crankcase compression 1.3, ignition 21 to 23 deg before top dead centre, inlet opens 70 before and closes 70 deg after top dead
centre, exhaust opens 98 and transfer 116 deg after top dead centre, port areas 4.032 cm2 (exhaust) and 6.16 cm2 (transfer). Pipes 40 mm wide: 0.4 m, 1.3 m, and a chamber 1.38 m long, 100 mm at its
widest, with a 22 mm tailpipe. Measuring points along the pipes. 4000 rpm "high load"; the noise of the 1.3 m pipe at 6000 rpm "low load". Microphone 5 m from the outlet.

**Assumed:**

| Quantity | Value | Why |
| --- | --- | --- |
| Meaning of 6.7 | measured from exhaust closing, 10.0 geometrically | custom of Japanese makers for two-strokes |
| Connecting rod | 100 mm | twice the stroke, usual |
| Exhaust and transfer width | 21.9 and 53.6 mm | area divided by the height that follows from the timing |
| "High load" | throttle fully open | no number given |
| "Low load" (6000 rpm) | throttle 25 % open; 15 and 40 % as a check | no number given |
| Carburettor | 24 mm, open mouth, lambda 0.88 | usual for this engine; filter unknown |
| Inlet port | 5 cm2, as a rotary valve with the same timing | area not given; the piston skirt port is symmetrical too |
| Inlet and transfer ducts | 100 mm x 26 mm; 60 mm x 28 mm | typical |
| Ignition | 22 deg before top dead centre | middle of the range |
| Chamber: start of the cone 0.36 m, belly 0.83 to 0.93 m, tailpipe from 1.15 m | | read off the drawing, which is only roughly to scale |
| Outlet and microphone height | 0.65 m, hard ground | follows from "destructive interference would first occur near 1 kHz" |
| Angle to the pipe | 45 deg | not given; matters little below 2 kHz |
| Heard | only the exhaust opening | the paper compares only that; the version with the intake is listed too |
