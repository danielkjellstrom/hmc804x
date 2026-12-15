from __future__ import annotations

import socket

import pytest

from hmc804x import ConnectionError, HMC804x, TimeoutError, ValidationError
from hmc804x.sim import SimServer
from hmc804x.transport import SimTransport, SocketTransport, _interface_from_resource, open_transport


def test_socket_end_to_end(sim_server: SimServer) -> None:
    with HMC804x.connect(f"127.0.0.1:{sim_server.port}") as psu:
        assert psu.transport.interface == "SOCKET"
        ch = psu.channel(1)
        ch.set(5.0, 1.0)
        ch.on()
        assert ch.measure_current() == pytest.approx(0.5)


def test_socket_timeout(sim_server: SimServer) -> None:
    t = SocketTransport("127.0.0.1", sim_server.port, timeout=0.2)
    t.write("OUTPut:MASTer ON")
    with pytest.raises(TimeoutError):
        t.read()
    t.close()


def test_connection_refused() -> None:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    with pytest.raises(ConnectionError):
        SocketTransport("127.0.0.1", port, timeout=1)


def test_visa_socket(sim_server: SimServer) -> None:
    pytest.importorskip("pyvisa_py")
    with HMC804x.connect(f"TCPIP0::127.0.0.1::{sim_server.port}::SOCKET", backend="@py") as psu:
        assert psu.idn.model == "HMC8043"


def test_open_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    class Fake:
        def __init__(self, resource: str, **kw: object) -> None:
            seen["r"] = resource
            seen.update(kw)

    monkeypatch.setattr("hmc804x.transport.VisaTransport", Fake)
    open_transport("COM7", baud_rate=115200)
    assert seen["r"] == "ASRL7::INSTR" and seen["baud_rate"] == 115200 and seen["backend"] == "@py"
    open_transport("USB0::0x0AAD::0x0135::123::INSTR")
    assert seen["r"] == "USB0::0x0AAD::0x0135::123::INSTR"
    assert isinstance(open_transport("sim"), SimTransport)
    with pytest.raises(ValidationError):
        open_transport("not valid!")


@pytest.mark.parametrize(
    ("resource", "iface"),
    [
        ("USB0::0x0AAD::0x0135::1::INSTR", "USB"),
        ("ASRL3::INSTR", "SERIAL"),
        ("TCPIP0::1.2.3.4::5025::SOCKET", "SOCKET"),
        ("TCPIP0::1.2.3.4::inst0::INSTR", "VXI11"),
    ],
)
def test_interface(resource: str, iface: str) -> None:
    assert _interface_from_resource(resource) == iface


def test_cli(capsys: pytest.CaptureFixture[str]) -> None:
    from hmc804x.cli import main

    assert main(["--sim", "idn"]) == 0
    assert "HMC8043" in capsys.readouterr().out
    assert main(["--sim", "set", "-c", "1", "-v", "5", "-i", "0.5", "--on"]) == 0
    assert "CH1: 5 V, 0.5 A, output on" in capsys.readouterr().out
    assert main(["--sim", "measure"]) == 0
    assert main(["--sim", "set", "-c", "1", "-v", "40"]) == 2
