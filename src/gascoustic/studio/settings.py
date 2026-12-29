"""Address any setting of a description by its path, change it, and write the change back.

A path names the way through the file: ``engine.bore``, ``exhaust.headers.primary.length``,
``parts.cyl1.bore``. List entries go by number or by their id (``exhaust.system[2].muffler.shell``,
``pipes.bore6.length``), and ``*`` stands for anything (``parts.iv*.opens``). Nothing in here knows what
an engine is, so it works for every kind of description.
"""
from __future__ import annotations

import copy
import difflib
import json
import re
from fnmatch import fnmatchcase

import yaml

from ..config import _Loader
from ..units import _NUM, ConfigError

_PLAIN = re.compile(r"^[A-Za-z0-9.+\-][A-Za-z0-9 .+\-/%°²³_^]*$")


# --- paths -----------------------------------------------------------------------------------------
def split_path(path: str) -> list:
    """"a.b[2].c" -> ["a", "b", 2, "c"]."""
    out = []
    for piece in str(path).split("."):
        m = re.match(r"^([^\[\]]*)((?:\[[^\]]+\])*)$", piece)
        if not m or (not m.group(1) and not m.group(2)):
            raise ConfigError(f"'{path}' is not a valid setting name; write it like engine.bore or exhaust.system[0].pipe.length")
        if m.group(1):
            out.append(int(m.group(1)) if m.group(1).isdigit() else m.group(1))
        out += [int(k) if k.isdigit() else k for k in re.findall(r"\[([^\]]+)\]", m.group(2))]
    return out


def join_path(keys) -> str:
    s = ""
    for k in keys:
        s += f"[{k}]" if isinstance(k, int) else f".{k}" if s else str(k)
    return s


def _steps(node, key):
    """All (keys to follow, child) pairs that one segment of a path can mean at this node."""
    if isinstance(node, dict):
        if key in node:
            return [((key,), node[key])]
        if isinstance(key, int) and str(key) in node:
            return [((str(key),), node[str(key)])]
        if isinstance(key, str) and any(c in key for c in "*?"):
            return [((k,), v) for k, v in node.items() if fnmatchcase(str(k), key)]
        return []
    if isinstance(node, list):
        if isinstance(key, int):
            return [((key,), node[key])] if 0 <= key < len(node) else []
        out = []
        for i, item in enumerate(node):
            if not isinstance(item, dict):
                if key == "*":
                    out.append(((i,), item))
            elif "id" in item and fnmatchcase(str(item["id"]), key):
                out.append(((i,), item))
            elif key == "*":
                out.append(((i,), item))
            elif len(item) == 1 and fnmatchcase(str(next(iter(item))), key):
                k = next(iter(item))  # entries such as "- muffler: {...}" go by their kind
                out.append(((i, k), item[k]))
        return out
    return []


def find(raw, path) -> list[tuple]:
    """Every place in the description that a path matches."""
    spots = [((), raw)]
    for key in split_path(path):
        spots = [(at + more, child) for at, node in spots for more, child in _steps(node, key)]
    return [at for at, _ in spots]


def get(raw, path, default=None):
    """Value of a setting (the first match), or the default."""
    keys = path if isinstance(path, tuple) else next(iter(find(raw, path)), None)
    if keys is None:
        return default
    for k in keys:
        raw = raw[k]
    return raw


def put(raw, path, value) -> list[tuple]:
    """Change a setting in place, at every match. A setting that is not written down yet is added if
    the block it belongs to exists. Returns the places that were changed."""
    spots = find(raw, path)
    if not spots:
        *head, last = split_path(path)
        if any(c in str(last) for c in "*?"):
            raise ConfigError(f"nothing in the description matches '{path}'" + hint(raw, path))
        parents = find(raw, join_path(head)) if head else [()]
        parents = [p for p in parents if isinstance(get(raw, p), dict)]
        if not parents:  # create one missing block, for example engine.combustion
            if len(head) >= 1 and not any(c in join_path(head) for c in "*?["):
                up = get(raw, join_path(head[:-1])) if len(head) > 1 else raw
                if isinstance(up, dict) and head[-1] not in up:
                    up[head[-1]] = {}
                    parents = [tuple(head)]
            if not parents:
                raise ConfigError(f"the description has no place for '{path}'" + hint(raw, path))
        spots = [p + (last,) for p in parents]
    for at in spots:
        node = raw
        for k in at[:-1]:
            node = node[k]
        node[at[-1]] = copy.deepcopy(value)
    return spots


def changed(raw, overrides) -> dict:
    """A copy of the description with settings replaced."""
    out = copy.deepcopy(raw)
    for path, value in (overrides or {}).items():
        put(out, path, value)
    return out


def hint(raw, path) -> str:
    names = [n["path"] for n in numbers(raw)]
    near = difflib.get_close_matches(str(path), names, 1, 0.6)
    return f". Did you mean '{near[0]}'?" if near else ""


