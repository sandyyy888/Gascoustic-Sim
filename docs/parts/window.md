# The window

One window for building, running and measuring. The simulation keeps running while you change things.

| Where | What |
| --- | --- |
| Top | Menus, and a toolbar for the most used commands |
| Left | **Parts**: everything you can drag onto the board. **Model**: a list of what is on it |
| Middle | The **board**, with your model and the gas in colour |
| Right | **Settings** of what you selected. **Controls**: speed, throttle, notes, what you listen to |
| Bottom | **Graphs** and spectrum, with the engine's figures above them. **Messages**: what is missing or impossible |
| Bottom line | Speed of the calculation, level of detail, how many pictures per second the graphs reach |

Drag the bars between the panels to resize them; a double click restores the size. The View menu hides
panels. Sizes and choices are remembered.

## First engine in five minutes

1. **File, New engine…** Choose cylinders, bore and stroke, press *Build engine*. It runs at once.
2. Press **Sound**.
3. Open **Controls** on the right and move the speed. *Rev freely* turns the brake off; hold the
   accelerator button or the W key.
4. Click an exhaust pipe on the board. On the right, change *Length* and press Enter. Listen.
5. **File, Save**.

To build from nothing: **File, New empty workbench**, then drag parts from the left.

## Connecting

Parts have small handles. Their shape tells what they carry:

| Handle | Carries | Joined by |
| --- | --- | --- |
| Ring | Gas | a pipe |
| Square | Rotation | a shaft |
| Triangle | A signal | a wire |
| Diamond | Something that is mounted: plug, injector, sensor | sits directly on a cylinder, pipe or box |

* **Drag from a handle to another part.** Everything that fits lights up. You may drop anywhere on the
  part; the nearest fitting handle is taken. If it does not fit, the window says why.
* **Drop a pipe on nothing:** its end is open to the air.
* **Drop a pipe on another pipe:** a junction appears and the pipe branches.
* **Hold Alt while dropping:** the two parts are joined directly, without a pipe.
* **Docking:** drag a valve, plug, injector or port close to a cylinder and it jumps into place, turned the
  right way. It then moves with the cylinder. Pull it away to take it off. Alt keeps parts apart.
* **Drop a throttle, muffler or catalyst on a pipe:** it goes into the pipe, which is cut in two.
* **Move the end of a pipe:** select the pipe and drag the dot at its end.

The drawn length of a pipe means nothing. Only the *Length* in its settings counts. The angles at a
junction do count, unless you switch that off in its settings.

## Settings

* A number without a unit takes the unit shown beside the field. `3.4 in`, `1.2 bar` and `90 °C` work too.
  Click the unit to convert.
* Grey text is the standard value; *auto* means the program chooses. The round arrow goes back to it.
* Click a field to see what it means. Arrow up and down change it in small steps (Shift: ten times more,
  Alt: ten times less).
* Red text says why a value is not accepted. Nothing is changed until it is right.
* Select several parts to change them together. *mixed* means they differ now.
* **Formulas:** with nothing selected, add a variable such as `primary = 380 mm`. Then type
  `=primary*1.1` in any field.
* **Tables** (cam curves, flow bench data, maps): copy cells in a spreadsheet, click the first cell of the
  table, press Ctrl+V. The curve is drawn beside it.

## Graphs

The graphs, the spectrum and the figures are drawn with every picture your screen can show.

* Add a measuring place with the **Probe** tool, then click a pipe or a part. Drag its number to move it.
* Each row: choose the quantity, *Listen* to hear it, `⋯` to rename it, remove it, or show it together with
  another probe of the same unit.
* **Wheel** over a graph: look closer. **Shift and drag**: move along. **Double click**: show everything.
* In an engine the axis is the crank angle. *Newest cycle* can also show the 4 or 16 cycles before it.
* The four buttons at the top right of the graphs: hold the picture; two cursors A and B with their
  difference; whole axis; save what you see as a table (CSV).
* For instruments the line above the graphs is a tuner: note, cents and hertz.

## Menus

| Menu | Entries |
| --- | --- |
| **File** | New engine…, New empty workbench, Open example…, Open project…, Open file…, Save, Save as…, Description as text…, Export picture of the drawing, Bring back unsaved work |
| **Edit** | Undo, Redo, Cut, Copy, Paste, Duplicate, Delete, Select all, Rotate right, Rotate left, Mirror, Align, Disconnect, Lock or unlock position, Save as own part…, Find a part… |
| **View** | Show everything, Zoom to selection, Actual size, Zoom in, Zoom out, Colour shows, Gas in colour, Values at the probes, Figures in horsepower and psi, Names, and one entry for each panel |
| **Simulation** | Pause, Start again, Hold speed, Rev freely, Record…, Power curve… |
| **Tools** | Studies and analysis. Each opens as a page beside the drawing |
| **Help** | First steps, Keyboard and mouse, About |

**Right click** on a part or pipe shows what you can do with it: *Replace by* swaps a muffler for another kind
and keeps its pipes; *Insert here* puts something into a pipe.

**Save as own part…** keeps the selected group. It appears under *My own parts* in every model, in this
browser. Right click there deletes it.

## Keyboard and mouse

| Key | Does | Key | Does |
| --- | --- | --- | --- |
| Ctrl+Z, Ctrl+Y | Undo, redo | V | Select |
| Ctrl+C, X, V | Copy, cut, paste | C | Connect |
| Ctrl+D | Duplicate | P | Probe |
| Ctrl+A | Select all | N | Note on the drawing |
| Delete | Remove | 0 | Show everything |
| R, Shift+R | Rotate right, left | 1 | Actual size |
| F | Mirror | +, − | Zoom |
| Arrow keys | Move one step (Shift: a tenth) | F9 | Graphs on or off |
| Tab, Enter | Next part, its settings | Space | Pause, continue |
| Ctrl+F | Find a part | Ctrl+Enter | Start again |
| Ctrl+S, Ctrl+O | Save, open a project | M | Sound on or off |
| Ctrl+E | Description as text | W | Accelerator (rev freely) |
| Escape | Stop what you are doing | F1 | This list |

Wheel: zoom. Space or the middle button and drag: move the view. Two fingers on a touch pad: move, pinch to
zoom. Ctrl while dragging: place freely, without the grid. Double click on a pipe: add a bend; on a bend:
remove it.

## Good to know

* The picture of the machine is slow motion, taken once per second and drawn at most 20 times per second. The
  graphs are live.
* No window can show more pictures than the screen. The bottom line shows the rate that is reached. On
  battery, browsers often reduce it.
* Unsaved work is kept in the browser. After a crash: **File, Bring back unsaved work**.
* Two-dimensional experiments open in the same window with their own tools above the picture.
