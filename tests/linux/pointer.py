#!/usr/bin/env python3
"""
A pointer for the Linux test VM's desktop, at exact screen pixels: a uinput device with absolute
X/Y and a left button (what QEMU's USB tablet is, which libinput takes as an absolute pointer).
QEMU's own monitor can only send relative motion, which Plasma accelerates. Run as root
(linux-vm.sh root); the screen is 1440x900 (tests/linux/README.md).

  pointer.py STEP...   move:X,Y  down  up  click:X,Y  drag:X1,Y1,X2,Y2  wait:MS
"""

import fcntl
import os
import struct
import sys
import time

W, H = 1440, 900
EV_SYN, EV_KEY, EV_ABS = 0x00, 0x01, 0x03
BTN_LEFT, ABS_X, ABS_Y = 0x110, 0x00, 0x01
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_ABSBIT = 0x40045564, 0x40045565, 0x40045567
UI_DEV_CREATE, UI_DEV_DESTROY = 0x5501, 0x5502


class Pointer:
    def __init__(self):
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        for ev in (EV_SYN, EV_KEY, EV_ABS):
            fcntl.ioctl(self.fd, UI_SET_EVBIT, ev)
        fcntl.ioctl(self.fd, UI_SET_KEYBIT, BTN_LEFT)
        fcntl.ioctl(self.fd, UI_SET_ABSBIT, ABS_X)
        fcntl.ioctl(self.fd, UI_SET_ABSBIT, ABS_Y)
        absmax, absmin = [0] * 64, [0] * 64
        absmax[ABS_X], absmax[ABS_Y] = W - 1, H - 1
        # struct uinput_user_dev: name[80], input_id (4 x u16), ff_effects_max, absmax/min/fuzz/flat[64]
        dev = struct.pack("80sHHHHi", b"alttabsucks-test-pointer", 0x03, 0x1234, 0x5678, 1, 0)
        dev += struct.pack("64i", *absmax) + struct.pack("64i", *absmin) + bytes(64 * 4 * 2)
        os.write(self.fd, dev)
        fcntl.ioctl(self.fd, UI_DEV_CREATE)
        time.sleep(1.0)  # for libinput to pick the new device up

    def _emit(self, *events):
        data = b"".join(struct.pack("llHHi", 0, 0, t, c, v) for t, c, v in events)
        os.write(self.fd, data + struct.pack("llHHi", 0, 0, EV_SYN, 0, 0))

    def move(self, x, y):
        self._emit((EV_ABS, ABS_X, int(x)), (EV_ABS, ABS_Y, int(y)))
        time.sleep(0.03)

    def button(self, down):
        self._emit((EV_KEY, BTN_LEFT, 1 if down else 0))
        time.sleep(0.05)

    def close(self):
        time.sleep(0.3)
        fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        os.close(self.fd)


def main(steps):
    p = Pointer()
    try:
        for step in steps:
            name, _, arg = step.partition(":")
            n = [int(v) for v in arg.split(",")] if arg else []
            if name == "move":
                p.move(*n)
            elif name == "down":
                p.button(True)
            elif name == "up":
                p.button(False)
            elif name == "click":
                p.move(*n), time.sleep(0.15), p.button(True), p.button(False)
            elif name == "drag":
                x1, y1, x2, y2 = n
                p.move(x1, y1), time.sleep(0.2), p.button(True), time.sleep(0.15)
                for i in range(1, 21):
                    p.move(x1 + (x2 - x1) * i / 20, y1 + (y2 - y1) * i / 20)
                time.sleep(0.15), p.button(False)
            elif name == "wait":
                time.sleep(n[0] / 1000)
            else:
                raise SystemExit(f"unknown step {step!r}")
    finally:
        p.close()


if __name__ == "__main__":
    main(sys.argv[1:])
