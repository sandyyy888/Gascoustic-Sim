# How the program is put together

For people who want to change the program. Users find their guide in the README.

```
description (YAML)  ->  Model (parts, pipes, links)  ->  Network (nodes, pipe grids, valves)  ->  kernels
     ^                        ^                                                                    |
     |  engine:/pipes: short  |  parts/expand.py                                                   v
     |  forms are expanded    |                                              captures, sound, probes -> window
```

* `parts/library.py` defines every part: settings, ports, texts. Sidebar, property panel, file checks
  and the reference all come from it (`GET /library.json`).
* `parts/model.py` reads and checks a description. `parts/build.py` turns each part into nodes, pipes,
  valves and so on. `parts/expand.py` turns the short `engine:` form into parts.
* `net/` is the 1D solver, `field2d/` the 2D solver, `audio/` the way from gas to sound,
  `studio/` studies, calibration and analysis, `gui/` server and window.

## The model format

```yaml
name: My engine
description: What it is
ambient: {pressure: 1.013 bar, temperature: 25 degC, humidity: 0 %}
fuel: gasoline            # engines; or  gas: [air, helium]  for anything else
octane: 95
variables: {primary: 380 mm}
parts:
  cyl1: {type: cylinder, at: [600, 200], bore: 86 mm, stroke: 86 mm, fires_at: 0 deg}
  iv1:  {type: valve, at: [580, 118], role: intake, diameter: 33 mm, count: 2}
pipes:
  runner1: {from: plenum.port:0.25, to: iv1.port, length: 330 mm, diameter: 40 mm, via: [[400, 110]]}
  primary1: {from: ev1.port, to: col.in, length: =primary, diameter: 40 mm}
  tail: {from: muffler.out, to: [1700, 300], length: 0.5 m, diameter: 57 mm}
links:
  - [iv1.seat, cyl1.head:0.3]
  - [cyl1.crank, crank.pins]
  - [plug1.tip, cyl1.head:0.5]
  - [inj1.tip, runner1@0.9]
probes:
  - {id: p1, pipe: primary1, x: 30 mm, quantity: pressure, label: Exhaust port 1}
  - {id: p2, part: cyl1, quantity: pressure}
microphones: [...]        # as before, or microphone parts
run: {rpm: 3000 rpm, throttle: 1}
```

* `at` is the centre of the symbol in drawing units (grid 10). `turn` (0, 90, 180, 270) rotates clockwise,
  `flip: true` mirrors left-right before turning. `size: [w, h]` for resizable symbols. `label` is shown under it.
* A pipe end is `part.port`, or `[x, y]` for a free end, which is open to the air. `via` holds the bend
  points of the drawing. The drawn length means nothing.
* `part.port:0.25` is the position along a port that is a line (`strip`), 0 at its first point, 1 at its
  last; `strip: "edge"` is the outline of the symbol, clockwise from the top left corner. It only
  matters for the drawing.
* `pipe@0.35` (share of the length) or `pipe@120 mm` is a place on a pipe, for injectors, sensors, probes.
* A link joins two ports of the same kind directly: gas to gas is a flange without length, shaft to
  shaft a rigid coupling, signal out to signal in a wire, mount to a cylinder head, pipe or volume.
  Linked gas and mount ports sit on each other in the drawing and move together.
* Any setting may be `=expression` with names from `variables`.
* Numbers inside tables are in the unit shown in the table's header; elsewhere a number without unit is SI.

## Messages between window and server

JSON over one WebSocket `/ws`; binary messages as described in `gui/live.py` (`packed`).

Window to server (`cmd`):

| cmd | arguments | meaning |
| --- | --- | --- |
| `hello` | | send everything needed to draw the page |
| `load` | `source` | open an example or file by name |
| `open_text` | `text`, `name` | open a description the user picked from disk |
| `model` | `model`, `why` | replace the model after an edit; the server checks, rebuilds and continues |
| `param` | `id`, `key`, `value` | change one setting (of a part or pipe); live settings act at once, others rebuild |
| `new`, `wizard` | `spec` | empty workbench / complete engine from a few numbers |
| `save` | `name`, `overwrite` | write to the user's project folder |
| `projects` | | list saved projects |
| `set`, `mode`, `pause`, `restart`, `listen`, `detail`, `window`, `note`, `render`, `sweep`, `cancel`, `field` | as before | running the simulation |
| `probe_add`, `probe_move`, `probe_remove`, `probe_quantity` | as before, plus `part` | probes act without rebuilding |
| `tool` | `tool`, `args` | start a study, calibration... (`gui/jobs_tools.py`) |

