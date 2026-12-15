"""Print identity and channel states.

python 01_identify.py -r 192.168.10.3
python 01_identify.py -r COM5
python 01_identify.py --sim
"""

import argparse

from hmc804x import HMC804x

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("-r", "--resource")
p.add_argument("--sim", action="store_true")
p.add_argument("--outdir", default=".")
args = p.parse_args()

with HMC804x.connect("SIM" if args.sim else args.resource) as psu:
    print(psu.idn)
    for ch in psu.channels:
        print(f"CH{ch.n}: set {ch.voltage:g} V / {ch.current:g} A, output {'on' if ch.output else 'off'}")
