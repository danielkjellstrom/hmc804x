"""Fixtures. Hardware tests need --resource (or HMC804X_RESOURCE)."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from hmc804x import HMC804x, HMCError
from hmc804x.sim import SimServer, SimulatedHMC804x
from hmc804x.transport import SimTransport


class Recorder(SimTransport):
    def __init__(self, instrument: SimulatedHMC804x | None = None) -> None:
        super().__init__(instrument)
        self.sent: list[str] = []

    def write(self, command: str) -> None:
        self.sent.append(command)
        super().write(command)

    @property
    def writes(self) -> list[str]:
        return [c for c in self.sent if "?" not in c.split()[0]]


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--resource", default=os.environ.get("HMC804X_RESOURCE"))
    parser.addoption("--channel", type=int, default=1, help="Channel used by hardware tests")
    parser.addoption("--baud", type=int, default=9600, help="Baud rate for a COM port")
    parser.addoption("--backend", default=None, help="VISA backend, e.g. @py")
    parser.addoption("--allow-output", action="store_true", help="Let hardware tests switch the output on")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--resource"):
        return
    skip = pytest.mark.skip(reason="no --resource / HMC804X_RESOURCE given")
    for item in items:
        if "hardware" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def sim() -> SimulatedHMC804x:
    return SimulatedHMC804x()


@pytest.fixture
def rec(sim: SimulatedHMC804x) -> Recorder:
    return Recorder(sim)


@pytest.fixture
def psu(rec: Recorder) -> HMC804x:
    p = HMC804x(rec)
    rec.sent.clear()
    return p


@pytest.fixture
def sim_server() -> Iterator[SimServer]:
    srv = SimServer(port=0).start()
    yield srv
    srv.stop()


@pytest.fixture(scope="session")
def hw_psu(request: pytest.FixtureRequest) -> Iterator[HMC804x]:
    resource = request.config.getoption("--resource")
    try:
        p = HMC804x.connect(
            resource, baud_rate=request.config.getoption("--baud"), backend=request.config.getoption("--backend")
        )
    except HMCError as exc:
        pytest.exit(f"Cannot connect to {resource}: {exc}", returncode=2)
    yield p
    p.close()
