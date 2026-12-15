"""Simulated HMC8043 for tests and dry runs.

Each output drives a resistive load (``loads`` in ohms, default 10). Output voltage and
current follow constant-voltage / constant-current behaviour.
"""

from __future__ import annotations

import re
import socketserver
import threading
from dataclasses import dataclass, field


def _rx(pattern: str) -> re.Pattern[str]:
    """``INSTrument:NSELect`` -> regex accepting short or long form; ``[...]`` is optional."""

    def node(n: str) -> str:
        m = re.match(r"^(\*?[A-Z]+)([a-z]*)$", n)
        assert m, n
        return re.escape(m.group(1)) + (f"(?:{m.group(2).upper()})?" if m.group(2) else "")

    tokens = [(t.startswith("["), t.strip("[]").lstrip(":")) for t in re.findall(r"\[:?[^\]]+\]|[^:\[]+", pattern)]
    out = ""
    for i, (optional, name) in enumerate(tokens):
        if i == 0:
            out += f"(?:{node(name)}:)?" if optional else node(name)
            continue
        sep = "" if (i == 1 and tokens[0][0]) else ":"  # an optional first node carries its own colon
        piece = sep + node(name)
        out += f"(?:{piece})?" if optional else piece
    return re.compile("^:?" + out + "$", re.IGNORECASE)


@dataclass
class _Ch:
    voltage: float = 0.0
    current: float = 0.1
    output: bool = False
    ovp_on: bool = False
    ovp_level: float = 33.0
    ovp_tripped: bool = False
    fuse_on: bool = False
    fuse_delay: float = 0.0
    fuse_tripped: bool = False


