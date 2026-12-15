"""Hardware tests. Outputs stay off unless --allow-output is given (nothing connected!).

pytest -m hardware --resource 192.168.10.3 --channel 1
"""

from __future__ import annotations

import time

import pytest

from hmc804x import HMC804x

pytestmark = pytest.mark.hardware


@pytest.fixture
def ch(hw_psu: HMC804x, request: pytest.FixtureRequest):  # type: ignore[no-untyped-def]
    c = hw_psu.channel(request.config.getoption("--channel"))
    before = (c.voltage, c.current, c.output)
    yield c
    c.output = False
    c.set(before[0], before[1])
    assert hw_psu.read_errors() == []


def test_identity(hw_psu: HMC804x) -> None:
    assert hw_psu.idn.model.upper().startswith("HMC804")


def test_setpoints_roundtrip(ch) -> None:  # type: ignore[no-untyped-def]
    ch.output = False
    ch.set(1.234, 0.123)
    assert ch.voltage == pytest.approx(1.234, abs=0.002)
    assert ch.current == pytest.approx(0.123, abs=0.001)


def test_measure_with_output_off(ch) -> None:  # type: ignore[no-untyped-def]
    ch.output = False
    assert abs(ch.measure_voltage()) < 0.1


def test_output_on(ch, request: pytest.FixtureRequest) -> None:  # type: ignore[no-untyped-def]
    if not request.config.getoption("--allow-output"):
        pytest.skip("needs --allow-output (switches the output on)")
    ch.set(1.0, 0.05)
    ch.on()
    time.sleep(0.5)
    assert ch.measure_voltage() == pytest.approx(1.0, abs=0.05)
    ch.off()


def test_bad_command(hw_psu: HMC804x) -> None:
    from hmc804x import InstrumentError

    with pytest.raises(InstrumentError):
        hw_psu.write("VOLTage:BOGUS 1")
