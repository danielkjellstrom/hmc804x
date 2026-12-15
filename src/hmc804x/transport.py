"""I/O transports.

SocketTransport talks raw SCPI on TCP port 5025 (no VISA needed). VisaTransport handles
any VISA resource: USBTMC, the USB virtual COM port (ASRL / COMn) and LAN.
SimTransport talks to the built-in simulator.
"""

from __future__ import annotations

import abc
import re
import socket
import time
from typing import TYPE_CHECKING, Any

from . import errors

if TYPE_CHECKING:  # pragma: no cover
    from .sim import SimulatedHMC804x

DEFAULT_TIMEOUT_S = 5.0
SOCKET_PORT = 5025
DEFAULT_BAUD = 9600


class Transport(abc.ABC):
    interface: str = "?"
    resource: str = ""

    @abc.abstractmethod
    def write(self, command: str) -> None: ...

    @abc.abstractmethod
    def read(self) -> str: ...

    def query(self, command: str) -> str:
        self.write(command)
        return self.read()

    @property
    @abc.abstractmethod
    def timeout(self) -> float: ...

    @timeout.setter
    @abc.abstractmethod
    def timeout(self, seconds: float) -> None: ...

    @abc.abstractmethod
    def close(self) -> None: ...

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.interface} {self.resource!r}>"


class SocketTransport(Transport):
    interface = "SOCKET"

    def __init__(self, host: str, port: int = SOCKET_PORT, timeout: float = DEFAULT_TIMEOUT_S) -> None:
        self.resource = f"{host}:{port}"
        self._buf = bytearray()
        try:
            self._sock = socket.create_connection((host, port), timeout=timeout)
        except OSError as exc:
            raise errors.ConnectionError(f"Could not connect to {host}:{port}: {exc}") from exc
        self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._timeout = timeout

    @property
    def timeout(self) -> float:
        return self._timeout

    @timeout.setter
    def timeout(self, seconds: float) -> None:
        self._timeout = seconds

    def write(self, command: str) -> None:
        try:
            self._sock.sendall(command.encode("ascii") + b"\n")
        except OSError as exc:
            raise errors.ConnectionError(f"Send failed on {self.resource}: {exc}") from exc

    def read(self) -> str:
        deadline = time.monotonic() + self._timeout
        while b"\n" not in self._buf:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise errors.TimeoutError(f"Timeout reading from {self.resource}")
            self._sock.settimeout(remaining)
            try:
                chunk = self._sock.recv(4096)
            except TimeoutError as exc:
                raise errors.TimeoutError(f"Timeout reading from {self.resource}") from exc
            except OSError as exc:
                raise errors.ConnectionError(f"Receive failed on {self.resource}: {exc}") from exc
            if not chunk:
                raise errors.ConnectionError(f"{self.resource} closed the connection")
            self._buf += chunk
        line, _, rest = bytes(self._buf).partition(b"\n")
        self._buf = bytearray(rest)
        return line.decode("ascii", "replace").strip()

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass


def _interface_from_resource(resource: str) -> str:
    r = resource.upper()
    if r.startswith("USB"):
        return "USB"
    if r.startswith("ASRL"):
        return "SERIAL"
    if r.startswith("TCPIP"):
        return "SOCKET" if r.endswith("::SOCKET") else ("HISLIP" if "HISLIP" in r else "VXI11")
    return "VISA"