@dataclass
class SimulatedHMC804x:
    model: str = "HMC8043"
    n_channels: int = 3
    loads: dict[int, float] = field(default_factory=lambda: {1: 10.0, 2: 10.0, 3: 10.0})
    log: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.ch = {i: _Ch() for i in range(1, self.n_channels + 1)}
        self.selected = 1
        self.master = False
        self.errors: list[tuple[int, str]] = []
        self.remote = False
        self._table: list[tuple[re.Pattern[str], str]] = [
            (_rx(p), name)
            for p, name in [
                ("*IDN", "idn"),
                ("*RST", "rst"),
                ("*CLS", "cls"),
                ("*OPC", "opc"),
                ("SYSTem:ERRor[:NEXT]", "syserr"),
                ("SYSTem:REMote", "remote"),
                ("SYSTem:LOCal", "local"),
                ("SYSTem:RWLock", "remote"),
                ("SYSTem:VERSion", "version"),
                ("INSTrument:NSELect", "nsel"),
                ("INSTrument[:SELect]", "sel"),
                ("[SOURce]:VOLTage:PROTection[:STATe]", "ovp_state"),
                ("[SOURce]:VOLTage:PROTection:LEVel", "ovp_level"),
                ("[SOURce]:VOLTage:PROTection:TRIPped", "ovp_tripped"),
                ("[SOURce]:VOLTage:PROTection:CLEar", "ovp_clear"),
                ("[SOURce]:VOLTage[:LEVel][:IMMediate][:AMPLitude]", "volt"),
                ("[SOURce]:CURRent[:LEVel][:IMMediate][:AMPLitude]", "curr"),
                ("APPLy", "apply"),
                ("OUTPut:CHANnel[:STATe]", "out_ch"),
                ("OUTPut:MASTer[:STATe]", "out_master"),
                ("OUTPut[:STATe]", "out_state"),
                ("MEASure[:SCALar][:VOLTage][:DC]", "meas_v"),
                ("MEASure[:SCALar]:CURRent[:DC]", "meas_i"),
                ("MEASure[:SCALar]:POWer", "meas_p"),
                ("FUSE[:STATe]", "fuse_state"),
                ("FUSE:DELay", "fuse_delay"),
                ("FUSE:TRIPed", "fuse_tripped"),
            ]
        ]

    # model
    def _out(self, n: int) -> tuple[float, float]:
        c = self.ch[n]
        if not (c.output and self.master) or c.fuse_tripped or c.ovp_tripped:
            return 0.0, 0.0
        r = self.loads.get(n, float("inf"))
        i = c.voltage / r if r > 0 else c.current
        if i > c.current:  # constant current
            if c.fuse_on:
                c.fuse_tripped = True
                c.output = False
                return 0.0, 0.0
            return c.current * r, c.current
        return c.voltage, i

    def _push_error(self, code: int, msg: str) -> None:
        self.errors.append((code, msg))

    # entry point
    def process(self, command: str) -> str | None:
        self.log.append(command)
        parts = command.strip().split(None, 1)
        if not parts:
            return None
        header, arg = parts[0], (parts[1].strip() if len(parts) > 1 else "")
        query = header.endswith("?")
        h = header.rstrip("?")
        for rx, name in self._table:
            if rx.match(h):
                try:
                    result: str | None = getattr(self, "_" + name)(arg, query)
                    return result
                except (ValueError, IndexError, KeyError):
                    self._push_error(-224, "Illegal parameter value")
                    return None
        self._push_error(-113, "Undefined header")
        return None

    @staticmethod
    def _onoff(arg: str) -> bool:
        a = arg.upper()
        if a in ("ON", "1"):
            return True
        if a in ("OFF", "0"):
            return False
        raise ValueError(arg)

    def _idn(self, arg: str, q: bool) -> str:
        return f"Rohde&Schwarz,{self.model},SIM0000001,HW50020001,SW02.000"

    def _rst(self, arg: str, q: bool) -> None:
        self.__post_init__()
        return None

    def _cls(self, arg: str, q: bool) -> None:
        self.errors.clear()
        return None

    def _opc(self, arg: str, q: bool) -> str | None:
        return "1" if q else None

    def _syserr(self, arg: str, q: bool) -> str:
        if not self.errors:
            return '0,"No error"'
        code, msg = self.errors.pop(0)
        return f'{code},"{msg}"'

    def _version(self, arg: str, q: bool) -> str:
        return "SW02.000"

    def _remote(self, arg: str, q: bool) -> None:
        self.remote = True
        return None

    def _local(self, arg: str, q: bool) -> None:
        self.remote = False
        return None

    def _nsel(self, arg: str, q: bool) -> str | None:
        if q:
            return str(self.selected)
        n = int(arg)
        if n not in self.ch:
            raise ValueError(arg)
        self.selected = n
        return None

    def _sel(self, arg: str, q: bool) -> str | None:
        if q:
            return f"OUTP{self.selected}"
        m = re.match(r"^OUT(?:P(?:UT)?)?(\d)$", arg.upper())
        if not m or int(m.group(1)) not in self.ch:
            raise ValueError(arg)
        self.selected = int(m.group(1))
        return None

    def _volt(self, arg: str, q: bool) -> str | None:
        c = self.ch[self.selected]
        if q:
            return f"{c.voltage:.3f}"
        v = float(arg)
        if not 0 <= v <= 32.05:
            self._push_error(-222, "Data out of range")
            return None
        c.voltage = v
        if c.ovp_on and v > c.ovp_level:
            c.ovp_tripped = True
        return None

    def _curr(self, arg: str, q: bool) -> str | None:
        c = self.ch[self.selected]
        if q:
            return f"{c.current:.4f}"
        i = float(arg)
        if not 0 < i <= 3.0:
            self._push_error(-222, "Data out of range")
            return None
        c.current = i
        return None

    def _apply(self, arg: str, q: bool) -> str | None:
        c = self.ch[self.selected]
        if q:
            return f"{c.voltage:.3f}, {c.current:.4f}"
        f = [x.strip() for x in arg.split(",")]
        self._volt(f[0], False)
        if len(f) > 1:
            self._curr(f[1], False)
        return None

    def _out_ch(self, arg: str, q: bool) -> str | None:
        c = self.ch[self.selected]
        if q:
            return "1" if c.output else "0"
        c.output = self._onoff(arg)
        return None

    def _out_master(self, arg: str, q: bool) -> str | None:
        if q:
            return "1" if self.master else "0"
        self.master = self._onoff(arg)
        return None

    def _out_state(self, arg: str, q: bool) -> str | None:
        c = self.ch[self.selected]
        if q:
            return "1" if (c.output and self.master) else "0"
        on = self._onoff(arg)
        c.output = on
        self.master = on or self.master
        return None

    def _meas_v(self, arg: str, q: bool) -> str:
        return f"{self._out(self.selected)[0]:.4f}"

    def _meas_i(self, arg: str, q: bool) -> str:
        return f"{self._out(self.selected)[1]:.5f}"

    def _meas_p(self, arg: str, q: bool) -> str:
        v, i = self._out(self.selected)
        return f"{v * i:.4f}"

    def _ovp_state(self, arg: str, q: bool) -> str | None:
        c = self.ch[self.selected]
        if q:
            return "1" if c.ovp_on else "0"
        c.ovp_on = self._onoff(arg)
        return None

    def _ovp_level(self, arg: str, q: bool) -> str | None:
        c = self.ch[self.selected]
        if q:
            return f"{c.ovp_level:.3f}"
        c.ovp_level = float(arg)
        return None

    def _ovp_tripped(self, arg: str, q: bool) -> str:
        return "1" if self.ch[self.selected].ovp_tripped else "0"

    def _ovp_clear(self, arg: str, q: bool) -> None:
        self.ch[self.selected].ovp_tripped = False
        return None

    def _fuse_state(self, arg: str, q: bool) -> str | None:
        c = self.ch[self.selected]
        if q:
            return "1" if c.fuse_on else "0"
        c.fuse_on = self._onoff(arg)
        if not c.fuse_on:
            c.fuse_tripped = False
        return None

    def _fuse_delay(self, arg: str, q: bool) -> str | None:
        c = self.ch[self.selected]
        if q:
            return f"{c.fuse_delay:g}"
        c.fuse_delay = float(arg)
        return None

    def _fuse_tripped(self, arg: str, q: bool) -> str:
        return "1" if self.ch[self.selected].fuse_tripped else "0"


class SimServer(socketserver.ThreadingTCPServer):
    """The simulator on a TCP port, line-based like the supply's port 5025."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, host: str = "127.0.0.1", port: int = 5025, instrument: SimulatedHMC804x | None = None) -> None:
        super().__init__((host, port), _Handler)
        self.instrument = instrument or SimulatedHMC804x()
        self.lock = threading.Lock()
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    def start(self) -> SimServer:
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._thread is not None:
            self.shutdown()
            self._thread.join(timeout=5)
            self._thread = None
        self.server_close()


class _Handler(socketserver.StreamRequestHandler):
    server: SimServer

    def handle(self) -> None:
        for raw in self.rfile:
            line = raw.decode("ascii", "replace").strip()
            if not line:
                continue
            with self.server.lock:
                answer = self.server.instrument.process(line)
            if answer is not None:
                self.wfile.write(answer.encode("ascii") + b"\n")