# --- amounts -----------------------------------------------------------------------------------------
def amount(value):
    """(number, unit text) of "86 mm", 86 or "86"; None for anything else."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value), ""
    m = _NUM.match(str(value)) if isinstance(value, str) else None
    if not m or len(m.group(2)) > 12 or re.search(r"[0-9,:;]", m.group(2).replace("m2", "").replace("m3", "").replace("m4", "")):
        return None
    return float(m.group(1)), m.group(2)


def written(number, unit=""):
    """The way a number goes into a description: a bare number, or text with its unit."""
    x = float(f"{number:.7g}")
    return f"{x:.7g} {unit}" if unit else (int(x) if x == int(x) and abs(x) < 1e9 else x)


def scaled(value, factor):
    """Multiply a setting: amounts, lists of amounts, or an =expression."""
    if isinstance(value, list):
        return [scaled(v, factor) for v in value]
    if isinstance(value, str) and value.strip().startswith("="):
        return f"=({value.strip()[1:]})*{factor:.9g}"
    a = amount(value)
    if a is None:
        raise ConfigError(f"cannot scale '{value}': it is not a number")
    return written(a[0] * factor, a[1])


def numbers(raw) -> list[dict]:
    """Every number in a description: [{path, value, number, unit}, ...], for lists to choose from."""
    out = []
    skip = {"name", "description", "at", "via", "path", "position", "label", "id", "format"}

    def walk(node, keys):
        if isinstance(node, dict):
            for k, v in node.items():
                if k not in skip:
                    walk(v, keys + (k,))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                name = v["id"] if isinstance(v, dict) and "id" in v and re.match(r"^[A-Za-z_]\w*$", str(v["id"])) else i
                walk(v, keys + (name,))
        else:
            a = amount(node)
            if a is not None:
                out.append({"path": join_path(keys), "value": node, "number": a[0], "unit": a[1]})

    walk({k: v for k, v in raw.items() if k not in ("notes", "score", "strokes", "automation", "links")}, ())
    return out


# --- writing changes back into the text ------------------------------------------------------------------
def scalar_text(v) -> str:
    """YAML for a value on one line."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return f"{v:.10g}"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {scalar_text(x)}" for k, x in v.items()) + "}"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(scalar_text(x) for x in v) + "]"
    s = str(v)
    return s if _PLAIN.match(s) and s.lower() not in ("true", "false", "null", "yes", "no", "on", "off") and not s.endswith(" ") else json.dumps(s, ensure_ascii=False)


def _node(root, keys):
    """(node, parent mapping, key) of the YAML syntax tree at a concrete place."""
    node = root
    for k in keys:
        if isinstance(node, yaml.MappingNode):
            node = next((v for q, v in node.value if q.value == str(k)), None)
        elif isinstance(node, yaml.SequenceNode) and isinstance(k, int) and k < len(node.value):
            node = node.value[k]
        else:
            node = None
        if node is None:
            return None
    return node


def _edit(text, keys, value):
    root = yaml.compose(text, Loader=_Loader)
    node = _node(root, keys)
    if node is not None:
        a, b = node.start_mark.index, node.end_mark.index
        if not isinstance(node, yaml.ScalarNode) and not node.flow_style:
            raise ValueError("a block of several lines")
        return text[:a] + scalar_text(value) + text[b:]
    for cut in range(len(keys) - 1, -1, -1):  # the deepest block that exists takes the new entry
        parent = _node(root, keys[:cut]) if cut else root
        if parent is None:
            continue
        if not isinstance(parent, yaml.MappingNode):
            raise ValueError("no block to add to")
        for k in reversed(keys[cut + 1:]):
            value = {k: value}
        entry = f"{keys[cut]}: {scalar_text(value)}"
        if parent.flow_style:
            b = parent.end_mark.index - 1
            return text[:b].rstrip() + (", " if parent.value else "") + entry + text[b:]
        first = parent.value[0][0].start_mark
        return text[: first.index] + entry + "\n" + " " * first.column + text[first.index:]
    raise ValueError("no such place")


def patched(text: str, overrides) -> str:
    """Change settings in the text of a description and leave everything else, comments included,
    the way it was written. Falls back to a freshly written file if a change cannot be made in place."""
    raw = yaml.load(text, Loader=_Loader)
    want = copy.deepcopy(raw)
    out = text
    try:
        for path, value in (overrides or {}).items():
            for at in put(want, path, value):
                out = _edit(out, at, value)
        if yaml.load(out, Loader=_Loader) == yaml.load(dump(want), Loader=_Loader):
            return out
    except (ValueError, yaml.YAMLError):
        pass
    return dump(changed(raw, overrides))


def dump(raw) -> str:
    return yaml.safe_dump(raw, sort_keys=False, allow_unicode=True, width=140, default_flow_style=None)
