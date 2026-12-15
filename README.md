# hmc804x

Python driver for Rohde & Schwarz HMC8041 / HMC8042 / HMC8043 power supplies, over LAN or USB. Includes a simulator for running scripts and tests without hardware.

```python
from hmc804x import HMC804x

with HMC804x.connect("192.168.10.3") as psu:
    ch = psu.channel(1)
    ch.set(voltage=5.0, current=1.2)
    ch.on()
    print(ch.measure())      # Measurement(voltage=..., current=..., power=...)
    ch.off()
```

## Install

```
pip install -r requirements.txt
```

For development: `pip install -r requirements-dev.txt`.

## Connecting

| Interface | resource |
|---|---|
| LAN (raw socket, port 5025, no VISA needed) | `192.168.10.3` |
| USB, TMC mode | `USB0::0x0AAD::...::INSTR` (needs a VISA, e.g. Keysight IO Libraries or NI-VISA) |
| USB, virtual COM port mode | `COM5` (pass `baud_rate=` to match the supply's setting) |
| Simulator | `SIM` |

The USB mode (TMC or VCP) is selected in the supply's interface menu.

## Overview

- `psu.channel(n)`: `voltage`, `current` (setpoints), `set(v, i)`, `on()` / `off()`, `output`, `measure()`, `measure_voltage()`, `measure_current()`, `measure_power()`
- Protection: `set_ovp(level)`, `ovp_tripped`, `clear_ovp()`, `set_fuse(enabled, delay_ms)`, `fuse_tripped`
- `psu.master`, `psu.all_off()`, `psu.reset()`, `psu.remote()` / `psu.local()`
- `psu.write()` / `psu.query()` for anything else

Every channel command selects its channel first (`INSTrument:NSELect`), because the supply acts on the selected channel. After each write the error queue is read, and an `InstrumentError` is raised if the supply rejected the command.

CLI: `hmc804x -r 192.168.10.3 idn`, `hmc804x -r ... set -c 1 -v 5 -i 0.5 --on`, `hmc804x -r ... measure`, `hmc804x -r ... off`.

## Tests

```
pytest                                                          # simulator only
python examples/hardware_selftest.py -r 192.168.10.3 -c 1       # against the supply, outputs stay off
python examples/hardware_selftest.py -r 192.168.10.3 -c 1 --allow-output   # also switches 1 V / 50 mA on
```

Only use `--allow-output` with nothing (or something safe) connected to that channel.
