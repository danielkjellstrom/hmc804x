"""Command-line entry point."""

from __future__ import annotations

import argparse
import os
import sys
import time

from . import __version__
from .errors import HMCError
from .supply import HMC804x

ENV_VAR = "HMC804X_RESOURCE"


def _connect(args: argparse.Namespace) -> HMC804x:
    resource = "SIM" if args.sim else args.resource
    if not resource:
        raise SystemExit(f"Give -r <resource> or set {ENV_VAR}")
    return HMC804x.connect(resource, baud_rate=args.baud, backend=args.backend)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="hmc804x", description="R&S HMC804x power supply control")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("-r", "--resource", default=os.environ.get(ENV_VAR), help="IP, COMx, VISA string or SIM")
    p.add_argument("--sim", action="store_true", help="Use the simulator")
    p.add_argument("--baud", type=int, default=9600, help="Baud rate for the USB virtual COM port")
    p.add_argument("--backend", default=None, help="VISA backend, e.g. @py for pyvisa-py")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("idn", help="Print identity")
    s = sub.add_parser("set", help="Set voltage/current of a channel")
    s.add_argument("-c", "--channel", type=int, required=True)
    s.add_argument("-v", "--voltage", type=float)
    s.add_argument("-i", "--current", type=float)
    s.add_argument("--on", action="store_true", help="Enable the channel and master output")
    s.add_argument("--off", action="store_true", help="Disable the channel")
    s = sub.add_parser("measure", help="Measure all channels")
    s.add_argument("-n", "--count", type=int, default=1)
    sub.add_parser("off", help="All outputs off")
    s = sub.add_parser("sim-server", help="Run the simulator as a TCP server")
    s.add_argument("--port", type=int, default=5025)
    args = p.parse_args(argv)

    if args.cmd == "sim-server":
        from .sim import SimServer

        srv = SimServer(port=args.port).start()
        print(f"Simulated HMC8043 on 127.0.0.1:{srv.port} (Ctrl+C to stop)")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            srv.stop()
        return 0
    try:
        with _connect(args) as psu:
            if args.cmd == "idn":
                i = psu.idn
                print(f"{i.manufacturer} {i.model} serial {i.serial} firmware {i.firmware}")
            elif args.cmd == "set":
                ch = psu.channel(args.channel)
                if args.voltage is not None:
                    ch.voltage = args.voltage
                if args.current is not None:
                    ch.current = args.current
                if args.on:
                    ch.on()
                if args.off:
                    ch.off()
                print(f"CH{ch.n}: {ch.voltage:g} V, {ch.current:g} A, output {'on' if ch.output else 'off'}")
            elif args.cmd == "measure":
                for k in range(args.count):
                    if k:
                        time.sleep(1)
                    for ch in psu.channels:
                        m = ch.measure()
                        print(f"CH{ch.n}: {m.voltage:8.4f} V {m.current:8.5f} A {m.power:8.4f} W")
            elif args.cmd == "off":
                psu.all_off()
                print("All outputs off")
    except HMCError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