class VisaTransport(Transport):
    """PyVISA transport. ``baud_rate`` is used for the USB virtual COM port (ASRL)."""

    def __init__(
        self,
        resource: str,
        timeout: float = DEFAULT_TIMEOUT_S,
        backend: str | None = None,
        baud_rate: int = DEFAULT_BAUD,
    ) -> None:
        try:
            import pyvisa
        except ImportError as exc:  # pragma: no cover
            raise errors.ConnectionError("pyvisa is not installed; install it, or connect by IP address.") from exc
        self._pyvisa = pyvisa
        self._inst: Any = None
        self.resource = resource
        self.interface = _interface_from_resource(resource)
        try:
            rm = pyvisa.ResourceManager(backend) if backend else pyvisa.ResourceManager()
            self._inst = rm.open_resource(resource)
        except Exception as exc:  # pyvisa raises many types
            msg = f"Could not open {resource!r}: {exc}"
            if "LIBRARY_NFOUND" in str(exc):
                msg += "\nNo working VISA library was found; connect by IP address instead."
            raise errors.ConnectionError(msg) from exc
        self._inst.read_termination = "\n"
        self._inst.write_termination = "\n"
        if self.interface == "SERIAL":
            self._inst.baud_rate = baud_rate
        self.timeout = timeout

    @property
    def timeout(self) -> float:
        return float(self._inst.timeout) / 1000.0

    @timeout.setter
    def timeout(self, seconds: float) -> None:
        self._inst.timeout = int(seconds * 1000)

    def _wrap(self, exc: Exception, what: str) -> errors.HMCError:
        if "TMO" in str(getattr(exc, "abbreviation", "")):
            return errors.TimeoutError(f"Timeout during {what} on {self.resource}")
        return errors.ConnectionError(f"I/O error during {what} on {self.resource}: {exc}")

    def write(self, command: str) -> None:
        try:
            self._inst.write(command)
        except Exception as exc:
            raise self._wrap(exc, f"write {command!r}") from exc

    def read(self) -> str:
        try:
            return str(self._inst.read()).strip()
        except Exception as exc:
            raise self._wrap(exc, "read") from exc

    def close(self) -> None:
        try:
            self._inst.close()
        except Exception:
            pass


class SimTransport(Transport):
    interface = "SIM"

    def __init__(self, instrument: SimulatedHMC804x | None = None, timeout: float = DEFAULT_TIMEOUT_S) -> None:
        from .sim import SimulatedHMC804x

        self.instrument = instrument or SimulatedHMC804x()
        self.resource = "SIM"
        self._timeout = timeout
        self._out: list[str] = []

    @property
    def timeout(self) -> float:
        return self._timeout

    @timeout.setter
    def timeout(self, seconds: float) -> None:
        self._timeout = seconds

    def write(self, command: str) -> None:
        answer = self.instrument.process(command)
        if answer is not None:
            self._out.append(answer)

    def read(self) -> str:
        if not self._out:
            raise errors.TimeoutError("Simulator has no response queued")
        return self._out.pop(0)

    def close(self) -> None:
        self._out.clear()


_HOST_RE = re.compile(r"^(?P<host>\[[0-9A-Fa-f:]+\]|[A-Za-z0-9._-]+)(?::(?P<port>\d+))?$")
_COM_RE = re.compile(r"^COM(\d+)$", re.IGNORECASE)


def open_transport(
    resource: str, timeout: float = DEFAULT_TIMEOUT_S, backend: str | None = None, baud_rate: int = DEFAULT_BAUD
) -> Transport:
    """Open ``"SIM"``, ``"192.168.1.20"`` / ``"host:5025"``, ``"COM3"`` or any VISA string."""
    r = resource.strip()
    if r.upper() == "SIM":
        return SimTransport(timeout=timeout)
    m = _COM_RE.match(r)
    if m:  # pyvisa-py + pyserial by default: a COM port needs no vendor VISA
        return VisaTransport(f"ASRL{m.group(1)}::INSTR", timeout=timeout, backend=backend or "@py", baud_rate=baud_rate)
    if "::" in r:
        return VisaTransport(r, timeout=timeout, backend=backend, baud_rate=baud_rate)
    m = _HOST_RE.match(r)
    if m:
        return SocketTransport(m.group("host").strip("[]"), int(m.group("port") or SOCKET_PORT), timeout=timeout)
    raise errors.ValidationError(f"Do not know how to open {resource!r}")
