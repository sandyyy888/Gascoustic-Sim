"""A description made of parts: read it, work out its expressions, check every setting and connection.

Problems are collected instead of raised, so the window can mark all of them at once.
"""
from __future__ import annotations

import ast
import difflib
import math
import operator
import re
from dataclasses import dataclass, field

from ..units import UNITS, ConfigError, parse
from .library import PIPE, TYPES, PartType

TOP = {"name", "description", "ambient", "fuel", "gas", "octane", "variables", "parts", "pipes", "links", "probes", "microphones", "run",
       "simulation", "automation", "notes", "score", "comments"}
DRAWING = {"type", "at", "turn", "flip", "size", "label", "group", "locked"}


@dataclass
class Issue:
    level: str  # error, warning, info
    text: str
    id: str = ""  # part or pipe
    key: str = ""  # setting or port

    def as_dict(self):
        return {"level": self.level, "text": self.text, "id": self.id, "key": self.key}


@dataclass
class Place:
    """Something a pipe end or a link refers to: a port, a spot on a pipe, or a free point of the drawing."""

    kind: str  # port, pipe, free
    id: str = ""
    port: str = ""
    s: float = 0.5  # position along a port that is a line
    x: float = 0.0  # metres along a pipe
    xy: tuple = (0.0, 0.0)

    @property
    def key(self):
        return (self.id, self.port)


