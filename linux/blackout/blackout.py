#!/usr/bin/env python3
"""
Screen blackout: every monitor off now, through KWin's per-output DPMS (dpms.py). It's the idle
screen-off on command, meant for OLED panels: an OLED that's off wears nothing, and runs its own
pixel-refresh maintenance in standby.

KWin wakes every monitor on the next real key press or mouse move. Letting go of the hotkey doesn't
count: KWin only wakes on the release of a key that was pressed while the monitors were off.

  blackout.py [--desktop JSON]
      --desktop is main.js's report of the desktop, still passed by the bridge; not needed.

Earlier versions opened a chooser (per monitor: a black overlay, sleep, or left on); like the idle
screen-off, this needs no window of its own. Problems go to
$XDG_STATE_HOME/alttabsucks/blackout.log.
"""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def log_error(msg: str):
    path = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "alttabsucks" / "blackout.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def sleep_all(dpms) -> dict:
    """Every monitor off. Returns {connector: True, or why not}; problems are logged."""
    result = dpms.set(sorted(dpms.outputs), False)
    for c, r in result.items():
        if r is not True:
            log_error(f"{c}: {r}")
    return result


def main(argv) -> int:
    try:
        from dpms import Dpms
        d = Dpms()
    except Exception as e:  # noqa: BLE001 - no Wayland session, no libwayland-client
        log_error(f"couldn't reach KWin's DPMS: {e}")
        return 1
    try:
        result = sleep_all(d)
    finally:
        d.close()
    return 0 if result and all(r is True for r in result.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
