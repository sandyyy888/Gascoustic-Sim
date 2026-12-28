"""The checks of `gascoustic validate`, one test each."""
import pytest

from gascoustic.validate import CHECKS, run_check


@pytest.mark.parametrize("name", CHECKS)
def test_against_reference(name):
    rows, _ = run_check(name)
    if not rows:
        pytest.skip("no graphics processor on this computer")
    wrong = [f"{r.what}: {r.got:.6g} instead of {r.want:.6g} {r.unit}" for r in rows if not r.ok]
    assert not wrong, "; ".join(wrong)
