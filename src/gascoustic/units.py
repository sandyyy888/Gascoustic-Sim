"""Quantities with units ("86 mm", "1.2 bar", "90 degC") and a dictionary reader that catches typos."""
from __future__ import annotations

import difflib
import re

_G = 101325.0
UNITS = {
    "length": {"m": 1, "mm": 1e-3, "cm": 1e-2, "um": 1e-6, "in": 0.0254, '"': 0.0254, "ft": 0.3048},
    "area": {"m2": 1, "cm2": 1e-4, "mm2": 1e-6, "in2": 6.4516e-4, "ft2": 0.09290304},
    "volume": {"m3": 1, "l": 1e-3, "dl": 1e-4, "ml": 1e-6, "cc": 1e-6, "cm3": 1e-6, "cuin": 1.6387064e-5, "ci": 1.6387064e-5},
    "pressure": {"pa": 1, "hpa": 100, "kpa": 1e3, "mpa": 1e6, "bar": 1e5, "mbar": 100, "psi": 6894.757,
                 "atm": _G, "torr": 133.322, "mmhg": 133.322, "inhg": 3386.39,
                 "barg": (1e5, _G), "psig": (6894.757, _G), "kpag": (1e3, _G)},
    "temperature": {"k": 1, "c": (1, 273.15), "degc": (1, 273.15), "°c": (1, 273.15),
                    "f": (5 / 9, 255.372222), "degf": (5 / 9, 255.372222), "°f": (5 / 9, 255.372222)},
    "speed": {"m/s": 1, "km/h": 1 / 3.6, "kph": 1 / 3.6, "mph": 0.44704},
    "angle": {"deg": 1, "°": 1, "rad": 57.29577951308232},
    "time": {"s": 1, "ms": 1e-3, "us": 1e-6, "min": 60},
    "frequency": {"hz": 1, "khz": 1e3},
    "rpm": {"rpm": 1, "1/min": 1},
    "torque": {"nm": 1, "n.m": 1, "lbft": 1.3558179, "lb-ft": 1.3558179},
    "inertia": {"kgm2": 1, "kg.m2": 1, "kg m2": 1, "gcm2": 1e-7, "g.cm2": 1e-7, "kgmm2": 1e-6},
    "mass": {"kg": 1, "g": 1e-3, "lb": 0.45359237},
    "force": {"n": 1, "kn": 1e3, "lbf": 4.4482216},
    "stiffness": {"n/m": 1, "n/mm": 1e3, "kn/m": 1e3, "kn/mm": 1e6, "lbf/in": 175.12684},
    "power": {"w": 1, "kw": 1e3, "ps": 735.49875, "hp": 745.69987, "bhp": 745.69987},
    "flow": {"kg/s": 1, "g/s": 1e-3, "kg/h": 1 / 3600, "lb/min": 0.0075598728},
    "conductance": {"w/k": 1},
    "resistivity": {"pa.s/m2": 1, "rayl/m": 1, "n.s/m4": 1},
    "number": {"%": 0.01},
}
_NUM = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(.*?)\s*$")


class ConfigError(ValueError):
    """A problem in a configuration file, phrased for the person who wrote it."""


def parse(value, dim="number", where="value"):
    """Convert "86 mm" (or a bare number, taken as SI; angles in degrees) to a float."""
    if isinstance(value, bool):
        raise ConfigError(f"{where}: expected a {dim}, got {value}")
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        raise ConfigError(f"{where}: expected a {dim}, got {value!r}")
    m = _NUM.match(value)
    if not m:
        raise ConfigError(f"{where}: cannot read '{value}' as a {dim}")
    x, u = float(m.group(1)), m.group(2).lower().replace("²", "2").replace("³", "3").replace("^", "")
    if not u:
        return x
    table = UNITS[dim]
    if u not in table:
        raise ConfigError(f"{where}: unknown {dim} unit '{m.group(2)}' (use {', '.join(sorted(table))})")
    f = table[u]
    return x * f[0] + f[1] if isinstance(f, tuple) else x * f


class Spec:
    """Wraps a config dictionary; remembers which keys were read so leftovers can be reported."""

    def __init__(self, data, where=""):
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise ConfigError(f"{where or 'config'}: expected a block of settings, got {data!r}")
        self.d, self.where, self.used = data, where, set()

    def _at(self, key):
        return f"{self.where}.{key}" if self.where else str(key)

    def _missing(self, key):
        near = difflib.get_close_matches(str(key), [str(k) for k in self.d if k not in self.used], 1, 0.6)
        return ConfigError(f"{self._at(key)} is required" + (f" (is '{near[0]}' a typo for it?)" if near else ""))

    def has(self, key):
        return self.d.get(key) is not None

    def raw(self, key, default=None):
        self.used.add(key)
        v = self.d.get(key)
        return default if v is None else v

    def get(self, key, dim="number", default=None, lo=None, hi=None):
        v = self.raw(key)
        if v is None:
            if default is None:
                raise self._missing(key)
            return default
        x = parse(v, dim, self._at(key))
        if (lo is not None and x < lo) or (hi is not None and x > hi):
            raise ConfigError(f"{self._at(key)} = {v} is outside the allowed range "
                              f"[{'' if lo is None else lo} .. {'' if hi is None else hi}] ({dim}, SI units)")
        return x

    def positive(self, key, dim="number", default=None):
        x = self.get(key, dim, default)
        if x <= 0:
            raise ConfigError(f"{self._at(key)} must be positive")
        return x

    def length(self, key, default=None):
        return self.positive(key, "length", default)

    def list(self, key, dim="number", n=None, default=None):
        """One value or a list; a single value is repeated n times."""
        v = self.raw(key)
        if v is None:
            if default is None:
                raise self._missing(key)
            v = list(default) * n if n and len(default) == 1 else default
        if not isinstance(v, (list, tuple)):
            v = [v] * (n or 1)
        if n is not None and len(v) != n:
            raise ConfigError(f"{self._at(key)} needs {n} values, got {len(v)}")
        return [parse(x, dim, f"{self._at(key)}[{i}]") for i, x in enumerate(v)]

    def choice(self, key, options, default=None):
        v = self.raw(key, default)
        if v not in options:
            hint = difflib.get_close_matches(str(v), [str(o) for o in options], 1)
            raise ConfigError(f"{self._at(key)}: '{v}' is not one of {', '.join(map(str, options))}"
                              + (f". Did you mean '{hint[0]}'?" if hint else ""))
        return v

    def flag(self, key, default=False):
        v = self.raw(key, default)
        if isinstance(v, str) and v.lower() in ("yes", "on", "true", "no", "off", "false"):
            v = v.lower() in ("yes", "on", "true")
        if not isinstance(v, bool):
            raise ConfigError(f"{self._at(key)} must be true or false")
        return v

    def sub(self, key, default=None):
        return Spec(self.raw(key, default if default is not None else {}), self._at(key))

    def done(self):
        """Complain about keys nobody asked for: almost always a typo."""
        extra = [k for k in self.d if k not in self.used]
        if extra:
            k = extra[0]
            hint = difflib.get_close_matches(str(k), [str(u) for u in self.used], 1)
            raise ConfigError(f"unknown setting '{self._at(k)}'" + (f". Did you mean '{hint[0]}'?" if hint else
                              f". Known here: {', '.join(sorted(map(str, self.used)))}"))
