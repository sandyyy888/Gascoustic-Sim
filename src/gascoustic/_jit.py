"""Numba set-up shared by all compiled kernels.

Numba caches machine code per source file, but does not notice when a function that was inlined
from *another* file has changed. All kernels are therefore cached in a folder named after a hash of
every kernel source, so editing any of them recompiles everything that depends on it.
"""
import hashlib
import os
import shutil
import sys
from pathlib import Path

import numba

HERE = Path(__file__).parent


def cache_root() -> Path:
    if os.environ.get("GASCOUSTIC_CACHE"):
        return Path(os.environ["GASCOUSTIC_CACHE"])
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "gascoustic" / "kernels"


def _select_cache():
    h = hashlib.sha256(f"{numba.__version__} {sys.version_info[:2]}".encode())
    for f in sorted([*(HERE / "net").glob("*.py"), *(HERE / "field2d").glob("*.py"), HERE / "_jit.py"]):
        h.update(f.read_bytes())
    d = cache_root() / h.hexdigest()[:16]
    try:
        fresh = not any(d.rglob("kernel.run*.nbc"))  # an interrupted first start has left a folder without the solver
        d.mkdir(parents=True, exist_ok=True)
        d.touch()
        old = sorted((p for p in d.parent.iterdir() if p.is_dir() and p != d and len(p.name) == 16),
                     key=lambda p: p.stat().st_mtime)
        for p in old[:-3]:  # keep a few previous versions, drop the rest
            shutil.rmtree(p, ignore_errors=True)
        numba.config.CACHE_DIR = str(d)
        return fresh
    except OSError:  # read-only home: fall back to Numba's own choice
        return True


FIRST_RUN = _select_cache()  # True when the kernels still have to be compiled

# "_nrt": False: the kernels never allocate memory, so Numba need not count references to the arrays of
# the model. Those atomic counts cost more than half of the time spent in small functions.
FAST = {"fastmath": True, "error_model": "numpy", "nogil": True, "cache": True, "_nrt": False}
INLINE = {"fastmath": True, "error_model": "numpy", "nogil": True, "forceinline": True, "_nrt": False}
ALLOC = {k: v for k, v in FAST.items() if k != "_nrt"}  # for kernels that do need memory of their own (2D)
ALLOC_INLINE = {k: v for k, v in INLINE.items() if k != "_nrt"}
# For checks that must see NaN. The flag has to be spelled out: Numba lets a function without it
# inherit "fastmath" from whichever caller happens to compile it first.
STRICT = {"fastmath": False, "error_model": "numpy", "nogil": True, "cache": True}
