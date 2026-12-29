"""Load a YAML description (or a named preset) into a ready-to-build project.

A file describes a model made of parts, an engine in short form (which is unfolded into parts), or a
2D field. See docs/CONFIG.md for the full reference.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

import yaml

from .net.network import Network
from .units import ConfigError, Spec, parse


class _Loader(yaml.SafeLoader):
    """YAML 1.1 turns NO, yes, on... into booleans, which would eat nitric oxide. Keep them text."""


_Loader.yaml_implicit_resolvers = {
    k: [(t, r) for t, r in v if t != "tag:yaml.org,2002:bool"] for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()}
_Loader.add_implicit_resolver("tag:yaml.org,2002:bool", __import__("re").compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))


@dataclass
class Project:
    name: str
    description: str
    kind: str  # "engine", "network" or "field"
    raw: dict
    net: Network | None = None
    automation: list = field(default_factory=list)
    notes: dict = field(default_factory=dict)  # playable notes: name -> {control: value}
    settings: dict = field(default_factory=dict)
    field2d: dict | None = None
    built: object = None  # parts.build.Built

    def microphones(self, sources):
        from .parts.project import microphones

        return microphones(self.built, sources)


def preset_names():
    root = resources.files("gascoustic").joinpath("presets")
    return sorted(p.name[:-5] for p in root.iterdir() if p.name.endswith(".yaml"))


def read_text(source) -> tuple[str, str]:
    """Text of a config given a path or a preset name."""
    p = Path(str(source))
    if p.suffix in (".yaml", ".yml") or p.exists():
        if not p.exists():
            raise ConfigError(f"file not found: {p}")
        return p.read_text(encoding="utf-8"), p.stem
    if str(source) in preset_names():
        return resources.files("gascoustic").joinpath("presets", f"{source}.yaml").read_text(encoding="utf-8"), str(source)
    import difflib

    hint = difflib.get_close_matches(str(source), preset_names(), 1)
    raise ConfigError(f"'{source}' is neither a file nor a preset." + (f" Did you mean '{hint[0]}'?" if hint else "")
                      + f" Presets: {', '.join(preset_names())}")


def load(source) -> Project:
    text, stem = read_text(source)
    return parse_text(text, stem)


def parse_text(text: str, stem="untitled") -> Project:
    try:
        data = yaml.load(text, Loader=_Loader)
    except yaml.YAMLError as e:
        raise ConfigError(f"the file is not valid YAML: {e}") from None
    if not isinstance(data, dict):
        raise ConfigError("the file must contain a mapping of settings")
    return build_project(data, stem)


def replace_block(text: str, key: str, lines: list[str]) -> str:
    """Swap one top-level list of a description for new entries, leaving everything else, comments
    included, as the user wrote it."""
    src = text.rstrip("\n").split("\n")
    a = next((i for i, ln in enumerate(src) if ln.startswith(f"{key}:")), None)
    new = [f"{key}:"] + [f"  - {ln}" for ln in lines] if lines else [f"{key}: []"]
    if a is None:
        return "\n".join(src + new) + "\n"
    b = a + 1
    while b < len(src) and (not src[b].strip() or src[b][0] in " \t-#"):
        b += 1
    while b > a + 1 and (not src[b - 1].strip() or src[b - 1].startswith("#")):
        b -= 1  # a comment or blank line in front of the next block belongs to that block
    return "\n".join(src[:a] + new + src[b:]) + "\n"


def probe_line(p: dict) -> str:
    """A pipe or node probe the way it is written in a description."""
    import json

    where = f"pipe: {json.dumps(p['pipe'])}, x: {p['x'] * 1e3:.1f} mm" if p.get("pipe") else f"node: {json.dumps(p['node'])}"
    return f"{{id: {json.dumps(p['id'])}, {where}, quantity: {p['kind']}, label: {json.dumps(p['label'], ensure_ascii=False)}}}"


def build_project(data: dict, stem="untitled", strict=True) -> Project:
    """strict: problems of a model are raised; otherwise they stay in project.built.model.issues."""
    s = Spec(data)
    name, desc = str(s.raw("name", stem)), str(s.raw("description", "")).strip()
    kind = next((k for k in ("field", "engine", "parts", "pipes") if k in data), None)
    if kind is None and not {"name", "description"} & set(data):
        raise ConfigError("the file describes neither parts, an engine nor a field")
    settings = s.sub("simulation")
    opts = {
        "sim_rate": settings.get("rate", "frequency", 48000.0, 4000, 2e6),
        "cfl": settings.get("cfl", "number", 0.92, 0.05, 1.0),
        "seed": int(settings.get("seed", "number", 1)),
        "loss_modes": int(settings.get("loss_modes", "number", 0)) or None,
        "flow_noise": settings.get("flow_noise", "number", 1.0, 0),
        "engine_noise": settings.get("engine_noise", "number", 1.0, 0),
        "shell_noise": settings.get("shell_noise", "number", 1.0, 0),
        "mixing": settings.flag("turbulent_mixing", True),
        "duration": settings.get("duration", "time", 0.0),
        "warmup": settings.get("warmup", "time", -1.0),
        "tolerance": settings.get("tolerance", "number", 0.0, 0, 0.2),
    }
    settings.done()
    if kind == "field":
        for k in ("field", "probes", "strokes", "ambient", "gas"):
            s.raw(k)
        s.done()
        return Project(name, desc, "field", data, settings=opts, field2d=data)
    if "nodes" in data or "holes" in data:
        raise ConfigError("this file uses the old form with nodes and holes; describe it with parts (see docs/CONFIG.md)")
    if kind == "engine":
        from .parts.expand import expand

        opts["tolerance"] = Spec(data.get("engine"), "engine").get("tolerance", "number", 0.015, 0, 0.2)
        data = expand(data)
    from .net.network import LOSS_MODES
    from .parts.project import compile_model, find_control

    built = compile_model(data, opts["tolerance"], opts["seed"])
    if strict and built.model.errors:
        e = built.model.errors
        raise ConfigError("; ".join(f"{i.id + ': ' if i.id else ''}{i.text}" for i in e[:4]) + (f" (and {len(e) - 4} more)" if len(e) > 4 else ""))
    net = built.net
    if opts["loss_modes"]:
        if opts["loss_modes"] not in LOSS_MODES:
            raise ConfigError("simulation.loss_modes must be 4, 6 or 8")
        net.loss_modes = opts["loss_modes"]
    net.mixing, net.flow_noise = opts["mixing"], opts["flow_noise"]
    auto, notes = [], {}
    if not built.model.errors:
        auto = parse_automation(data.get("automation") or [], net)
        for k, v in (data.get("notes") or {}).items():
            notes[str(k)] = {}
            for c, x in v.items():
                full = find_control(net, str(c))
                if full is None:
                    raise ConfigError(f"notes.{k}: there is no control named '{c}' (controls: {', '.join(net.controls)})")
                notes[str(k)][full] = parse(x, "number", f"notes.{k}.{c}")
        for i, item in enumerate(data.get("score") or []):
            if not isinstance(item, (list, tuple)) or len(item) != 2 or (item[0] is not None and str(item[0]) not in notes):
                raise ConfigError(f"score[{i}]: expected [note, seconds] with a note from notes, got {item!r}")
    return Project(name, desc, "engine" if built.engine else "network", data, net, auto, notes, opts, built=built)


def parse_automation(items, net):
    """Timed control moves: [{at: 1 s, control: throttle, value: 1, over: 0.2 s}, ...]."""
    from .net import layout as L

    from .parts.project import find_control

    known = set(net.controls) | (set(L.ENGINE_CONTROLS) if net.cylinders else set())
    out = []
    for i, body in enumerate(items or []):
        a = Spec(body, f"automation[{i}]")
        c = str(a.raw("control"))
        c = c if c in known else find_control(net, c) or c
        if c not in known:
            raise ConfigError(f"automation[{i}]: unknown control '{c}' (controls: {', '.join(sorted(known))})")
        out.append((a.get("at", "time", 0.0, 0), c, a.get("value", "number"), a.get("over", "time", 0.0, 0)))
        a.done()
    return sorted(out)
