"""Driver for Rohde & Schwarz HMC8041 / HMC8042 / HMC8043 power supplies.

Commands follow the R&S HMC804x SCPI Programmers Manual (version 02). The supply works
on the selected channel, so every channel operation selects its channel first.
"""

from __future__ import annotations

import logging
import math
import re
import threading
from collections import deque
from dataclasses import dataclass
from typing import Any

from . import errors
from .transport import DEFAULT_BAUD, DEFAULT_TIMEOUT_S, Transport, open_transport

log = logging.getLogger("hmc804x")

V_MAX = 32.05
# model -> (channels, max current per channel in A)
MODELS = {"HMC8041": (1, 10.0), "HMC8042": (2, 5.0), "HMC8043": (3, 3.0)}


@dataclass(frozen=True)
class Identity:
    manufacturer: str
    model: str
    serial: str
    hardware: str
    firmware: str

    @classmethod
    def parse(cls, idn: str) -> Identity:
        parts = [p.strip() for p in idn.split(",")] + [""] * 5
        return cls(*parts[:5])


@dataclass(frozen=True)
class Measurement:
    voltage: float
    current: float
    power: float


def _num(value: Any, name: str) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError) as exc:
        raise errors.ValidationError(f"{name}: expected a number, got {value!r}") from exc
    if not math.isfinite(v):
        raise errors.ValidationError(f"{name}: {value!r} is not finite")
    return v


def _fmt(v: float) -> str:
    return f"{v:.6G}"


def _bool(text: str) -> bool:
    t = text.strip().upper()
    if t in ("1", "ON"):
        return True
    if t in ("0", "OFF"):
        return False
    raise errors.HMCError(f"Expected a boolean, got {text!r}")


def _float(text: str) -> float:
    try:
        return float(text.strip())
    except ValueError as exc:
        raise errors.HMCError(f"Expected a number, got {text!r}") from exc


class Channel:
    """One output. Get it with ``psu.channel(1)``."""

    def __init__(self, psu: HMC804x, n: int) -> None:
        self._psu = psu
        self.n = n

    def _w(self, cmd: str) -> None:
        with self._psu.lock:
            self._psu.select(self.n)
            self._psu.write(cmd)

    def _q(self, cmd: str) -> str:
        with self._psu.lock:
            self._psu.select(self.n)
            return self._psu.query(cmd)

    # setpoints
    @property
    def voltage(self) -> float:
        """Voltage setpoint in V."""
        return _float(self._q("VOLTage?"))

    @voltage.setter
    def voltage(self, value: float) -> None:
        v = _num(value, "voltage")
        if not 0 <= v <= V_MAX:
            raise errors.ValidationError(f"voltage must be 0..{V_MAX} V")
        self._w(f"VOLTage {_fmt(v)}")

    @property
    def current(self) -> float:
        """Current limit setpoint in A."""
        return _float(self._q("CURRent?"))

    @current.setter
    def current(self, value: float) -> None:
        i = _num(value, "current")
        if not 0 < i <= self._psu.max_current:
            raise errors.ValidationError(f"current must be > 0 and <= {self._psu.max_current} A")
        self._w(f"CURRent {_fmt(i)}")

    def set(self, voltage: float, current: float) -> None:
        """Set voltage and current limit."""
        self.voltage = voltage
        self.current = current

    # output
    @property
    def output(self) -> bool:
        """Channel output enabled. The master output must also be on for power to flow."""
        return _bool(self._q("OUTPut:CHANnel?"))

    @output.setter
    def output(self, on: bool) -> None:
        self._w(f"OUTPut:CHANnel {'ON' if on else 'OFF'}")

    def on(self) -> None:
        """Enable this channel and the master output."""
        self.output = True
        self._psu.master = True

    def off(self) -> None:
        self.output = False

    # measurements
    def measure_voltage(self) -> float:
        return _float(self._q("MEASure:VOLTage?"))

    def measure_current(self) -> float:
        return _float(self._q("MEASure:CURRent?"))

    def measure_power(self) -> float:
        return _float(self._q("MEASure:POWer?"))

    def measure(self) -> Measurement:
        return Measurement(self.measure_voltage(), self.measure_current(), self.measure_power())

    # protection
    def set_ovp(self, level: float | None) -> None:
        """Over-voltage protection at ``level`` V, or None to turn it off."""
        if level is None:
            self._w("VOLTage:PROTection:STATe OFF")
            return
        v = _num(level, "OVP level")
        if v < 0:
            raise errors.ValidationError("OVP level must be >= 0 V")
        self._w(f"VOLTage:PROTection:LEVel {_fmt(v)}")
        self._w("VOLTage:PROTection:STATe ON")

    @property
    def ovp_tripped(self) -> bool:
        return _bool(self._q("VOLTage:PROTection:TRIPped?"))

    def clear_ovp(self) -> None:
        self._w("VOLTage:PROTection:CLEar")

    def set_fuse(self, enabled: bool, delay_ms: float | None = None) -> None:
        """Electronic fuse: the channel switches off when it reaches its current limit."""
        if delay_ms is not None:
            d = _num(delay_ms, "fuse delay")
            if d < 0:
                raise errors.ValidationError("fuse delay must be >= 0 ms")
            self._w(f"FUSE:DELay {_fmt(d)}")
        self._w(f"FUSE:STATe {'ON' if enabled else 'OFF'}")

    @property
    def fuse_tripped(self) -> bool:
        return _bool(self._q("FUSE:TRIPed?"))

    def __repr__(self) -> str:
        return f"<Channel {self.n}>"


