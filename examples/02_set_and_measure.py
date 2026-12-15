"""Set a channel, switch it on, read back voltage/current/power, switch off.

Careful: this switches the output on. Check what is connected first.
"""

import argparse
import time

from hmc804x import HMC804x

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("-r", "--resource")
p.add_argument("--sim", action="store_true")
p.add_argument("-c", "--channel", type=int, default=1)
p.add_argument("-v", "--voltage", type=float, default=5.0)
p.add_argument("-i", "--current", type=float, default=0.5)
p.add_argument("--outdir", default=".")
args = p.parse_args()

with HMC804x.connect("SIM" if args.sim else args.resource) as psu:
    ch = psu.channel(args.channel)
    ch.set(args.voltage, args.current)
    ch.on()
    try:
        for _ in range(3):
            m = ch.measure()
            print(f"{m.voltage:.4f} V  {m.current:.5f} A  {m.power:.4f} W")
            time.sleep(0.5)
    finally:
        ch.off()
