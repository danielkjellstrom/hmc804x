from __future__ import annotations

import pytest

from hmc804x import HMC804x, InstrumentError, ValidationError
from hmc804x.sim import SimulatedHMC804x

from .conftest import Recorder


def test_identity(psu: HMC804x) -> None:
    assert psu.idn.manufacturer == "Rohde&Schwarz"
    assert psu.idn.model == "HMC8043"
    assert psu.n_channels == 3
    assert psu.max_current == 3.0


def test_init_clears_status() -> None:
    rec = Recorder()
    HMC804x(rec)
    assert rec.sent[:2] == ["*CLS", "SYSTem:ERRor?"]


def test_set_sends_select_first(psu: HMC804x, rec: Recorder) -> None:
    psu.channel(2).set(5.0, 1.2)
    assert rec.writes == ["INSTrument:NSELect 2", "VOLTage 5", "INSTrument:NSELect 2", "CURRent 1.2"]


def test_roundtrip(psu: HMC804x) -> None:
    ch = psu.channel(3)
    ch.voltage = 4.75
    ch.current = 0.5
    assert ch.voltage == pytest.approx(4.75)
    assert ch.current == pytest.approx(0.5)


def test_on_off(psu: HMC804x, rec: Recorder) -> None:
    ch = psu.channel(1)
    ch.on()
    assert rec.writes[-3:] == ["INSTrument:NSELect 1", "OUTPut:CHANnel ON", "OUTPut:MASTer ON"]
    assert ch.output and psu.master
    psu.all_off()
    assert not psu.master and not ch.output


def test_measure_cv_and_cc(sim: SimulatedHMC804x, psu: HMC804x) -> None:
    sim.loads[1] = 10.0
    ch = psu.channel(1)
    ch.set(5.0, 1.0)
    ch.on()
    m = ch.measure()
    assert (m.voltage, m.current) == (pytest.approx(5.0), pytest.approx(0.5))
    ch.current = 0.2  # constant current: 0.2 A into 10 ohm = 2 V
    assert ch.measure_voltage() == pytest.approx(2.0)
    assert ch.measure_power() == pytest.approx(0.4)


def test_output_off_measures_zero(psu: HMC804x) -> None:
    ch = psu.channel(1)
    ch.set(5.0, 1.0)
    assert ch.measure_voltage() == 0.0


def test_fuse_trips(sim: SimulatedHMC804x, psu: HMC804x) -> None:
    sim.loads[1] = 1.0
    ch = psu.channel(1)
    ch.set(5.0, 0.5)
    ch.set_fuse(True, delay_ms=10)
    ch.on()
    assert ch.measure_current() == 0.0
    assert ch.fuse_tripped
    assert not ch.output


def test_ovp(psu: HMC804x, rec: Recorder) -> None:
    ch = psu.channel(1)
    ch.set_ovp(6.0)
    assert rec.writes[-3:] == ["VOLTage:PROTection:LEVel 6", "INSTrument:NSELect 1", "VOLTage:PROTection:STATe ON"]
    ch.voltage = 7.0
    assert ch.ovp_tripped
    ch.clear_ovp()
    assert not ch.ovp_tripped
    ch.set_ovp(None)


@pytest.mark.parametrize(
    "action",
    [
        lambda p: p.channel(0),
        lambda p: p.channel(4),
        lambda p: setattr(p.channel(1), "voltage", 33),
        lambda p: setattr(p.channel(1), "voltage", -1),
        lambda p: setattr(p.channel(1), "voltage", "x"),
        lambda p: setattr(p.channel(1), "voltage", float("nan")),
        lambda p: setattr(p.channel(1), "current", 3.5),
        lambda p: setattr(p.channel(1), "current", 0),
        lambda p: p.channel(1).set_fuse(True, delay_ms=-1),
    ],
)
def test_rejected_locally(psu: HMC804x, rec: Recorder, action) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValidationError):
        action(psu)
    assert [c for c in rec.writes if not c.startswith("INSTrument")] == []


def test_instrument_error(psu: HMC804x) -> None:
    with pytest.raises(InstrumentError, match="-113"):
        psu.write("BOGUS 1")
    assert psu.read_errors() == []


def test_hmc8041_has_one_channel() -> None:
    p = HMC804x(Recorder(SimulatedHMC804x(model="HMC8041", n_channels=1)))
    assert p.n_channels == 1 and p.max_current == 10.0
    with pytest.raises(ValidationError):
        p.channel(2)


def test_reset_and_remote(psu: HMC804x, sim: SimulatedHMC804x) -> None:
    psu.channel(1).voltage = 3
    psu.reset()
    assert psu.channel(1).voltage == 0
    psu.remote()
    assert sim.remote
    psu.local()
    assert not sim.remote


def test_long_and_short_forms(sim: SimulatedHMC804x) -> None:
    assert sim.process("INST:NSEL 2") is None
    assert sim.process("INSTRUMENT:NSELECT?") == "2"
    sim.process("SOUR:VOLT:LEV:IMM:AMPL 3.3")
    assert sim.process("VOLT?") == "3.300"
    sim.process("APPL 5,0.5")
    assert sim.process("APPLy?") == "5.000, 0.5000"
    assert sim.process("MEAS:SCAL:VOLT:DC?") == "0.0000"
