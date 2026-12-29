"""Loaded before all tests: the program limits the threads of the linear-algebra library when it is
imported, and that only works before NumPy is loaded."""
import gascoustic  # noqa: F401
