"""Writes docs/PARTS.md from the parts library."""
from pathlib import Path

from gascoustic.parts.library import reference

Path(__file__).parents[1].joinpath("docs", "PARTS.md").write_text(reference(), encoding="utf-8")