Server to window (`type`):

| type | content |
| --- | --- |
| `model` | `model` (the format above as JSON), `source`, `saved` (name or null) |
| `problems` | `items: [{level: error/warning/info, id, key, text}]`; `id` is a part or pipe |
| `bound` | where to find live data: `pipes: {id: {start, n, d: [...], length, channels}}`, `parts: {id: {...}}`, `nodes`, `valves`, `rotors` (lists of ids, in array order) |
| `project` | name, kind (`model` or `field`), gases, ambient, mics, quantities, rate, detail, meta |
| `probes`, `controls`, `status`, `paused`, `busy`, `ready`, `error`, `hint`, `listen`, `job`, `sweep`, `text`, `field`, `presets` | as before |
| `tool` | progress and results of tools |

`bound.parts[id]` holds what applies: `node` (index into nodes), `cells: [[start, n, role]]` (parts that contain
pipes; role names a region of the symbol such as `in`, `core`, `shell`, `chamber1`), `cyl` (index) with
`r`, `l`, `cr`, `period`, `phase`, `valve` (index), `lift` (largest, m), `rotor` (index), `ratio`, `neck`.

Capture (binary type 2): header as before plus `valves` and `rotors` (counts); after the node block come
`valve lift [snaps, valves]` (0..1 of the largest opening) and `rotor angle [snaps, rotors]` in degrees, both
float32, then the probe traces.

### Additions made for the window

* `model` carries `drawing: true` when only the drawing, names or probes changed: no rebuild is needed.
  `at`, `turn`, `flip`, `size`, `label`, `via` and `locked` never change the physics, except the places of
  junctions with `angles: drawn` and of the pipes at them.
* Model keys that only concern the drawing: `comments: [{at: [x, y], text}]` and `locked: true` of a part.
* A sensor or probe may be linked to a part as a whole: `[sensor1.tip, crank]`.
* `probe_add` may bring its own `id` and `label`. The window has already entered the probe in its model.
* Window to server also: `text` (answer: `text` with the description as YAML) and `apply` with `text`
  (answer: `model` with `edit: "Edit text"`, which the window keeps as one step for undo, or `error`).
* Server to window also: `saved {name}` after `save`; `error` with `code: "exists"` and `name` when the name is
  taken and `overwrite` is false; `projects {items: [{name, changed, source}], folder}`.
* After `model` and `param` messages the server does not send `model` back, only `project`, `bound`, `probes`,
  `controls`, `problems` and `ready`.
* `project.engine` is true when there are cylinders or rotors; `project.kind` is `model` or `field`.
* `presets` items may have a `description`; its first sentence is shown under the name.
* `wizard` `spec`: `name`, `kind` (four-stroke, two-stroke, rotary), `cylinders`, `layout` (inline, v, flat), `angle`,
  `bore`, `stroke`, `compression_ratio`, `valves`, `fuel`, `induction` (natural, turbo, blower), `exhaust` (street, sport,
  open), `redline`. Quantities are text with units.
* `bound.pipes[id].cells`: `[[start, n], ...]`, in order along the pipe. `bound.parts[id].area`: largest opening
  in m2; `valves` in a capture hold the open area.
* Probe items: `at: {pipe, x}` or `{part}`, `unit` as the SI unit of the streamed values.
* Capture header: `fields` (default `["p", "T", "u", "y"]`; a fifth, `"k"`, is the turbulence) and `node_fields`. The
  probe traces at the end are gone: the stream (type 5) brings them.

The window is made of `app.js` (shell, messages, menus), `model.js` (document, undo, connection rules), `route.js`
(geometry), `canvas.js` (drawing board), `symbols.js`, `live.js` (captures as colours), `library.js` (parts, tree),
`inspector.js` (settings, tables), `console.js` (sound, controls, figures), `dialogs.js`, `ui.js`, `units.js` and the graphs in
`scopes.js`, `scope-engine.js`, `scope-worker.js`. `tools/mock_window.py` serves it with invented data.
