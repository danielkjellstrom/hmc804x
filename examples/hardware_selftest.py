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
args = p.parse_args()
tests = Path(__file__).resolve().parent.parent / "tests" / "hardware"
argv = [str(tests), "-v", "-m", "hardware", f"--resource={args.resource}", f"--channel={args.channel}"]
if args.allow_output:
    argv.append("--allow-output")
sys.exit(pytest.main(argv))