class HMC804x:
    """R&S HMC8041/8042/8043.

    ::

        with HMC804x.connect("192.168.1.20") as psu:
            ch = psu.channel(1)
            ch.set(voltage=5.0, current=1.2)
            ch.on()
            print(ch.measure())
    """

    def __init__(self, transport: Transport, check_errors: bool = True, init: bool = True) -> None:
        self.transport = transport
        self.check_errors = check_errors
        self.lock = threading.RLock()
        self.history: deque[str] = deque(maxlen=500)
        self._selected: int | None = None
        self._idn: Identity | None = None
        self._channels: dict[int, Channel] = {}
        if init:
            self.initialize()

    @classmethod
    def connect(
        cls,
        resource: str,
        timeout: float = DEFAULT_TIMEOUT_S,
        backend: str | None = None,
        baud_rate: int = DEFAULT_BAUD,
        **kwargs: Any,
    ) -> HMC804x:
        """Connect by IP (``"192.168.1.20"``), VISA string (``"USB0::0x0AAD::...::INSTR"``),
        COM port (``"COM5"``, USB virtual COM port) or ``"SIM"``."""
        transport = open_transport(resource, timeout=timeout, backend=backend, baud_rate=baud_rate)
        try:
            return cls(transport, **kwargs)
        except Exception:
            transport.close()
            raise

    def initialize(self) -> None:
        self.write("*CLS", check=False)
        self.read_errors()
        idn = self.idn
        if idn.model.upper() not in MODELS:
            log.warning("Connected device is not an HMC804x: %s", idn)

    def close(self) -> None:
        self.transport.close()

    def __enter__(self) -> HMC804x:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __repr__(self) -> str:
        model = self._idn.model if self._idn else "?"
        return f"<HMC804x {model} via {self.transport.interface} {self.transport.resource!r}>"

    # raw I/O
    def write(self, command: str, check: bool | None = None) -> None:
        with self.lock:
            log.debug("-> %s", command)
            self.history.append(command)
            self.transport.write(command)
            if self.check_errors if check is None else check:
                errs = self.read_errors()
                if errs:
                    raise errors.InstrumentError(errs, command)

    def query(self, command: str) -> str:
        with self.lock:
            log.debug("-> %s", command)
            self.history.append(command)
            answer = self.transport.query(command)
            log.debug("<- %s", answer)
            return answer

    def read_errors(self, max_entries: int = 30) -> list[tuple[int, str]]:
        out: list[tuple[int, str]] = []
        with self.lock:
            for _ in range(max_entries):
                text = self.transport.query("SYSTem:ERRor?")
                m = re.match(r'^\s*([+-]?\d+)\s*,?\s*"?(.*?)"?\s*$', text)
                if not m:
                    out.append((-1, text))
                    break
                code = int(m.group(1))
                if code == 0:
                    break
                out.append((code, m.group(2)))
        return out

    def wait_opc(self) -> None:
        self.query("*OPC?")

    # identity
    @property
    def idn(self) -> Identity:
        if self._idn is None:
            self._idn = Identity.parse(self.query("*IDN?"))
        return self._idn

    @property
    def n_channels(self) -> int:
        return MODELS.get(self.idn.model.upper(), (3, 3.0))[0]

    @property
    def max_current(self) -> float:
        return MODELS.get(self.idn.model.upper(), (3, 3.0))[1]

    # channels
    def channel(self, n: int) -> Channel:
        if not 1 <= n <= self.n_channels:
            raise errors.ValidationError(f"{self.idn.model} has channels 1..{self.n_channels}")
        if n not in self._channels:
            self._channels[n] = Channel(self, n)
        return self._channels[n]

    @property
    def channels(self) -> list[Channel]:
        return [self.channel(i) for i in range(1, self.n_channels + 1)]

    def select(self, n: int) -> None:
        """Select channel ``n`` for the following commands (always sent, in case the
        selection was changed elsewhere)."""
        if not 1 <= n <= self.n_channels:
            raise errors.ValidationError(f"{self.idn.model} has channels 1..{self.n_channels}")
        self.write(f"INSTrument:NSELect {n}")
        self._selected = n

    @property
    def master(self) -> bool:
        """Master output switch."""
        return _bool(self.query("OUTPut:MASTer?"))

    @master.setter
    def master(self, on: bool) -> None:
        self.write(f"OUTPut:MASTer {'ON' if on else 'OFF'}")

    def all_off(self) -> None:
        """Master output off and every channel disabled."""
        with self.lock:
            self.master = False
            for ch in self.channels:
                ch.output = False

    def reset(self) -> None:
        """``*RST``: defined default state (outputs off)."""
        self.write("*RST", check=False)
        self.wait_opc()
        self._selected = None

    def remote(self) -> None:
        """Remote state; the front panel is locked until :meth:`local`."""
        self.write("SYSTem:REMote")

    def local(self) -> None:
        self.write("SYSTem:LOCal")
