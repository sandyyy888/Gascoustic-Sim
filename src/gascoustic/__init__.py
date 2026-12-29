"""Gascoustic: first-principles gas dynamics and acoustics you can listen to."""
import os

# Several simulations run side by side, one per processor core. Threads that the linear-algebra library
# starts on top of that only get in their way (measured on 4 cores: 3 times slower alone, 27 times slower
# next to three simulations). This only works if this package is imported before NumPy.
for _name in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_name, "1")

__version__ = "0.2.0"
