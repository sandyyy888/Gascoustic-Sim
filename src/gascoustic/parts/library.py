"""The parts bin: every component that can be dragged onto the workbench.

This one file drives the sidebar, the property panel, the checks of a description and its
documentation. What a part does physically is defined in build.py.

Drawing units: the canvas grid is 10. Port positions are relative to the centre of the symbol.
Port kinds: gas (pipes, flanges), shaft (rotation), signal (control), mount (plugs, injectors,
sensors that sit in a wall).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Param:
    id: str
    label: str
    dim: str = "number"  # a dimension of units.py, or: count, choice, switch, text, table, signal
    default: Any = None  # SI value; None: chosen by the program ("auto")
    unit: str = ""
    lo: float | None = None
    hi: float | None = None
    choices: list | None = None  # [(value, label)]
    columns: list | None = None  # tables: [(id, label, dim, unit)]
    help: str = ""
    group: str = "Main"
    advanced: bool = False
    live: bool = False  # can be changed while running without rebuilding


@dataclass
class Port:
    id: str
    kind: str
    at: tuple
    dir: tuple = (1, 0)
    label: str = ""
    many: bool = False  # accepts more than one connection
    strip: tuple | None = None  # connections may sit anywhere on this line (x0, y0, x1, y1), or "edge"
    io: str = ""  # signals: "in" or "out"
    optional: bool = True  # an unconnected gas port is open to the air


@dataclass
class PartType:
    id: str
    title: str
    category: str
    summary: str
    size: tuple
    ports: list
    params: list
    symbol: str = ""
    keywords: str = ""
    resizable: bool = False
    signals: list = field(default_factory=list)  # what a sensor or scope can read here: (id, label, dim, unit)


CATEGORIES = [
    ("engine", "Engine"), ("valves", "Valves and ports"), ("pipes", "Pipes and volumes"), ("exhaust", "Exhaust and silencers"),
    ("boost", "Charging and cooling"), ("mechanics", "Shafts and loads"), ("control", "Sensors and control"),
    ("instruments", "Instruments"), ("air", "Openings and measuring"),
]

# --- short hands ------------------------------------------------------------------------------------
P = Param
gas = lambda id, at, d, label="", **k: Port(id, "gas", at, d, label, **k)  # noqa: E731
shaft = lambda id, at, d, label="", **k: Port(id, "shaft", at, d, label, **k)  # noqa: E731
sig_in = lambda id, at, d, label="", **k: Port(id, "signal", at, d, label, io="in", **k)  # noqa: E731
sig_out = lambda id, at, d, label="", **k: Port(id, "signal", at, d, label, io="out", many=True, **k)  # noqa: E731


def mm(id, label, default, lo=0.0, hi=50.0, help="", **k):
    return P(id, label, "length", default, "mm", lo, hi, help=help, **k)


def deg(id, label, default, lo=-360.0, hi=1080.0, help="", **k):
    return P(id, label, "angle", default, "deg", lo, hi, help=help, **k)


def num(id, label, default, lo=None, hi=None, help="", unit="", **k):
    return P(id, label, "number", default, unit, lo, hi, help=help, **k)


def count(id, label, default, lo=1, hi=100, help="", **k):
    return P(id, label, "count", default, "", lo, hi, help=help, **k)


def pct(id, label, default, lo=0.0, hi=1.0, help="", **k):
    return P(id, label, "number", default, "%", lo, hi, help=help, **k)


def bar(id, label, default, lo=0.0, hi=5e7, help="", unit="bar", **k):
    return P(id, label, "pressure", default, unit, lo, hi, help=help, **k)


def temp(id, label, default, lo=150.0, hi=3500.0, help="", **k):
    return P(id, label, "temperature", default, "degC", lo, hi, help=help, **k)


def pick(id, label, default, choices, help="", **k):
    return P(id, label, "choice", default, choices=choices, help=help, **k)


def flag(id, label, default, help="", **k):
    return P(id, label, "switch", default, help=help, **k)


def table(id, label, columns, help="", **k):
    return P(id, label, "table", None, columns=columns, help=help, **k)


def q(id, label, dim, unit):
    return (id, label, dim, unit)


ADV = dict(advanced=True)
RUN = dict(group="Running")

NODE_SIGNALS = [q("pressure", "Pressure", "pressure", "bar"), q("temperature", "Temperature", "temperature", "degC"),
                q("density", "Density", "number", "kg/m³"), q("gas1", "Share of burned gas", "number", "%"), q("gas2", "Share of fuel vapour", "number", "%")]
FLOW_SIGNALS = [q("mass_flow", "Mass flow", "flow", "g/s"), q("pressure_ratio", "Pressure ratio", "number", "")]
SHAFT_SIGNALS = [q("speed", "Speed", "rpm", "rpm"), q("torque", "Torque", "torque", "Nm"), q("angle", "Angle", "angle", "deg")]

TYPES: dict[str, PartType] = {}


def part(id, title, category, summary, size, ports, params, **kw):
    TYPES[id] = PartType(id, title, category, summary, size, ports, params, symbol=kw.pop("symbol", id), **kw)


# --- the pipe is a connection, not a box ----------------------------------------------------------------
PIPE = PartType(
    "pipe", "Pipe", "pipes", "Drag from one port to another and a pipe appears between them. Its length and diameter decide when waves come "
    "back; the way it is drawn does not matter. A free end is open to the air.", (0, 0), [],
    [mm("length", "Length", 0.5, 1e-3, 500, "Along the centre line"), mm("diameter", "Diameter", 0.05, 1e-4, 10, "Inside, at the start"),
     mm("diameter_end", "Diameter at the end", None, 1e-4, 10, "Leave empty for a straight pipe; a different value makes a cone"),
     table("profile", "Shape along the pipe", [("x", "Position", "length", "mm"), ("d", "Diameter", "length", "mm")],
           "Any shape: megaphones, expansion chambers, bells. Overrides length and diameter"),
     deg("bends", "Bends in total", 0.0, 0, 3600, "Sum of all bends; adds flow losses"),
     pick("edges", "Edges where it opens", "rounded", [("sharp", "Sharp"), ("rounded", "Rounded"), ("bell", "Bellmouth")], "Where the pipe draws gas from a volume or the open air: a sharp edge costs half the dynamic pressure, a bellmouth next to nothing"),
     count("channels", "Parallel channels", 1, 1, 1e6, "Number of identical pipes side by side", **ADV),
     pick("wall", "Wall temperature", "auto", [("auto", "Finds its own"), ("ambient", "Same as the surroundings"), ("fixed", "Fixed value"), ("none", "No heat loss")],
          "Finds its own: heated by the gas, cooled by the air around it", group="Wall"),
     temp("wall_temperature", "Fixed wall temperature", 293.15, help="Used when the wall temperature is fixed", group="Wall"),
     mm("thickness", "Wall thickness", 1.5e-3, 1e-5, 0.1, "For the wall temperature and for sound that radiates through the wall", group="Wall"),
     pct("insulation", "Insulation", 0.0, 0, 1, "0: bare metal, 100 %: no heat reaches the surroundings", group="Wall", **ADV),
     P("roughness", "Roughness", "length", 1.5e-5, "um", 0, 1e-2, help="Drawn tube 2, cast port 50 to 250", group="Wall", **ADV),
     num("friction", "Friction factor", 1.0, 0, 100, "Multiplies wall friction", group="Wall", **ADV),
     num("acoustic_loss", "Acoustic wall loss factor", 1.0, 0, 100, "Multiplies the damping of sound at the wall", group="Wall", **ADV),
     num("heat", "Heat transfer factor", 1.0, 0, 100, group="Wall", **ADV),
     P("packing", "Absorbing material", "resistivity", 0.0, "Pa.s/m2", 0, 1e7, help="Flow resistance of wool filling the pipe", group="Wall", **ADV),
     pct("breakout", "Sound through the wall", 1.0, 0, 10, "Noise radiated by the pipe's own wall; 100 % is the estimate for steel, 0 switches it off", group="Wall", **ADV),
     table("start", "Gas at the start", [("x", "Position", "length", "mm"), ("p", "Pressure", "pressure", "bar"), ("T", "Temperature", "temperature", "degC")], "Pressure and temperature along the pipe when the simulation begins, for example for a shock tube. Empty: the surroundings", group="Start", **ADV),
     P("start_gas", "Which gas at the start", "text", None, help="Name of one of the gases of this model", group="Start", **ADV),
     mm("cell", "Cell size", None, 1e-5, 1, "Leave empty: chosen from the level of detail", group="Numerics", **ADV)],
    symbol="pipe", keywords="tube duct runner header primary collector cone megaphone bell hose",
    signals=NODE_SIGNALS + [q("velocity", "Velocity", "speed", "m/s"), q("mach", "Mach number", "number", ""), q("mass_flow", "Mass flow", "flow", "g/s"),
                            q("sound", "Sound pressure", "pressure", "Pa"), q("turbulence", "Turbulence (fluctuating speed)", "speed", "m/s")])

# --- engine --------------------------------------------------------------------------------------------------
CYCLES = [("four-stroke", "Four-stroke, 720°"), ("two-stroke", "Two-stroke, 360°"), ("six-stroke", "Six-stroke, 1080°")]
BURN = [
    pick("combustion", "Combustion", "flame", [("flame", "Spark ignition, turbulent flame"), ("wiebe", "Spark ignition, prescribed burn (Wiebe)"), ("diesel", "Compression ignition"),
                                                ("none", "None (pump, compressor, expander)")], "A flame needs a spark plug and fuel", group="Combustion"),
    deg("ca50", "Half burned at", 8.0, -30, 60, "Crank angle after top dead centre that automatic ignition aims for; about 8° is most efficient, later avoids knock", group="Combustion", live=True),
    pct("efficiency", "Combustion efficiency", 0.97, 0, 1, "Share of the fuel that burns", group="Combustion", **ADV),
    pct("variation", "Cycle-to-cycle variation", 0.03, 0, 0.5, "Real engines never burn two cycles alike", group="Combustion", **ADV),
    num("turbulence", "Turbulence factor", 1.0, 0.1, 5, "Multiplies the turbulence calculated from the inflow", group="Combustion", **ADV),
    pct("tumble", "Tumble", 0.35, 0, 1, "How well the ports make the charge roll. It keeps turbulence alive until ignition and speeds up the flame", group="Combustion"),
    deg("burn_delay", "Ignition delay", 12.0, 0, 90, "Prescribed burn only", group="Combustion", **ADV),
    deg("burn_duration", "Burn duration", 50.0, 5, 180, "Prescribed burn and diesel", group="Combustion", **ADV),
    num("burn_shape", "Shape exponent", 2.0, 0.2, 6, "Prescribed burn only", group="Combustion", **ADV)]
WARM = [
    pick("wall_model", "Wall temperatures", "auto", [("auto", "From the heat balance"), ("fixed", "Fixed values")], group="Heat"),
    temp("coolant", "Coolant temperature", 363.15, 230, 450, group="Heat"),
    temp("head_temperature", "Head and valves", 490.0, help="Start value, or the fixed value", group="Heat", **ADV), temp("piston_temperature", "Piston crown", 530.0, group="Heat", **ADV),
    temp("liner_temperature", "Liner", 420.0, group="Heat", **ADV), num("heat_factor", "Heat transfer factor", 1.0, 0, 10, "Multiplies Woschni's heat transfer", group="Heat", **ADV),
    pick("coating", "Coating", "none", [("none", "Plain metal"), ("ceramic", "Ceramic on piston and head")], "Ceramic lets the surface run hotter", group="Heat", **ADV)]
CYL_SIGNALS = NODE_SIGNALS + [q("volume", "Volume", "volume", "cm3"), q("burned", "Fuel burned", "number", "%"), q("turbulent_speed", "Turbulence in the cylinder", "speed", "m/s"),
                              q("knock", "Knock index", "number", ""), q("side_force", "Piston side force", "force", "N"), q("wall_heat", "Heat to the walls", "power", "kW")]
part("cylinder", "Cylinder", "engine", "Piston, rod and combustion chamber. Dock valves, a spark plug and an injector on its head and link it to a crankshaft. "
     "Leave the plug away and it only pumps.", (90, 150),
     [gas("head", (0, -60), (0, -1), "Head: valves, plug, injector, pipes", many=True, strip=(-40, -60, 40, -60)), shaft("crank", (0, 75), (0, 1), "Connecting rod"),
      gas("side", (45, -15), (1, 0), "Cylinder wall: ports that the piston uncovers", many=True, strip=(45, -45, 45, 15)),
      gas("side2", (-45, -15), (-1, 0), "Cylinder wall, other side", many=True, strip=(-45, -45, -45, 15)),
      gas("under", (45, 45), (1, 0), "Space under the piston: link a volume here (two-stroke crankcase). Its volume counts with the piston at the top")],
     [mm("bore", "Bore", 0.086, 5e-3, 1.5, "Cylinder diameter", group="Geometry"), mm("stroke", "Stroke", 0.086, 2e-3, 4, "Piston travel", group="Geometry"),
      mm("rod", "Rod length", None, 5e-3, 10, "Between the bearing centres; empty: 1.7 times the stroke", group="Geometry"),
      mm("pin_offset", "Pin offset", 0.0, -0.1, 0.1, group="Geometry", **ADV), num("compression_ratio", "Compression ratio", 10.5, 1.2, 40, "Largest to smallest volume", group="Geometry"),
      pick("cycle", "Working cycle", "four-stroke", CYCLES, "Decides how often it fires and what the valve angles refer to", group="Geometry"),
      deg("fires_at", "Fires at", 0.0, -720, 1080, "Crank angle of this cylinder's firing top dead centre. Even firing: 720° divided by the number of cylinders apart", group="Geometry")] + BURN + WARM +
     [P("blowby", "Leak past the rings", "area", 0.35e-6, "mm2", 0, 1e-3, help="Equivalent hole; 0.2 to 0.6 mm² is a healthy engine, 2 and more is worn", group="Losses"),
      P("crevice", "Crevice volume", "volume", None, "cc", 0, 1, help="Gap above the top ring; empty: 1 % of the clearance volume. Source of unburned fuel", group="Losses", **ADV),
      P("piston_mass", "Piston, pin and small end", "mass", None, "g", 0, 1000, help="Reciprocating mass for the shaking force and piston slap; empty: estimated from the bore", group="Losses", **ADV)],
     keywords="piston combustion chamber bore stroke", signals=CYL_SIGNALS)
part("opposed_cylinder", "Opposed-piston cylinder", "engine", "Two pistons in one bore, each on its own crank or on two pins of one. No head at all: gas enters and leaves through ports.", (90, 230),
     [gas("bore_side", (-45, 0), (-1, 0), "Middle of the bore: plug, injector, valves", many=True, strip=(-45, -85, -45, 85)), gas("bore_side2", (45, 0), (1, 0), "Middle of the bore, other side", many=True, strip=(45, -85, 45, 85)), shaft("crank_a", (0, 115), (0, 1), "Crank of the lower piston"),
      shaft("crank_b", (0, -115), (0, -1), "Crank of the upper piston")],
     [mm("bore", "Bore", 0.08, 5e-3, 1.5, group="Geometry"), mm("stroke", "Stroke, lower piston", 0.08, 2e-3, 4, group="Geometry"), mm("stroke_b", "Stroke, upper piston", 0.08, 2e-3, 4, group="Geometry"),
      mm("rod", "Rod length", None, 5e-3, 10, group="Geometry"), num("compression_ratio", "Compression ratio", 15.0, 1.2, 40, group="Geometry"),
      pick("cycle", "Working cycle", "two-stroke", CYCLES, group="Geometry"), deg("fires_at", "Fires at", 0.0, -720, 1080, group="Geometry"),
      deg("lead", "Exhaust piston leads by", 8.0, -60, 60, "The upper piston runs ahead by this angle and opens the exhaust first", group="Geometry")] + BURN + WARM +
     [P("blowby", "Leak past the rings", "area", 0.5e-6, "mm2", 0, 1e-3, group="Losses")], keywords="opposed piston uniflow", signals=CYL_SIGNALS)
part("rotor", "Wankel rotor", "engine", "One rotor in its housing: three chambers that each run a full cycle in three turns of the shaft. Several rotors on one shaft make a 13B or an R26B.", (120, 110),
     [gas("intake", (-60, 20), (-1, 0), "Intake port"), gas("exhaust", (60, 20), (1, 0), "Exhaust port"), shaft("shaft", (0, 55), (0, 1), "Eccentric shaft"),
      Port("wall", "mount", (0, -55), (0, -1), "Spark plugs, injector", many=True, strip=(-40, -50, 40, -50))],
     [mm("eccentricity", "Eccentricity", 0.015, 1e-3, 0.2, group="Geometry"), mm("radius", "Rotor radius", 0.105, 1e-2, 1, "Centre to corner", group="Geometry"), mm("width", "Rotor width", 0.080, 5e-3, 1, group="Geometry"),
      num("compression_ratio", "Compression ratio", 9.7, 2, 30, group="Geometry"), deg("fires_at", "Fires at", 0.0, -1080, 1080, "Shaft angle at which its first chamber fires", group="Geometry"),
      pick("intake_type", "Intake port", "side", [("side", "Side port (street)"), ("peripheral", "Peripheral port (racing)")], "Decides the opening angles below, if they are left empty", group="Ports"),
      deg("intake_opens", "Intake opens before TDC", None, -90, 180, "Empty: 32 for a side port, 80 for a peripheral port", group="Ports"), deg("intake_closes", "Intake closes after BDC", None, -90, 180, "Empty: 50 for a side port, 60 for a peripheral port", group="Ports"),
      P("intake_area", "Intake port area", "area", 11e-4, "cm2", 1e-6, 0.1, group="Ports"), num("intake_cd", "Intake flow coefficient", 0.72, 0.1, 1.2, group="Ports", **ADV), deg("intake_ramp", "Opening ramp", 70.0, 5, 200, group="Ports", **ADV),
      deg("exhaust_opens", "Exhaust opens before BDC", 75.0, -90, 180, group="Ports"), deg("exhaust_closes", "Exhaust closes after TDC", 48.0, -90, 180, group="Ports"),
      P("exhaust_area", "Exhaust port area", "area", 9e-4, "cm2", 1e-6, 0.1, group="Ports"), num("exhaust_cd", "Exhaust flow coefficient", 0.70, 0.1, 1.2, group="Ports", **ADV), deg("exhaust_ramp", "Exhaust ramp", 45.0, 5, 200, group="Ports", **ADV),
      P("seal_leak", "Apex seal leak", "area", 0.4e-6, "mm2", 0, 1e-3, help="Per seal; leaks into the neighbouring chamber", group="Losses"),
      deg("ca50", "Half burned at", 10.0, -30, 90, group="Combustion", live=True), deg("burn_delay", "Ignition delay", 10.0, 0, 90, group="Combustion", **ADV), deg("burn_duration", "Burn duration", 80.0, 10, 200, group="Combustion", **ADV),
      pct("efficiency", "Combustion efficiency", 0.95, 0, 1, group="Combustion", **ADV), pct("variation", "Cycle-to-cycle variation", 0.03, 0, 0.5, group="Combustion", **ADV)] + WARM,
     keywords="wankel rotary 13b epitrochoid", signals=CYL_SIGNALS)
part("crankshaft", "Crankshaft", "engine", "Turns the push of the pistons into rotation. Link cylinders to it; connect a dynamometer, a gearbox or a blower to its free end.", (120, 50),
     [shaft("pins", (0, -25), (0, -1), "Crank pins", many=True, strip=(-50, -25, 50, -25)), shaft("out", (60, 0), (1, 0), "Flywheel end", many=True), shaft("front", (-60, 0), (-1, 0), "Front end: belts, blower", many=True)],
     [P("inertia", "Moment of inertia", "inertia", None, "kgm2", 1e-7, 1e5, help="Crank, flywheel and what turns with them; empty: estimated from the displacement", group="Main"),
      P("redline", "Red line", "rpm", 7000.0, "rpm", 100, 40000, help="The limiter cuts in 3 % above", group="Main", live=True), P("idle", "Idle speed", "rpm", 900.0, "rpm", 50, 10000, group="Main", live=True),
      flag("starter", "Starter motor", True, "Turns the engine over when it stands still", group="Main"),
      bar("friction_constant", "Friction, constant part", None, 0, 1e6, "Friction mean pressure after Chen and Flynn; empty: typical for the engine type", group="Friction", **ADV),
      num("friction_pressure", "Friction per peak pressure", None, 0, 0.1, group="Friction", **ADV), num("friction_speed", "Friction per piston speed", None, 0, 1e5, "Pa per m/s", group="Friction", **ADV),
      num("friction_speed2", "Friction per speed squared", None, 0, 1e4, "Pa per (m/s)²", group="Friction", **ADV), P("accessories", "Accessories", "power", 0.0, "kW", 0, 1e6, help="Alternator, pumps and so on, at 6000 rpm; grows with speed", group="Friction", **ADV)],
     keywords="crank flywheel eccentric shaft", signals=SHAFT_SIGNALS + [q("power", "Power", "power", "kW")])
part("camshaft", "Camshaft with phaser", "engine", "Shifts the timing of all valves linked to it while the engine runs, and can switch them to a second, taller cam.", (110, 40),
     [Port("valves", "signal", (0, 20), (0, 1), "To the valves", many=True, strip=(-45, 20, 45, 20), io="out"), sig_in("shift", (-55, 0), (-1, 0), "Angle command"), sig_in("switch", (55, 0), (1, 0), "Tall cam on/off")],
     [deg("shift", "Shift", 0.0, -60, 60, "Positive is later (retarded), in crank degrees", live=True, **RUN), num("lift_scale", "Lift factor of the second cam", 1.25, 0.1, 3), deg("extra_duration", "Extra duration of the second cam", 20.0, -100, 200),
      flag("tall", "Second cam engaged", False, live=True, **RUN), P("response", "Response time", "time", 0.15, "ms", 0, 10, help="How long the phaser needs", **ADV)],
     keywords="vvt vtec vanos cam phaser variable timing lift")
part("spark_plug", "Spark plug", "engine", "Lights the mixture. Dock it on a cylinder head. Two plugs burn faster than one.", (20, 40), [Port("tip", "mount", (0, 20), (0, 1), "Tip")],
     [pick("timing", "Timing", "auto", [("auto", "Finds the best timing"), ("fixed", "Fixed angle"), ("ecu", "From the engine control unit")]), deg("advance", "Fixed advance", 25.0, -40, 70, "Before top dead centre", live=True, **RUN),
      pct("position", "Distance from the centre", 0.1, 0, 1, "0: in the middle, 100 %: at the cylinder wall, where the flame has twice as far to go")], keywords="ignition coil")
part("injector", "Fuel injector", "engine", "Meters fuel to the air that passes. Dock it on a cylinder (direct injection), on a pipe (port injection) or on a volume.", (20, 44), [Port("tip", "mount", (0, 22), (0, 1), "Nozzle"), sig_in("rich", (0, -22), (0, -1), "Mixture command")],
     [num("lambda", "Air/fuel ratio (lambda)", 0.9, 0.3, 10, "1 = exactly enough air, below 1 is rich. Diesel: smallest allowed value", live=True, **RUN), deg("start", "Start of injection", None, -360, 720, "Direct injection: crank angle after firing TDC (420 = early in the intake stroke); diesel: before TDC"),
      deg("duration", "Injection lasts", 40.0, 1, 200, **ADV), pct("wall_film", "Fuel that wets the wall", 0.3, 0, 1, "Port injection: this share first forms a film and evaporates later. Matters when the throttle moves", **ADV),
      P("film_time", "Film evaporation time", "time", 0.25, "ms", 0, 20, help="For a warm engine; ten times longer when cold", **ADV), pct("pilot", "Pilot share", 0.0, 0, 0.6, "Diesel: small early injection that softens the knock", **ADV), deg("pilot_lead", "Pilot lead", 12.0, 0, 60, **ADV)],
     keywords="fuel petrol diesel port direct injection carburettor")
part("carburettor", "Carburettor", "engine", "Throttle and fuel in one: the air sucks its fuel through a venturi, so the mixture drifts with air flow.", (60, 60), [gas("in", (-30, 0), (-1, 0), "Air"), gas("out", (30, 0), (1, 0), "Mixture"), sig_in("position", (0, -30), (0, -1), "Throttle command")],
     [mm("diameter", "Bore", 0.038, 1e-3, 0.3), mm("venturi", "Venturi", 0.032, 1e-3, 0.3), num("lambda", "Lambda at full flow", 0.88, 0.4, 2, live=True, **RUN), pct("richening", "Richer at small flow", 0.05, -0.5, 0.5, **ADV), pct("idle_opening", "Idle opening", 0.003, 0, 0.2, **ADV)], keywords="carb slide venturi",
     signals=FLOW_SIGNALS)
part("ecu", "Engine control unit", "engine", "Ignition, mixture, boost, idle, limiter and knock control for the whole engine, with maps you can edit. Without one the engine runs on simple automatic settings.", (110, 70),
     [sig_out("boost", (55, -20), (1, 0), "Wastegate duty"), sig_out("cam", (55, 0), (1, 0), "Cam shift"), sig_out("flap", (55, 20), (1, 0), "Exhaust flap"), sig_in("pedal", (-55, 0), (-1, 0), "Pedal")],
     [table("ignition_map", "Ignition map", [("rpm", "Speed", "rpm", "rpm"), ("load", "Load", "number", "%"), ("value", "Advance", "angle", "deg")], "Rows of speed, load and advance; empty: automatic", group="Maps"),
      table("lambda_map", "Mixture map", [("rpm", "Speed", "rpm", "rpm"), ("load", "Load", "number", "%"), ("value", "Lambda", "number", "")], group="Maps"),
      table("boost_map", "Boost target", [("rpm", "Speed", "rpm", "rpm"), ("load", "Load", "number", "%"), ("value", "Boost", "pressure", "bar")], group="Maps"),
      table("cam_map", "Cam shift map", [("rpm", "Speed", "rpm", "rpm"), ("load", "Load", "number", "%"), ("value", "Shift", "angle", "deg")], group="Maps"),
      flag("knock_control", "Knock control", True, "Retards ignition when the engine knocks", group="Functions"), deg("knock_step", "Retard per knock", 2.0, 0, 20, group="Functions", **ADV),
      P("limiter", "Rev limiter", "rpm", None, "rpm", 100, 40000, help="Empty: 3 % above the red line", group="Functions", live=True), pick("limiter_type", "Limiter", "spark", [("spark", "Cuts ignition (bangs)"), ("fuel", "Cuts fuel (soft)")], group="Functions"),
      P("launch", "Launch control", "rpm", 0.0, "rpm", 0, 40000, help="Second, lower limiter while the clutch is open; 0 switches it off", group="Functions", live=True), flag("overrun_cut", "Fuel cut on overrun", True, group="Functions"), pct("overrun_fuel", "Overrun crackle", 0.0, 0, 1, "Keeps some fuel and late ignition on overrun: pops and bangs", group="Functions", live=True),
      flag("anti_lag", "Anti-lag", False, "Late ignition and extra air keep the turbine spinning off throttle", group="Functions", live=True),
      num("boost_p", "Boost control, P", 1.5, 0, 100, group="Functions", **ADV), num("boost_i", "Boost control, I", 3.0, 0, 100, group="Functions", **ADV)], keywords="ecu engine management map tuning")

# --- valves and ports ----------------------------------------------------------------------------------------------
part("valve", "Poppet valve", "valves", "The valve of nearly every four-stroke. Dock its seat on a cylinder (or on any volume) and a pipe on its port. Its spring can lose control: it floats at high speed.", (40, 50),
     [gas("seat", (0, 22), (0, 1), "Seat: cylinder side"), gas("port", (-20, -8), (-1, 0), "Port: pipe side"), Port("cam", "signal", (0, -25), (0, -1), "Camshaft", io="in")],
     [pick("role", "Used as", "intake", [("intake", "Intake valve"), ("exhaust", "Exhaust valve"), ("free", "Anything else")], "Decides how opening and closing angles are read"),
      count("count", "Number of valves", 2, 1, 8, "Identical valves side by side"), mm("diameter", "Head diameter", 0.033, 1e-3, 0.5, "Inner seat diameter"), mm("lift", "Maximum lift", 0.0095, 1e-4, 0.1),
      deg("opens", "Opens", 12.0, -1080, 1080, "Intake: before top dead centre. Exhaust: before bottom dead centre. Anything else: after firing top dead centre", group="Timing"),
      deg("closes", "Closes", 50.0, -1080, 1080, "Intake: after bottom dead centre. Exhaust: after top dead centre. Anything else: after firing top dead centre", group="Timing"),
      num("profile", "Cam shape", 1.6, 0.6, 4, "1 is a plump sine, 2 a gentle one", group="Timing", **ADV), table("lift_curve", "Measured lift curve", [("angle", "Crank angle", "angle", "deg"), ("lift", "Lift", "length", "mm")], "Replaces angles and shape. Angles after firing top dead centre", group="Timing"),
      deg("shift", "Shift", 0.0, -90, 90, "Moves the whole curve; positive is later", live=True, group="Timing"),
      pick("drive", "Opened by", "cam", [("cam", "Cam and spring"), ("electric", "Electric or hydraulic actuator (no spring)")], group="Valve train"),
      flag("dynamics", "Spring dynamics", True, "Calculates bounce and float instead of following the cam exactly", group="Valve train"), P("mass", "Moving mass per valve", "mass", None, "g", 1e-4, 10, help="Valve, retainer, a third of the spring, follower; empty: estimated from the size", group="Valve train", **ADV),
      P("spring_seat", "Spring force, closed", "force", None, "N", 0, 1e5, help="Empty: enough for 10 % above the red line", group="Valve train"), P("spring_rate", "Spring rate", "stiffness", None, "N/mm", 0, 1e8, help="Empty: chosen with the seat force", group="Valve train"),
      mm("lash", "Clearance", 0.0, 0, 0.005, "Gap in the valve train; 0 for hydraulic followers. It ticks", group="Valve train"), P("stiffness", "Valve train stiffness", "stiffness", 2.5e7, "N/mm", 1e4, 1e10, help="Bucket 25 to 40 kN/mm, pushrod 5 to 10 kN/mm", group="Valve train", **ADV),
      num("cd", "Flow coefficient", None, 0.05, 1.2, "On the curtain area at small lift; empty: typical curve over lift", group="Flow"),
      table("flow_curve", "Flow bench data", [("lift", "Lift", "length", "mm"), ("cd", "Flow coefficient", "number", "")], "Flow coefficient on the curtain area (pi x diameter x lift) per lift", group="Flow"),
      mm("port_length", "Length of the port in the head", 0.07, 0, 1, "The channel between valve and flange, cooled by the head; 0: none", group="Port in the head"),
      mm("port_diameter", "Port diameter", None, 1e-3, 0.5, "Empty: matches the valves", group="Port in the head"),
      temp("port_wall", "Port wall temperature", None, help="Empty: 480 K for exhaust, 363 K for intake", group="Port in the head", **ADV),
      table("flow_cfm", "Flow bench data in cfm", [("lift", "Lift", "length", "mm"), ("cfm", "Flow at 28 inH2O", "number", "cfm")], "For all valves of this part together", group="Flow")],
     keywords="intake exhaust valve cam lift spring float", signals=[q("lift", "Lift", "length", "mm"), q("mass_flow", "Mass flow", "flow", "g/s"), q("seating", "Seating speed", "speed", "m/s"), q("area", "Open area", "area", "mm2")])
part("piston_port", "Port in the cylinder wall", "valves", "A window that the piston uncovers: exhaust, transfer and intake ports of two-strokes, or the ports of an opposed-piston engine.", (40, 44),
     [gas("cylinder", (20, 0), (1, 0), "Cylinder side"), gas("port", (-20, 0), (-1, 0), "Pipe side")],
     [pick("role", "Used as", "exhaust", [("exhaust", "Exhaust port"), ("transfer", "Transfer port (fresh charge)"), ("free", "Anything else")], "Exhaust ports lose burned gas first"), deg("opens", "Opens after top dead centre", 86.0, 0, 180), mm("width", "Total width", 0.045, 1e-3, 2, "Sum of all windows, along the bore"),
      num("cd", "Flow coefficient", 0.75, 0.05, 1.2, **ADV), pick("piston", "Uncovered by", "a", [("a", "The piston (lower one)"), ("b", "The upper piston")], "Opposed pistons: which one", **ADV), pct("scavenging", "Displacement scavenging", 0.55, 0, 1, "Exhaust port: 0 fresh and burned gas mix at once, 100 % the fresh gas pushes the burned gas out", group="Scavenging"),
      num("power_valve", "Power valve", 1.0, 0, 1, "1: port at full height, 0: lowered by the height below", live=True, group="Power valve"), mm("valve_drop", "Power valve lowers the port by", 0.0, 0, 0.1, group="Power valve")], keywords="two-stroke transfer exhaust port window sleeve", signals=[q("area", "Open area", "area", "mm2"), q("mass_flow", "Mass flow", "flow", "g/s")])
part("rotary_valve", "Rotary or disc valve", "valves", "Opens and closes at any crank angle, not tied to the piston: disc inlets of racing two-strokes, rotary valves, sleeve valves.", (50, 50), [gas("in", (-25, 0), (-1, 0), "Side 1"), gas("out", (25, 0), (1, 0), "Side 2"), shaft("shaft", (0, 25), (0, 1), "Drive")],
     [deg("opens", "Opens", 220.0, -1080, 1080, "Angle of the driving shaft"), deg("closes", "Closes", 435.0, -1080, 1080), P("area", "Port area", "area", 9e-4, "cm2", 1e-7, 0.1), num("cd", "Flow coefficient", 0.8, 0.1, 1.2, **ADV), deg("ramp", "Ramp", 30.0, 1, 180, "Angle to open fully", **ADV), pick("ratio", "Turns with", "1", [("1", "The shaft"), ("0.5", "Half the shaft speed"), ("0.25", "A quarter of the shaft speed")])],
     keywords="disc valve sleeve valve", signals=[q("area", "Open area", "area", "mm2"), q("mass_flow", "Mass flow", "flow", "g/s")])
part("reed_valve", "Reed valve", "valves", "Springy flaps that let gas pass one way: two-stroke intakes, secondary air, pulse jets, compressors.", (50, 44), [gas("in", (-25, 0), (-1, 0), "In"), gas("out", (25, 0), (1, 0), "Out")],
     [P("area", "Largest open area", "area", 10e-4, "cm2", 1e-7, 0.5), mm("lift", "Largest lift", 0.009, 1e-5, 0.1), P("frequency", "Natural frequency of the reeds", "frequency", 330.0, "Hz", 1, 1e4), bar("full_open_pressure", "Fully open at", 7000.0, 1, 1e7, unit="kPa"), num("damping", "Damping", 0.12, 0.001, 2, **ADV)], keywords="reed check one-way petal", signals=[q("lift", "Lift", "length", "mm"), q("mass_flow", "Mass flow", "flow", "g/s")])
part("throttle", "Throttle", "valves", "Controls how much air gets in. Follows the pedal unless you connect a signal.", (50, 50), [gas("in", (-25, 0), (-1, 0), "In"), gas("out", (25, 0), (1, 0), "Out"), sig_in("position", (0, -25), (0, -1), "Position command")],
     [mm("diameter", "Bore", 0.06, 1e-3, 1), pick("kind", "Kind", "butterfly", [("butterfly", "Butterfly"), ("slide", "Slide or barrel (nothing in the way)")]), pct("idle_opening", "Leak when closed", 0.0015, 0, 0.5, **ADV), num("cd", "Flow coefficient", 0.88, 0.1, 1.2, **ADV)], keywords="butterfly slide itb", signals=FLOW_SIGNALS)
part("flap", "Flap or on-off valve", "valves", "A valve you or a signal can move while everything runs: exhaust flaps, EGR valves, switchable intake runners, taps.", (50, 50), [gas("in", (-25, 0), (-1, 0), "In"), gas("out", (25, 0), (1, 0), "Out"), sig_in("position", (0, -25), (0, -1), "Position command")],
     [mm("diameter", "Bore", 0.05, 1e-3, 1), pct("open", "Open", 1.0, 0, 1, live=True, **RUN), P("response", "Response time", "time", 0.05, "ms", 0, 10, **ADV), num("cd", "Flow coefficient", 0.85, 0.1, 1.2, **ADV), pct("leak", "Leak when closed", 0.0, 0, 0.5, **ADV)], keywords="egr valve exhaust flap active tap", signals=FLOW_SIGNALS)
part("relief_valve", "Wastegate or blow-off valve", "valves", "Opens by itself when a pressure gets high enough: wastegates, blow-off valves, pop-off valves, check valves.", (50, 54), [gas("in", (-25, 0), (-1, 0), "In"), gas("out", (25, 0), (1, 0), "Out"), Port("sense", "mount", (0, -27), (0, -1), "Control pressure"), sig_in("duty", (15, -27), (0, -1), "Boost control")],
     [mm("diameter", "Bore", 0.026, 1e-3, 0.5), pick("watches", "Watches", "sense", [("sense", "The control pressure line (against ambient)"), ("inlet", "Its own inlet (against ambient)"), ("drop", "Inlet against outlet (check valve)"), ("vacuum", "Vacuum in the control line (blow-off valve)")]), bar("opens_at", "Starts to open at", 0.7e5, 0, 1e8, live=True, **RUN), bar("full_at", "Fully open", 1.0e5, 0, 1e8, live=True, **RUN),
      P("response", "Response time", "time", 0.02, "ms", 0, 10, **ADV), num("cd", "Flow coefficient", 0.8, 0.1, 1.2, **ADV)], keywords="wastegate blow-off bov dump pop-off check safety", signals=[q("lift", "Opening", "number", "%"), q("mass_flow", "Mass flow", "flow", "g/s")])

# --- pipes and volumes ----------------------------------------------------------------------------------------------------
part("junction", "Junction", "pipes", "Pipes meet here. Streams that arrive at a shallow angle help each other along; the angles are taken from the drawing.", (24, 24), [gas("port", (0, 0), (0, 0), "Any number of pipes", many=True)],
     [pick("angles", "Angles", "drawn", [("drawn", "As drawn"), ("none", "Ignore (plain T)")]), P("volume", "Volume", "volume", 0.0, "cc", 0, 1, help="0: just the meeting point", **ADV)], keywords="tee y branch merge split", signals=NODE_SIGNALS)
part("collector", "Collector", "pipes", "Merges several pipes into one at a small angle, as in a tuned header.", (50, 80), [gas("in", (-25, 0), (-1, 0), "Primaries", many=True, strip=(-25, -34, -25, 34)), gas("out", (25, 0), (1, 0), "Outlet")],
     [deg("merge_angle", "Merge angle", 15.0, 0, 90, "Half the cone the primaries come from"), P("volume", "Volume", "volume", 0.0, "cc", 0, 1, **ADV)], keywords="header 4-1 merge", signals=NODE_SIGNALS)
part("x_pipe", "X-pipe", "pipes", "Two pipes touch and part again: the banks of a V engine even out each other's pulses.", (70, 80), [gas("in1", (-35, -25), (-1, 0)), gas("in2", (-35, 25), (-1, 0)), gas("out1", (35, -25), (1, 0)), gas("out2", (35, 25), (1, 0))],
     [mm("diameter", "Diameter", 0.063, 1e-3, 1), mm("length", "Length of each leg", 0.12, 1e-3, 5), deg("angle", "Crossing angle", 30.0, 0, 180)], keywords="crossover", signals=NODE_SIGNALS)
part("volume", "Volume", "pipes", "A box that stores gas: plenum, airbox, tank, crankcase, bottle, room.", (100, 80), [gas("port", (0, 0), (0, 0), "Anywhere on its edge", many=True, strip="edge")],
     [P("volume", "Volume", "volume", 2.5e-3, "L", 1e-9, 1e4), temp("wall_temperature", "Wall temperature", None, help="Empty: ambient"), P("cooling", "Heat exchange", "conductance", 2.0, "W/K", 0, 1e6, help="Heat flow per degree between gas and wall", **ADV), bar("pressure", "Pressure at the start", None, 1, 1e9, "Empty: ambient", group="Start", **ADV), temp("temperature", "Temperature at the start", None, group="Start", **ADV),
      P("gas", "Gas at the start", "text", None, help="Name of one of the gases of this model", group="Start", **ADV)], resizable=True, keywords="plenum airbox tank crankcase box room chamber", signals=NODE_SIGNALS)
part("orifice", "Restrictor", "pipes", "A plate with a hole. Racing series use one to limit power; it chokes.", (40, 44), [gas("in", (-20, 0), (-1, 0), "In"), gas("out", (20, 0), (1, 0), "Out")], [mm("diameter", "Hole diameter", 0.034, 1e-4, 1), num("cd", "Flow coefficient", 0.95, 0.1, 1.2, "0.6 for a sharp plate, 0.95 or more for a nozzle")], keywords="nozzle hole plate restrictor leak", signals=FLOW_SIGNALS)
part("cap", "End cap", "pipes", "Closes a pipe or a port with a rigid wall.", (24, 30), [gas("port", (-12, 0), (-1, 0), "")], [], keywords="plug closed wall end")

# --- exhaust -------------------------------------------------------------------------------------------------------------------
THROUGH = lambda w: [gas("in", (-w, 0), (-1, 0), "In"), gas("out", (w, 0), (1, 0), "Out")]  # noqa: E731
part("catalyst", "Catalytic converter", "exhaust", "Thousands of narrow channels. Cleans the gas, costs some pressure and swallows treble.", (100, 60), THROUGH(50),
     [mm("length", "Brick length", 0.10, 5e-3, 2), mm("diameter", "Brick diameter", 0.105, 5e-3, 2), num("cpsi", "Cells per square inch", 400.0, 10, 2000), mm("wall", "Cell wall", 1.1e-4, 1e-6, 1e-2, **ADV), mm("cone", "Cone length", 0.06, 1e-3, 1), flag("active", "Burns off leftovers", True, "Oxidises unburned fuel and CO when hot")], keywords="cat converter honeycomb", signals=NODE_SIGNALS)
part("filter_dpf", "Particulate filter", "exhaust", "A catalyst whose channels are plugged at alternate ends, so the gas must pass through porous walls.", (100, 60), THROUGH(50),
     [mm("length", "Length", 0.15, 5e-3, 2), mm("diameter", "Diameter", 0.143, 5e-3, 2), num("cpsi", "Cells per square inch", 200.0, 10, 1000), bar("drop", "Pressure loss at 300 kg/h, 600 °C", 6000.0, 0, 1e6, "Clean 3 to 6 kPa, loaded 15 kPa and more", unit="kPa"), mm("cone", "Cone length", 0.06, 1e-3, 1)], keywords="dpf gpf soot", signals=NODE_SIGNALS)
part("absorber", "Absorption muffler", "exhaust", "A perforated pipe straight through a shell packed with wool. Little back pressure, quietens the treble.", (160, 60), THROUGH(80),
     [mm("length", "Length", 0.45, 1e-2, 5), mm("shell", "Shell diameter", 0.15, 1e-2, 2), mm("core", "Core diameter", 0.057, 5e-3, 1), pct("porosity", "Open area of the core", 0.30, 0.01, 0.8), mm("hole", "Hole diameter", 3.5e-3, 1e-4, 0.05), P("packing", "Packing", "resistivity", 9000.0, "Pa.s/m2", 0, 1e7, help="Flow resistance: glass wool 5000 to 20000, empty shell 0"), mm("thickness", "Shell thickness", 1.2e-3, 1e-4, 0.02, **ADV)], keywords="muffler silencer glasspack straight through", signals=NODE_SIGNALS)
part("chamber_muffler", "Chamber muffler", "exhaust", "One or more expansion chambers in a row. Reflects sound back; tubes that reach inside add quarter-wave traps.", (160, 80), THROUGH(80),
     [mm("length", "Length", 0.40, 1e-2, 5), mm("shell", "Shell diameter", 0.18, 1e-2, 2), count("chambers", "Chambers", 1, 1, 8), mm("tube", "Tubes between chambers", None, 5e-3, 1, "Diameter; empty: same as the pipe"), mm("tube_length", "Length of those tubes", 0.05, 1e-3, 2), mm("extend_in", "Inlet tube reaches in", 0.0, 0, 3), mm("extend_out", "Outlet tube reaches in", 0.0, 0, 3), mm("thickness", "Shell thickness", 1.2e-3, 1e-4, 0.02, **ADV)], keywords="muffler silencer expansion chamber reactive", signals=NODE_SIGNALS)
part("box_muffler", "Muffler in three dimensions", "exhaust", "A chamber resolved in 3D, so sound may also travel across it. Place inlets, outlets and baffles where they really are; right up to the frequencies where plane-wave mufflers go wrong.", (170, 110),
     [gas("in", (-85, -20), (-1, 0), "Inlet 1"), gas("in2", (-85, 25), (-1, 0), "Inlet 2"), gas("out", (85, 20), (1, 0), "Outlet 1"), gas("out2", (85, -25), (1, 0), "Outlet 2")],
     [pick("shape", "Cross-section", "round", [("round", "Round"), ("oval", "Oval"), ("box", "Rectangular")]), mm("length", "Length", 0.40, 2e-2, 5), mm("width", "Width", 0.20, 1e-2, 3), mm("height", "Height", 0.20, 1e-2, 3, "Oval and rectangular"),
      mm("in_y", "Inlet 1, sideways", 0.0, -1.5, 1.5, "From the centre", group="Where the pipes end"), mm("in_z", "Inlet 1, up", 0.05, -1.5, 1.5, group="Where the pipes end"), mm("in_depth", "Inlet 1 reaches in", 0.0, 0, 5, group="Where the pipes end"),
      mm("out_y", "Outlet 1, sideways", 0.0, -1.5, 1.5, group="Where the pipes end"), mm("out_z", "Outlet 1, up", -0.05, -1.5, 1.5, group="Where the pipes end"), mm("out_depth", "Outlet 1 reaches in", 0.0, 0, 5, group="Where the pipes end"),
      mm("in2_y", "Inlet 2, sideways", 0.0, -1.5, 1.5, group="Where the pipes end", **ADV), mm("in2_z", "Inlet 2, up", -0.05, -1.5, 1.5, group="Where the pipes end", **ADV), mm("out2_y", "Outlet 2, sideways", 0.0, -1.5, 1.5, group="Where the pipes end", **ADV), mm("out2_z", "Outlet 2, up", 0.05, -1.5, 1.5, group="Where the pipes end", **ADV),
      count("baffles", "Baffle plates", 0, 0, 6, "Evenly spaced walls", group="Inside"), pct("baffle_open", "Open area of the baffles", 0.15, 0, 1, "Holes or tubes, on alternating sides", group="Inside"), P("packing", "Packing", "resistivity", 0.0, "Pa.s/m2", 0, 1e6, help="Wool filling the whole box", group="Inside"),
      mm("cell", "Cell size", None, 5e-3, 0.2, "Smaller cells: higher frequencies, more computing. Empty: chosen from the level of detail", group="Numerics", **ADV), mm("thickness", "Shell thickness", 1.2e-3, 1e-4, 0.02, **ADV)], keywords="muffler silencer 3d offset cross mode baffle", signals=NODE_SIGNALS)
part("resonator", "Helmholtz resonator", "exhaust", "A bottle on the side of the pipe that cancels one frequency.", (80, 90), [gas("in", (-40, 35), (-1, 0), "In"), gas("out", (40, 35), (1, 0), "Out")], [P("volume", "Volume", "volume", 1.5e-3, "L", 1e-7, 10), mm("neck_diameter", "Neck diameter", 0.035, 1e-3, 0.5), mm("neck_length", "Neck length", 0.05, 1e-4, 1)], keywords="helmholtz bottle drone", signals=NODE_SIGNALS)
part("quarter_wave", "Quarter-wave tube", "exhaust", "A dead-end branch that cancels the note whose quarter wavelength fits into it.", (90, 70), [gas("in", (-45, 25), (-1, 0), "In"), gas("out", (45, 25), (1, 0), "Out")], [mm("length", "Length", 0.5, 1e-3, 10), mm("diameter", "Diameter", 0.05, 1e-3, 1)], keywords="branch drone j-pipe", signals=NODE_SIGNALS)

# --- boost and cooling ------------------------------------------------------------------------------------------------------------
part("compressor", "Compressor wheel", "boost", "The cold side of a turbocharger, or a centrifugal supercharger when a crankshaft drives it. Surges when it delivers more pressure than flow.", (80, 80), [gas("in", (-40, 0), (-1, 0), "Air in"), gas("out", (0, -40), (0, -1), "Compressed air out"), shaft("shaft", (40, 0), (1, 0), "Shaft")],
     [mm("wheel", "Wheel outer diameter", 0.060, 5e-3, 2, "Exducer"), mm("inducer", "Inlet diameter", 0.0435, 3e-3, 2, "Inducer"), pct("efficiency", "Best efficiency", 0.76, 0.2, 0.9), deg("backsweep", "Blade backsweep", 35.0, 0, 60, **ADV), count("blades", "Full blades", 6, 2, 30, "Sets the pitch of its whine", **ADV), P("inertia", "Moment of inertia", "inertia", None, "kgm2", 1e-9, 10, help="Empty: estimated from the wheel size", **ADV),
      table("map", "Measured map", [("speed", "Corrected speed", "rpm", "rpm"), ("flow", "Corrected flow", "flow", "kg/s"), ("ratio", "Pressure ratio", "number", ""), ("eff", "Efficiency", "number", "%")], "Replaces the calculated map. Any number of points per speed line", group="Map"), num("whine", "Whine", 1.0, 0, 20, "Loudness of the wheel's own tone, 45 dB at 1 m and full speed for 1. No published levels exist: a guess, tune it by ear", group="Sound", **ADV)], keywords="turbo turbocharger centrifugal supercharger", signals=SHAFT_SIGNALS + FLOW_SIGNALS + [q("efficiency", "Efficiency", "number", "%"), q("surge", "Distance to surge", "number", "%")])
part("turbine", "Turbine wheel", "boost", "The hot side of a turbocharger: takes energy from the exhaust and drives whatever sits on its shaft.", (80, 80), [gas("in", (0, -40), (0, -1), "Exhaust in"), gas("out", (40, 0), (1, 0), "Exhaust out"), shaft("shaft", (-40, 0), (-1, 0), "Shaft"), sig_in("vanes", (0, 40), (0, 1), "Vane position")],
     [mm("wheel", "Wheel diameter", 0.054, 5e-3, 2, "Inducer"), P("throat", "Flow area of the housing", "area", 5.0e-4, "cm2", 1e-6, 1, help="Smaller: earlier boost, more back pressure (small A/R)"), pct("efficiency", "Best efficiency", 0.70, 0.2, 0.9), flag("variable", "Variable vanes", False, "The vane signal scales the flow area between 30 and 100 %"), pct("vane_open", "Vanes open", 1.0, 0, 1, live=True, **RUN),
      count("blades", "Blades", 11, 3, 40, **ADV), P("inertia", "Moment of inertia", "inertia", None, "kgm2", 1e-9, 10, **ADV), table("map", "Measured map", [("ratio", "Pressure ratio", "number", ""), ("flow", "Corrected flow", "flow", "kg/s"), ("eff", "Efficiency", "number", "%")], "Flow and efficiency over the pressure ratio", group="Map")], keywords="turbo turbocharger vgt vnt hot side", signals=SHAFT_SIGNALS + FLOW_SIGNALS + [q("efficiency", "Efficiency", "number", "%")])
part("blower", "Roots or screw blower", "boost", "A supercharger that moves a fixed volume per turn. Boost from idle, whine included.", (90, 70), [gas("in", (0, -35), (0, -1), "Air in"), gas("out", (0, 35), (0, 1), "Air out"), shaft("shaft", (-45, 0), (-1, 0), "Pulley")],
     [pick("kind", "Kind", "roots", [("roots", "Roots (compresses at the outlet)"), ("screw", "Twin screw (compresses inside)")]), P("displacement", "Displacement per turn", "volume", 1.5e-3, "L", 1e-6, 1), num("internal_ratio", "Built-in pressure ratio", 1.3, 1, 5, "Twin screw only", **ADV), pct("leakage", "Leakage", 0.10, 0, 1, "Back flow through the gaps at 1 bar boost and 10000 rpm", **ADV), pct("mechanical", "Mechanical efficiency", 0.92, 0.2, 1, **ADV),
      count("lobes", "Lobes per rotor", 4, 2, 8, "Pitch of the whine: pulses per turn"), num("pulsation", "Pulsation", 1.0, 0, 5, "Strength of the back-flow pulses at the outlet", group="Sound", **ADV), P("inertia", "Moment of inertia", "inertia", 2e-3, "kgm2", 1e-8, 100, **ADV)], keywords="supercharger roots twin screw eaton whipple lysholm", signals=SHAFT_SIGNALS + FLOW_SIGNALS)
part("cooler", "Intercooler", "boost", "Cools compressed air (or recirculated exhaust) in many flat tubes: denser charge, less knock.", (120, 80), THROUGH(60),
     [count("tubes", "Tubes", 300, 1, 1e5, "Including the passages between fins"), mm("tube_diameter", "Hydraulic diameter", 0.004, 1e-4, 0.1), mm("core_length", "Tube length", 0.5, 1e-2, 5, "Along the charge air"), temp("coolant", "Cooling medium", None, help="Air or water temperature; empty: ambient"), P("tanks", "Volume of each end tank", "volume", 1.2e-3, "L", 1e-6, 1), num("heat", "Heat transfer factor", 1.6, 0.1, 20, "Fins and turbulators", **ADV)], keywords="intercooler charge air egr cooler radiator heat exchanger", signals=NODE_SIGNALS)
part("air_filter", "Air filter", "boost", "Airbox with a filter element between its dirty and clean side.", (90, 80), THROUGH(45), [P("volume", "Box volume", "volume", 7e-3, "L", 1e-5, 10), bar("drop", "Pressure loss at 300 kg/h", 400.0, 0, 1e5, "Clean paper element 300 to 600 Pa", unit="Pa")], keywords="airbox filter", signals=NODE_SIGNALS)

# --- mechanics ----------------------------------------------------------------------------------------------------------------------
part("dyno", "Dynamometer", "mechanics", "A brake that holds the engine at the speed you choose and measures torque. Switch it off and the engine revs freely.", (80, 70), [shaft("shaft", (-40, 0), (-1, 0), "Shaft")], [flag("hold", "Holds the speed", True, live=True, **RUN), P("speed", "Speed", "rpm", 3000.0, "rpm", 0, 60000, live=True, **RUN)], keywords="brake load test bench", signals=SHAFT_SIGNALS + [q("power", "Power", "power", "kW")])
part("load", "Load (fan, propeller, pump)", "mechanics", "Takes torque that grows with speed.", (70, 70), [shaft("shaft", (-35, 0), (-1, 0), "Shaft")], [P("torque", "Torque at the reference speed", "torque", 20.0, "Nm", 0, 1e7, live=True, **RUN), P("reference", "Reference speed", "rpm", 3000.0, "rpm", 1, 1e5), num("exponent", "Grows with speed to the power", 2.0, 0, 4, "2: fan, propeller, water pump. 0: constant"), P("inertia", "Moment of inertia", "inertia", 0.01, "kgm2", 0, 1e5)], keywords="propeller fan pump brake", signals=SHAFT_SIGNALS)
part("flywheel", "Flywheel", "mechanics", "Inertia on a shaft.", (60, 70), [shaft("a", (-30, 0), (-1, 0)), shaft("b", (30, 0), (1, 0))], [P("inertia", "Moment of inertia", "inertia", 0.1, "kgm2", 1e-9, 1e6)], keywords="inertia mass", signals=SHAFT_SIGNALS)
part("gear", "Gear or belt drive", "mechanics", "Connects two shafts at a fixed ratio: blower belts, second crankshafts, reduction gears.", (60, 80), [shaft("a", (-30, -20), (-1, 0), "Side A"), shaft("b", (30, 20), (1, 0), "Side B")], [num("ratio", "B turns per turn of A", 2.0, -100, 100, "Negative reverses the direction"), pct("efficiency", "Efficiency", 0.98, 0.1, 1, **ADV), P("inertia", "Moment of inertia at A", "inertia", 0.0, "kgm2", 0, 1e5, **ADV)], keywords="belt pulley chain ratio transmission", signals=SHAFT_SIGNALS)
part("clutch", "Clutch", "mechanics", "Connects or separates two shafts while they turn.", (50, 60), [shaft("a", (-25, 0), (-1, 0), "Engine side"), shaft("b", (25, 0), (1, 0), "Driven side"), sig_in("engage", (0, -30), (0, -1), "Engage")], [P("torque", "Largest torque", "torque", 400.0, "Nm", 0, 1e7), pct("engaged", "Engaged", 1.0, 0, 1, live=True, **RUN)], keywords="coupling", signals=SHAFT_SIGNALS)
part("vehicle", "Gearbox and vehicle", "mechanics", "Clutch, gears and a car (or bike) to push: the engine pulls through the gears and you hear it shift.", (120, 70), [shaft("shaft", (-60, 0), (-1, 0), "Engine")],
     [P("mass", "Mass", "mass", 1300.0, "kg", 1, 1e6), P("wheel_radius", "Tyre radius", "length", 0.31, "mm", 0.01, 5), P("gears", "Gear ratios", "text", "3.6, 2.1, 1.45, 1.1, 0.9, 0.75", help="First to last, separated by commas"), num("final_drive", "Final drive", 4.1, 0.1, 50), P("drag_area", "Drag area (Cd x A)", "area", 0.65, "m2", 0, 100), pct("rolling", "Rolling resistance", 0.012, 0, 1, **ADV), pct("driveline", "Driveline efficiency", 0.92, 0.1, 1, **ADV),
      pick("shifting", "Shifting", "auto", [("auto", "By itself"), ("manual", "With the gear control")]), P("shift_up", "Shifts up at", "rpm", None, "rpm", 100, 40000, help="Empty: at the red line"), P("shift_time", "Shift time", "time", 0.18, "ms", 0.01, 3), pick("gear", "Gear", "1", [("0", "Neutral"), ("1", "1"), ("2", "2"), ("3", "3"), ("4", "4"), ("5", "5"), ("6", "6"), ("7", "7"), ("8", "8")], live=True, **RUN), pct("brake", "Brake", 0.0, 0, 1, live=True, **RUN), pct("slope", "Uphill", 0.0, -0.4, 0.4, live=True, **RUN)], keywords="car bike gearbox transmission drive road", signals=SHAFT_SIGNALS + [q("road_speed", "Road speed", "speed", "km/h"), q("gear", "Gear", "number", "")])
part("motor", "Electric motor", "mechanics", "Drives or brakes a shaft: hybrid boost, electric turbo, starter-generator.", (70, 70), [shaft("shaft", (-35, 0), (-1, 0), "Shaft"), sig_in("demand", (0, -35), (0, -1), "Demand")], [P("torque", "Largest torque", "torque", 50.0, "Nm", 0, 1e6), P("power", "Largest power", "power", 20e3, "kW", 0, 1e8), num("demand", "Demand", 0.0, -1, 1, "1: full drive, -1: full braking", live=True, **RUN), P("inertia", "Moment of inertia", "inertia", 1e-3, "kgm2", 0, 1e4)], keywords="hybrid e-turbo generator starter mgu", signals=SHAFT_SIGNALS)

# --- control ---------------------------------------------------------------------------------------------------------------------------
part("knob", "Knob", "control", "A slider that appears in the control panel and sends its value anywhere.", (60, 40), [sig_out("out", (30, 0), (1, 0), "Value")], [P("name", "Name", "text", "Knob"), num("value", "Value", 0.5, live=True, **RUN), num("lo", "Smallest", 0.0), num("hi", "Largest", 1.0), P("unit", "Unit shown", "text", "")], keywords="slider input constant")
part("sensor", "Sensor", "control", "Reads a value from the pipe or part it is mounted on.", (40, 40), [Port("tip", "mount", (0, 20), (0, 1), "Measuring point"), sig_out("out", (20, 0), (1, 0), "Value")], [P("quantity", "Measures", "signal", "pressure"), P("filter", "Averages over", "time", 0.02, "ms", 0, 10, help="Smooths out single pulses")], keywords="pressure temperature speed lambda gauge map boost")
part("pid", "PID controller", "control", "Moves its output until the measured value meets the target.", (70, 60), [sig_in("target", (-35, -15), (-1, 0), "Target"), sig_in("measured", (-35, 15), (-1, 0), "Measured"), sig_out("out", (35, 0), (1, 0), "Output")], [num("target", "Target if not connected", 0.0, live=True, **RUN), num("kp", "P", 1.0, live=True), num("ki", "I (per second)", 1.0, live=True), num("kd", "D (seconds)", 0.0, live=True, **ADV), num("lo", "Smallest output", 0.0), num("hi", "Largest output", 1.0), num("start", "Output at the start", 0.0)], keywords="controller regulator closed loop")
part("lookup", "Lookup table", "control", "Turns one or two inputs into an output by a curve or map.", (70, 60), [sig_in("x", (-35, -15), (-1, 0), "Input"), sig_in("y", (-35, 15), (-1, 0), "Second input"), sig_out("out", (35, 0), (1, 0), "Output")], [table("curve", "Curve", [("x", "Input", "number", ""), ("value", "Output", "number", "")]), table("map", "Map", [("x", "Input", "number", ""), ("y", "Second input", "number", ""), ("value", "Output", "number", "")], "Used when the second input is connected")], keywords="map characteristic curve")
part("math", "Formula", "control", "Calculates its output from up to four inputs, for example  a * 0.5 + max(b, 2).", (80, 70), [sig_in("a", (-40, -24), (-1, 0), "a"), sig_in("b", (-40, -8), (-1, 0), "b"), sig_in("c", (-40, 8), (-1, 0), "c"), sig_in("d", (-40, 24), (-1, 0), "d"), sig_out("out", (40, 0), (1, 0), "Output")], [P("formula", "Formula", "text", "a", help="+ - * / ** ( ) min max abs sqrt sin cos exp log clip(x, lo, hi) step(x) and t, the time in seconds")], keywords="expression add multiply function")
part("relay", "Switch with hysteresis", "control", "Switches on above one value and off below another.", (60, 50), [sig_in("in", (-30, 0), (-1, 0), "Input"), sig_out("out", (30, 0), (1, 0), "Output")], [num("on_at", "On above", 1.0, live=True), num("off_at", "Off below", 0.8, live=True), num("on", "Output when on", 1.0), num("off", "Output when off", 0.0)], keywords="threshold comparator on off")
part("generator", "Signal generator", "control", "Steps, ramps, sines or a table over time.", (70, 50), [sig_out("out", (35, 0), (1, 0), "Output")], [pick("shape", "Shape", "table", [("table", "Table over time"), ("sine", "Sine"), ("square", "Square"), ("ramp", "Ramp")]), table("curve", "Table", [("t", "Time", "time", "s"), ("value", "Value", "number", "")]), num("offset", "Middle", 0.0), num("amplitude", "Amplitude", 1.0), P("frequency", "Frequency", "frequency", 1.0, "Hz", 0, 1000), flag("repeat", "Repeats", False)], keywords="input profile drive cycle step")
part("delay", "Lag", "control", "Smooths a signal like a slow actuator.", (50, 40), [sig_in("in", (-25, 0), (-1, 0), "Input"), sig_out("out", (25, 0), (1, 0), "Output")], [P("time", "Time constant", "time", 0.1, "s", 0, 1000, live=True)], keywords="filter low pass")

# --- instruments ----------------------------------------------------------------------------------------------------------------------------
part("mouth_hole", "Blown edge", "instruments", "An air jet across a hole with a sharp edge: flutes, organ pipes, bottles, whistles.", (60, 50), [gas("bore", (0, 25), (0, 1), "Into the pipe or bottle")],
     [P("area", "Hole area", "area", 60e-6, "mm2", 1e-8, 1), mm("length", "Hole depth", 0.005, 1e-4, 1), num("blow", "Blowing pressure", 1.0, 0, 6, "In multiples of the full pressure below", live=True, **RUN), bar("pressure", "Full pressure", 500.0, 1, 1e6, unit="Pa"), mm("window", "Distance lips to edge", 0.0075, 1e-4, 0.5), mm("height", "Jet thickness", 0.001, 1e-5, 0.1), mm("offset", "Jet offset", 0.0001, -0.05, 0.05, **ADV), num("lip", "Lip position", 1.0, 0.3, 1.5, live=True, **RUN), pct("turbulence", "Breath noise", 0.02, 0, 1, **ADV)], keywords="flute organ whistle bottle jet edge", signals=NODE_SIGNALS)
part("reed_mouth", "Reed mouthpiece", "instruments", "A cane reed that the breath pushes shut: clarinet, saxophone.", (70, 44), [gas("bore", (35, 0), (1, 0), "Into the bore")],
     [bar("pressure", "Full breath pressure", 5000.0, 1, 1e6, unit="kPa"), num("blow", "Breath", 0.62, 0, 3, live=True, **RUN), P("area", "Opening at rest", "area", 12e-6, "mm2", 1e-8, 1e-2), P("frequency", "Reed frequency", "frequency", 2400.0, "Hz", 10, 1e5), num("damping", "Damping", 0.25, 0.001, 5, **ADV), mm("rest", "Rest opening", 0.00075, 1e-5, 0.02), num("closing_pressure", "Pressure that closes it", 6000.0, 10, 1e6, "Pa"), mm("width", "Reed width", 0.013, 1e-3, 0.1, **ADV)], keywords="clarinet saxophone oboe cane", signals=NODE_SIGNALS)
part("lips", "Brass mouthpiece", "instruments", "The player's lips, pushed open by the breath: trumpet, trombone, tuba.", (70, 44), [gas("bore", (35, 0), (1, 0), "Into the bore")],
     [bar("pressure", "Full breath pressure", 6000.0, 1, 1e6, unit="kPa"), num("blow", "Breath", 1.0, 0, 3, live=True, **RUN), P("frequency", "Lip frequency", "frequency", 220.0, "Hz", 10, 1e4), num("tension", "Lip tension", 1.0, 0.2, 6, live=True, **RUN), num("damping", "Damping", 0.12, 0.001, 5, **ADV), mm("rest", "Rest opening", 0.0001, 0, 0.02, **ADV), num("lift_per_pascal", "Opening per pascal", 2.0e-7, 1e-10, 1e-3, "m/Pa", **ADV), mm("width", "Lip width", 0.012, 1e-3, 0.1, **ADV), mm("max_lift", "Largest opening", 0.003, 1e-4, 0.05, **ADV)], keywords="trumpet trombone horn tuba brass", signals=NODE_SIGNALS)
part("tone_hole", "Tone hole", "instruments", "A finger hole: open it and the pipe gets shorter.", (30, 34), [gas("bore", (0, 17), (0, 1), "On the pipe")], [mm("diameter", "Diameter", 0.007, 1e-4, 0.2), mm("length", "Depth", 0.004, 1e-4, 0.1), num("open", "Open", 1.0, 0, 1, "0 closed, 1 open", live=True, **RUN)], keywords="finger hole key", signals=NODE_SIGNALS)

# --- openings and measuring ----------------------------------------------------------------------------------------------------------------------
part("open_air", "Open air", "air", "The atmosphere. Sound leaves here and reaches the microphones. A free pipe end does the same; use this part to set the kind of opening.", (50, 50), [gas("port", (-25, 0), (-1, 0), "Opening", many=True)],
     [pick("opening", "Opening", "unflanged", [("unflanged", "Free pipe end"), ("flanged", "Flush in a wall"), ("none", "Silent (no sound radiated)")]), bar("pressure", "Pressure", None, 1, 1e9, "Empty: ambient", **ADV), temp("temperature", "Temperature", None, help="Empty: ambient", **ADV)], keywords="atmosphere ambient tailpipe outlet inlet")
part("supply", "Pressure supply", "air", "Air (or any gas) at a pressure you set: compressed air line, lungs, boost from elsewhere.", (60, 60), [gas("port", (30, 0), (1, 0), "Outlet", many=True), sig_in("level", (0, -30), (0, -1), "Pressure command")],
     [bar("pressure", "Pressure above ambient", 1.0e5, -1e5, 1e9), num("level", "Level", 1.0, 0, 3, "Scales the pressure", live=True, **RUN), temp("temperature", "Temperature", None, help="Empty: ambient"), P("gas", "Gas", "text", None, help="Name of one of the gases of this model")], keywords="compressor shop air tank reservoir boost", signals=NODE_SIGNALS)
part("speaker", "Loudspeaker", "air", "Test sound: sweeps, tones or noise, for measuring mufflers and resonances.", (60, 60), [gas("port", (30, 0), (1, 0), "Into the pipe")], [pick("sound", "Sound", "sweep", [("sweep", "Sweep"), ("sine", "Tone"), ("noise", "Noise"), ("pulse", "Pulses")]), P("frequency", "Frequency (or start of the sweep)", "frequency", 50.0, "Hz", 1, 1e5, live=True, **RUN), P("frequency_end", "End of the sweep", "frequency", 3000.0, "Hz", 1, 1e5), P("period", "Sweep time", "time", 2.0, "s", 0.01, 100), num("level", "Volume flow", 1e-3, 0, 10, "m³/s, peak", live=True, **RUN)], keywords="source excitation transmission loss test")
part("microphone", "Microphone", "air", "Hears every opening, the engine block and thin walls, each with its distance and direction.", (40, 40), [],
     [P("name", "Name", "text", "Microphone"), P("near", "Near", "text", None, help="Name of the opening it is placed at; empty: the exhaust"), P("distance", "Distance", "length", 0.5, "m", 0.01, 1000), deg("angle", "Angle to the axis", 45.0, 0, 180), P("height", "Height above the ground", "length", None, "m", 0, 1000, help="Empty: no ground"), P("pass_speed", "Drives past at", "speed", 0.0, "km/h", 0, 1000, help="Not zero: the vehicle passes the microphone, with Doppler shift", **ADV)], keywords="mic listener ear sound level")
part("probe", "Probe", "air", "Shows a value as a curve and lets you hear it. Drop it on a pipe or part.", (30, 30), [Port("tip", "mount", (0, 15), (0, 1), "Measuring point")], [P("quantity", "Shows", "signal", "pressure"), P("name", "Name", "text", "")], keywords="scope pressure gauge measure")


def problems_of_library():
    """Consistency check used by the tests."""
    out = []
    for t in [PIPE, *TYPES.values()]:
        ids = [p.id for p in t.params]
        out += [f"{t.id}: setting '{i}' defined twice" for i in set(ids) if ids.count(i) > 1]
        for p in t.params:
            if p.dim == "choice" and p.default not in [c[0] for c in p.choices]:
                out.append(f"{t.id}.{p.id}: default is not a choice")
            if p.default is not None and isinstance(p.default, (int, float)) and not isinstance(p.default, bool):
                if (p.lo is not None and p.default < p.lo) or (p.hi is not None and p.default > p.hi):
                    out.append(f"{t.id}.{p.id}: default {p.default} outside [{p.lo}, {p.hi}]")
    return out


def export() -> dict:
    """Everything the window needs to know about parts."""
    from ..units import UNITS
    from .assemblies import assemblies

    def keep(v):  # drop what was not given, but not zeros: 0 == False in Python
        return v is not None and v != "" and v is not False

    def clean(t):
        d = asdict(t)
        d["params"] = [{k: v for k, v in p.items() if keep(v) or (k == "default" and v is False)} for p in d["params"]]
        d["ports"] = [{k: v for k, v in p.items() if keep(v)} for p in d["ports"]]
        return d

    return {"categories": [{"id": i, "title": t, "types": [k for k, v in TYPES.items() if v.category == i]} for i, t in CATEGORIES],
            "types": {k: clean(v) for k, v in TYPES.items()}, "pipe": clean(PIPE), "assemblies": assemblies(),
            "units": {d: {u: list(f) if isinstance(f, tuple) else f for u, f in t.items()} for d, t in UNITS.items()}}


BASE = {"length": "m", "area": "m2", "volume": "m3", "pressure": "Pa", "temperature": "K", "speed": "m/s", "angle": "deg", "time": "s", "frequency": "Hz", "rpm": "rpm", "torque": "Nm", "inertia": "kgm2", "mass": "kg", "power": "W"}


# --- the library as text -------------------------------------------------------------------------------
def shown(p: Param) -> str:
    """The default of a setting as people write it."""
    from ..units import parse

    v = p.default
    if v is None or v == "":
        return "automatic" if p.dim not in ("text", "table") else "empty"
    if isinstance(v, bool):
        return "on" if v else "off"
    if p.dim in ("choice", "text", "signal", "count", "table", "switch") or isinstance(v, str):
        return str(v)
    if p.unit in ("", None):
        return f"{v:g}" if p.dim == "number" else f"{v:g} {BASE.get(p.dim, '')}".strip()
    one = parse(f"1 {p.unit}", p.dim) if p.unit not in ("degC",) else None
    return f"{v - 273.15:.4g} °C" if one is None else f"{v / one:.4g} {p.unit}"


def describe(t: PartType) -> str:
    """Everything about a part, for the terminal."""
    out = [f"{t.title}  (type: {t.id})", t.summary, ""]
    if t.ports:
        out.append("Connections")
        out += [f"  {q.id:12s} {q.kind:7s} {q.label}" for q in t.ports]
        out.append("")
    group = None
    for p in t.params:
        if p.group != group:
            group = p.group
            out.append(group if group != "Main" else "Settings")
        note = ("; ".join(f"{c[0]}: {c[1]}" for c in p.choices) if p.choices else "") or ("columns " + ", ".join(c[0] for c in p.columns) if p.columns else "")
        out.append(f"  {p.id:20s} {shown(p):>14s}   {p.label}" + (f". {p.help.rstrip('.')}" if p.help else "") + (f" [{note}]" if note else ""))
    if t.signals:
        out += ["", "Can be measured: " + ", ".join(q[0] for q in t.signals)]
    return "\n".join(out)


def reference() -> str:
    """docs/PARTS.md."""
    out = ["# All parts and their settings", "", "Written by `python tools/make_docs.py` from the library itself, so it always matches the program.",
           "You see the same texts in the window when you select a part. The same list in the terminal: `gascoustic parts`, `gascoustic parts cylinder`.", "",
           "A setting left out takes the value in the column *Default*. \"automatic\" means the program works it out from the rest of the model. Settings marked ● act at once while the simulation runs; the others rebuild the model, which takes about a tenth of a second.", ""]
    for id, title in CATEGORIES:
        out.append(f"- [{title}](#{title.lower().replace(' ', '-')}): " + ", ".join(t.title for t in TYPES.values() if t.category == id))
    for id, title in [("pipe", "Pipe"), *CATEGORIES]:
        if id != "pipe":
            out += ["", f"## {title}"]
        for t in [PIPE] if id == "pipe" else [t for t in TYPES.values() if t.category == id]:
            out += ["", f"### {t.title} (`{t.id}`)", "", t.summary, ""]
            if t.ports:
                out += ["Connections: " + ", ".join(f"`{q.id}` ({q.label or q.kind})" for q in t.ports) + ".", ""]
            if t.params:
                out += ["| Setting | Meaning | Default |", "| --- | --- | --- |"]
                for p in t.params:
                    note = "; ".join(f"`{c[0]}` {c[1]}" for c in p.choices) if p.choices else "table with " + ", ".join(f"{c[1]}" for c in p.columns) if p.columns else ""
                    text = p.label + (" ●" if p.live else "") + (f". {p.help.rstrip('.')}" if p.help else "") + (f". {note}" if note else "")
                    out.append(f"| `{p.id}` | {text.replace('|', '/')} | {shown(p)} |")
                out.append("")
            if t.signals:
                out += ["Can be measured: " + ", ".join(f"{q[1].lower()} (`{q[0]}`)" for q in t.signals) + "."]
    return "\n".join(out).replace("\n\n\n", "\n\n") + "\n"