@dataclass
class Part:
    id: str
    type: PartType
    v: dict
    at: tuple = (0.0, 0.0)
    turn: int = 0
    flip: bool = False
    size: tuple = (0, 0)
    label: str = ""
    given: set = field(default_factory=set)  # settings the user filled in

    def __getitem__(self, key):
        return self.v[key]

    @property
    def title(self):
        return self.label or self.id

    def point(self, port, s=0.5):
        """Where a port lies on the drawing."""
        p = next(q for q in self.type.ports if q.id == port)
        w, h = self.size
        w0, h0 = self.type.size
        x, y = p.at
        if p.strip == "edge":
            u = (s % 1.0) * 2 * (w + h)
            for dx, dy, n in ((1, 0, w), (0, 1, h), (-1, 0, w), (0, -1, h)):
                if u <= n:
                    break
                u -= n
            cx, cy = {(1, 0): (-w / 2, -h / 2), (0, 1): (w / 2, -h / 2), (-1, 0): (w / 2, h / 2), (0, -1): (-w / 2, h / 2)}[dx, dy]
            x, y = cx + dx * u, cy + dy * u
        elif p.strip:
            x0, y0, x1, y1 = p.strip
            x, y = x0 + (x1 - x0) * s, y0 + (y1 - y0) * s
        if p.strip != "edge" and (w0, h0) != (0, 0):
            x, y = x * w / w0, y * h / h0
        return self._place(x, y)

    def _place(self, x, y):
        if self.flip:
            x = -x
        for _ in range(int(self.turn // 90) % 4):
            x, y = -y, x
        return self.at[0] + x, self.at[1] + y


@dataclass
class PipeDef:
    id: str
    a: Place
    b: Place
    v: dict
    via: list
    label: str = ""
    given: set = field(default_factory=set)

    def __getitem__(self, key):
        return self.v[key]


# --- expressions -------------------------------------------------------------------------------------
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
        ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Lt: operator.lt, ast.Gt: operator.gt, ast.LtE: operator.le, ast.GtE: operator.ge}
FUNCTIONS = {"min": min, "max": max, "abs": abs, "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "exp": math.exp, "log": math.log,
             "pi": math.pi, "round": round, "clip": lambda x, lo, hi: min(max(x, lo), hi), "step": lambda x: 1.0 if x > 0 else 0.0}


def compile_expression(text: str):
    """Turn a formula into a function of a dictionary of names. Only arithmetic is possible in it."""
    try:
        tree = ast.parse(text.strip(), mode="eval").body
    except SyntaxError:
        raise ConfigError(f"cannot read the formula '{text.strip()}'") from None

    def go(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            v = float(n.value)
            return lambda env: v
        if isinstance(n, ast.Name):
            k = n.id
            if k in FUNCTIONS and not callable(FUNCTIONS[k]):
                return lambda env: env.get(k, FUNCTIONS[k])

            def look(env):
                if k not in env:
                    hint = difflib.get_close_matches(k, list(env), 1)
                    raise ConfigError(f"there is no variable named '{k}'" + (f"; did you mean '{hint[0]}'?" if hint else ""))
                return env[k]

            return look
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            f, a, b = _OPS[type(n.op)], go(n.left), go(n.right)
            return lambda env: f(a(env), b(env))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            f, a = _OPS[type(n.op)], go(n.operand)
            return lambda env: f(a(env))
        if isinstance(n, ast.Compare) and len(n.ops) == 1 and type(n.ops[0]) in _OPS:
            f, a, b = _OPS[type(n.ops[0])], go(n.left), go(n.comparators[0])
            return lambda env: 1.0 if f(a(env), b(env)) else 0.0
        if isinstance(n, ast.IfExp):
            t, a, b = go(n.test), go(n.body), go(n.orelse)
            return lambda env: a(env) if t(env) else b(env)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and callable(FUNCTIONS.get(n.func.id)) and not n.keywords:
            f, args = FUNCTIONS[n.func.id], [go(a) for a in n.args]
            return lambda env: f(*(a(env) for a in args))
        raise ConfigError(f"'{text.strip()}' uses something a formula cannot do (allowed: + - * / ** ( ) and {', '.join(k for k in FUNCTIONS)})")

    f = go(tree)

    def run(env):
        try:
            v = f(env)
        except (ZeroDivisionError, OverflowError, ValueError) as e:
            if isinstance(e, ConfigError):
                raise
            raise ConfigError(f"the formula '{text.strip()}' has no result: {e}") from None
        if isinstance(v, complex) or not math.isfinite(v):
            raise ConfigError(f"the formula '{text.strip()}' has no finite result")
        return float(v)

    return run


def any_quantity(value, where):
    """A number with a unit of any kind, as SI."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value)
    for dim in UNITS:
        try:
            return parse(text, dim, where)
        except ConfigError:
            continue
    raise ConfigError(f"{where}: cannot read '{value}' as a number with a unit")


def evaluate_variables(raw: dict):
    """All variables as SI numbers; they may refer to each other in any order."""
    done, issues, active = {}, [], []

    class Env(dict):
        def __contains__(self, k):
            return k in raw

        def __iter__(self):
            return iter(raw)

        def __getitem__(self, k):
            return value(k)

        def get(self, k, default=None):
            return value(k) if k in raw else default

    def value(k):
        if k in done:
            return done[k]
        if k in active:
            raise ConfigError(f"variables {' and '.join(sorted(set(active[active.index(k):])))} refer to each other in a circle")
        active.append(k)
        try:
            v = raw[k]
            done[k] = compile_expression(v[1:])(Env()) if isinstance(v, str) and v.lstrip().startswith("=") else any_quantity(v, f"variable {k}")
        finally:
            active.pop()
        return done[k]

    for k in raw:
        if not re.fullmatch(r"[A-Za-z_]\w*", str(k)) or k in FUNCTIONS:
            issues.append(Issue("error", f"'{k}' cannot be the name of a variable (letters, digits and _ only)", key=str(k)))
            done[k] = 0.0
            continue
        try:
            value(k)
        except ConfigError as e:
            issues.append(Issue("error", str(e), key=str(k)))
            done[k] = 0.0
    return done, issues


# --- settings --------------------------------------------------------------------------------------------
def shown(value, unit, dim):
    """An SI value in the unit the window shows."""
    f = UNITS.get(dim, {}).get(unit.lower().replace("²", "2").replace("³", "3")) if unit else None
    if f is None:
        return f"{value:g}"
    x = (value - f[1]) / f[0] if isinstance(f, tuple) else value / f
    return f"{x:.6g} {unit}"


def read_value(p, raw, env, where=""):
    """One setting in SI, from what the file or the window says. None means: choose for me."""
    if raw is None or raw == "":
        return p.default
    if p.dim in ("text", "signal"):
        return str(raw)
    if p.dim == "switch":
        if isinstance(raw, str) and raw.lower() in ("yes", "on", "true", "no", "off", "false"):
            return raw.lower() in ("yes", "on", "true")
        if isinstance(raw, (bool, int)):
            return bool(raw)
        raise ConfigError("must be on or off")
    if p.dim == "choice":
        r = str(raw)
        for v, label in p.choices:
            if r.lower() in (str(v).lower(), str(label).lower()):
                return v
        hint = difflib.get_close_matches(r, [str(c[0]) for c in p.choices], 1)
        raise ConfigError(f"'{raw}' is not one of {', '.join(str(c[0]) for c in p.choices)}" + (f"; did you mean '{hint[0]}'?" if hint else ""))
    if p.dim == "table":
        if not isinstance(raw, (list, tuple)):
            raise ConfigError("must be a list of rows")
        rows = []
        for i, r in enumerate(raw):
            r = [r.get(c[0]) for c in p.columns] if isinstance(r, dict) else list(r)
            if all(x in (None, "") for x in r):
                continue
            if len(r) != len(p.columns):
                raise ConfigError(f"row {i + 1} needs {len(p.columns)} values ({', '.join(c[1] for c in p.columns)})")
            row = []
            for x, (_, label, dim, unit) in zip(r, p.columns):
                try:
                    bare = isinstance(x, (int, float)) or re.fullmatch(r"\s*[-+]?[\d.]+(?:[eE][-+]?\d+)?\s*", str(x))
                    known = unit and unit.lower().replace("²", "2").replace("³", "3") in UNITS.get(dim, {})
                    row.append(parse(f"{x} {unit}" if bare and known else x, dim))
                except ConfigError:
                    raise ConfigError(f"row {i + 1}: '{x}' is no {label.lower()}") from None
            rows.append(row)
        return rows or None
    if isinstance(raw, str) and raw.lstrip().startswith("="):
        x = compile_expression(raw.lstrip()[1:])(env)
    else:
        x = parse(raw, "number" if p.dim == "count" else p.dim, p.label)
    if p.dim == "count":
        x = int(round(x))
    if p.lo is not None and x < p.lo - 1e-9 * abs(p.lo) - 1e-15 or p.hi is not None and x > p.hi + 1e-9 * abs(p.hi):
        lo, hi = (shown(q, p.unit, p.dim) if q is not None else "" for q in (p.lo, p.hi))
        raise ConfigError(f"{shown(x, p.unit, p.dim)} is outside the possible range, {lo} to {hi}")
    return x


def read_settings(kind: PartType, raw: dict, env, id, issues, skip=()):
    known = {p.id: p for p in kind.params}
    out, given = {}, set()
    for k in raw:
        if k in known or k in skip:
            continue
        hint = difflib.get_close_matches(str(k), list(known), 1)
        issues.append(Issue("error", f"{kind.title} has no setting '{k}'" + (f"; did you mean '{hint[0]}'?" if hint else ""), id, str(k)))
    for k, p in known.items():
        try:
            out[k] = read_value(p, raw.get(k), env)
            if raw.get(k) not in (None, ""):
                given.add(k)
        except ConfigError as e:
            text = str(e)
            issues.append(Issue("error", text if text.startswith(p.label) else f"{p.label}: {text}", id, k))
            out[k] = p.default
    return out, given


# --- the whole model ------------------------------------------------------------------------------------------
_PIPE_AT = re.compile(r"^(.+)@\s*(.+)$")


class Model:
    def __init__(self, raw: dict):
        self.raw = raw
        self.issues: list[Issue] = []
        self.name, self.description = str(raw.get("name") or "Untitled"), str(raw.get("description") or "").strip()
        for k in raw:
            if k not in TOP:
                hint = difflib.get_close_matches(str(k), sorted(TOP), 1)
                self.issues.append(Issue("error", f"unknown block '{k}'" + (f"; did you mean '{hint[0]}'?" if hint else ""), key=str(k)))
        self.variables, bad = evaluate_variables({str(k): v for k, v in (raw.get("variables") or {}).items()})
        self.issues += bad
        self.parts: dict[str, Part] = {}
        self.pipes: dict[str, PipeDef] = {}
        self.links: list[tuple[Place, Place]] = []
        for id, body in (raw.get("parts") or {}).items():
            self._part(str(id), body)
        pipes = raw.get("pipes") or {}
        if isinstance(pipes, list):  # a list with ids is fine too
            pipes = {str(b.get("id", f"pipe{i + 1}")): {k: v for k, v in b.items() if k != "id"} for i, b in enumerate(pipes)}
        self._lengths = {}
        for id, body in pipes.items():
            if isinstance(body, dict) and str(id) not in self.parts:
                v, given = read_settings(PIPE, body, self.variables, str(id), self.issues, {"from", "to", "via", "label", "group", "locked"})
                self._lengths[str(id)] = v["profile"][-1][0] if v["profile"] else v["length"]
                self.pipes[str(id)] = PipeDef(str(id), None, None, v, [tuple(map(float, q)) for q in body.get("via") or []], str(body.get("label") or ""), given)
            else:
                self.error(f"'{id}' is used for a pipe and for a part" if str(id) in self.parts else "a pipe needs a block of settings", str(id))
        for id, p in list(self.pipes.items()):
            p.a, p.b = (self.place(pipes[id if id in pipes else int(id)].get(k), id, k) for k in ("from", "to"))
            self._check_profile(p)
        for i, ln in enumerate(raw.get("links") or []):
            if not isinstance(ln, (list, tuple)) or len(ln) != 2:
                self.error(f"link {i + 1} must name two ports", key=str(i))
                continue
            a, b = (self.place(q, str(q).split(".")[0].split("@")[0], "link") for q in ln)
            if a.kind != "free" and b.kind != "free":
                self.links.append((a, b))
        self._check_ports()

    # --- reading ---------------------------------------------------------------------------------------
    def error(self, text, id="", key=""):
        self.issues.append(Issue("error", text, id, key))

    def warn(self, text, id="", key=""):
        self.issues.append(Issue("warning", text, id, key))

    def info(self, text, id="", key=""):
        self.issues.append(Issue("info", text, id, key))

    def _part(self, id, body):
        if not isinstance(body, dict) or "type" not in body:
            self.error("a part needs a type", id)
            return
        t = TYPES.get(str(body["type"]))
        if t is None:
            hint = difflib.get_close_matches(str(body["type"]), list(TYPES), 1)
            self.error(f"there is no part of type '{body['type']}'" + (f"; did you mean '{hint[0]}'?" if hint else ""), id, "type")
            return
        if not re.fullmatch(r"[\w\- ]+", id):
            self.error(f"'{id}' cannot be the name of a part (letters, digits, - and _ only)", id)
        v, given = read_settings(t, body, self.variables, id, self.issues, DRAWING)
        at = body.get("at") or (0, 0)
        size = body.get("size") or t.size
        self.parts[id] = Part(id, t, v, (float(at[0]), float(at[1])), int(body.get("turn") or 0), bool(body.get("flip")), (float(size[0]), float(size[1])), str(body.get("label") or ""), given)

    def place(self, spec, id="", key="") -> Place:
        if isinstance(spec, (list, tuple)) and len(spec) == 2:
            return Place("free", xy=(float(spec[0]), float(spec[1])))
        if spec is None or spec == "":
            return Place("free")
        text = str(spec).strip()
        m = _PIPE_AT.match(text)
        if m:
            pid, where = m.group(1).strip(), m.group(2).strip()
            if pid not in self._lengths:
                self.error(f"there is no pipe named '{pid}'", id, key)
                return Place("free")
            L = self._lengths[pid]
            try:
                x = float(where) * L if re.fullmatch(r"[\d.]+", where) else L * float(where[:-1]) / 100 if where.endswith("%") else parse(where, "length", key)
            except (ConfigError, ValueError):
                self.error(f"cannot read the position '{where}' on pipe '{pid}'", id, key)
                x = 0.5 * L
            if not -1e-9 <= x <= L * (1 + 1e-9):
                self.error(f"{x * 1e3:.0f} mm is outside pipe '{pid}' ({L * 1e3:.0f} mm long)", id, key)
            return Place("pipe", pid, x=min(max(x, 0.0), L))
        head, _, s = text.partition(":")
        pid, _, port = head.partition(".")
        if pid not in self.parts:
            hint = difflib.get_close_matches(pid, list(self.parts), 1)
            self.error(f"there is no part named '{pid}'" + (f"; did you mean '{hint[0]}'?" if hint else ""), id, key)
            return Place("free")
        ports = {p.id for p in self.parts[pid].type.ports}
        if port not in ports:
            if not port and key == "link":
                return Place("port", pid, "")  # the part as a whole, for sensors
            if not port and len(ports) == 1:
                port = next(iter(ports))
            else:
                self.error(f"{self.parts[pid].type.title} '{pid}' has no port '{port}' (it has {', '.join(sorted(ports))})", id, key)
                return Place("free")
        try:
            at = float(s) if s else 0.5
        except ValueError:
            at = 0.5
        return Place("port", pid, port, s=at)

    def port(self, place: Place):
        return next(p for p in self.parts[place.id].type.ports if p.id == place.port)

    def _check_profile(self, p: PipeDef):
        t = p.v["profile"]
        if t:
            xs = [r[0] for r in t]
            if len(t) < 2 or any(b <= a for a, b in zip(xs, xs[1:])) or min(r[1] for r in t) <= 0:
                self.error("Shape along the pipe: positions must increase and diameters be positive", p.id, "profile")
                p.v["profile"] = None
            elif xs[0] != 0:
                p.v["profile"] = [[x - xs[0], d] for x, d in t]

    def _check_ports(self):
        """Connections of the right kind, and no port used twice that takes only one."""
        used = {}
        for id, p in self.pipes.items():
            for end, q in (("from", p.a), ("to", p.b)):
                if q.kind == "port":
                    if self.port(q).kind != "gas":
                        self.error(f"a pipe cannot end at '{q.id}.{q.port}', which is no gas port", id, end)
                        q.kind = "free"
                        continue
                    used.setdefault(q.key, []).append(id)
        good = []
        for a, b in self.links:
            ka, kb = ("place" if q.kind != "port" else self.port(q).kind if q.port else "part" for q in (a, b))
            if ka == "place" and kb == "place":
                self.error(f"a link cannot join two pipes ('{a.id}' and '{b.id}'); use a junction", a.id)
                continue
            if kb == "mount" and ka != "mount" or ka in ("place", "part") or (ka == "signal" and kb == "signal" and self.port(a).io == "in"):
                a, b, ka, kb = b, a, kb, ka
            ok = ((ka == kb == "gas") or (ka == kb == "shaft") or (ka == "gas" and kb == "place") or (ka == "mount" and kb != "signal")
                  or (ka == kb == "signal" and self.port(a).io == "out" and self.port(b).io == "in"))
            if not ok:
                self.error(f"'{a.id}.{a.port}' ({ka}) does not fit '{b.id}{'.' + b.port if b.port else ''}' ({kb})", a.id, a.port)
                continue
            if ka == kb == "signal" and (a.port == "valves") != (b.port == "cam"):
                self.error(f"'{a.id}.{a.port}' does not fit '{b.id}.{b.port}': only a camshaft moves valves, and it moves nothing else", a.id, a.port)
                continue
            if a.key == b.key:
                self.error(f"'{a.id}' is linked to itself", a.id, a.port)
                continue
            good.append((a, b))
            for q in (a, b):
                if q.kind == "port":
                    used.setdefault(q.key, []).append("a link")
        self.links = good
        for (id, port), who in used.items():
            if not port:  # a sensor on a part as a whole
                continue
            q = next(p for p in self.parts[id].type.ports if p.id == port)
            if len(who) > 1 and not q.many and q.kind == "signal" and q.io == "in":
                self.error(f"'{id}.{port}' receives {len(who)} signals; it can follow only one", id, port)
        self.used = used

    @property
    def errors(self):
        return [i for i in self.issues if i.level == "error"]
