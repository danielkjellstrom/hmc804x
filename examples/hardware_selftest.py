"""Run tests/hardware against a supply. Outputs stay off unless --allow-output.

python hardware_selftest.py -r 192.168.10.3 -c 1
"""

import argparse
import sys
from pathlib import Path

import pytest

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("-r", "--resource", required=True)
p.add_argument("-c", "--channel", type=int, default=1)
p.add_argument("--allow-output", action="store_true")
p.add_argument("--baud", type=int, default=9600, help="Baud rate when using a COM port")
p.add_argument("--backend", default=None, help="VISA backend, e.g. @py")
args = p.parse_args()
tests = Path(__file__).resolve().parent.parent / "tests" / "hardware"
argv = [str(tests), "-v", "-m", "hardware", f"--resource={args.resource}", f"--channel={args.channel}"]
argv.append(f"--baud={args.baud}")
if args.backend:
    argv.append(f"--backend={args.backend}")
if args.allow_output:
    argv.append("--allow-output")
sys.exit(pytest.main(argv))
