"""
A virtual keyboard and mouse (/dev/uinput) for background input's brief switch: real input events,
which the compositor gives to the window in front, so apps that read raw input (games' mouse look)
see them. Plain ioctls and struct packing, no python-evdev. The session's user can open /dev/uinput
on Plasma (systemd-logind's uaccess ACL); without that, open() fails with a readable error.
"""

import fcntl
import os
import struct
import time

from bginput_logic import BUTTON_CODES, KEY_CODES

UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_RELBIT = 0x40045566
UI_DEV_SETUP = 0x405C5503
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502
EV_SYN, EV_KEY, EV_REL = 0, 1, 2
SYN_REPORT = 0
REL_X, REL_Y = 0, 1
BUS_VIRTUAL = 0x06


class UInput:
    def __init__(self, name="AltTabSucks background input"):
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        try:
            for ev in (EV_SYN, EV_KEY, EV_REL):
                fcntl.ioctl(self.fd, UI_SET_EVBIT, ev)
            for code in sorted(set(KEY_CODES.values()) | set(BUTTON_CODES.values())):
                fcntl.ioctl(self.fd, UI_SET_KEYBIT, code)
            for rel in (REL_X, REL_Y):
                fcntl.ioctl(self.fd, UI_SET_RELBIT, rel)
            # struct uinput_setup { struct input_id {u16 bustype, vendor, product, version}; char name[80]; u32 ff_effects_max; }
            setup = struct.pack("HHHH80sI", BUS_VIRTUAL, 0x1209, 0xA75C, 1, name.encode()[:79], 0)
            fcntl.ioctl(self.fd, UI_DEV_SETUP, setup)
            fcntl.ioctl(self.fd, UI_DEV_CREATE)
        except OSError:
            os.close(self.fd)
            raise
        time.sleep(0.3)  # the compositor has to pick up the new device before its events count

    def _emit(self, etype, code, value):
        os.write(self.fd, struct.pack("llHHi", 0, 0, etype, code, value))

    def _syn(self):
        self._emit(EV_SYN, SYN_REPORT, 0)

    def key(self, name: str, down: bool):
        self._emit(EV_KEY, KEY_CODES[name.lower()], 1 if down else 0)
        self._syn()

    def move(self, dx: int, dy: int):
        if dx:
            self._emit(EV_REL, REL_X, dx)
        if dy:
            self._emit(EV_REL, REL_Y, dy)
        self._syn()

    def click(self, button: str):
        code = BUTTON_CODES[button]
        self._emit(EV_KEY, code, 1)
        self._syn()
        time.sleep(0.02)
        self._emit(EV_KEY, code, 0)
        self._syn()

    def run(self, resolved):
        """Runner steps (see bginput_runner) as input events, short waits included."""
        for r in resolved:
            if r[0] == "wait":
                time.sleep(r[1] / 1000)
            elif r[0] in ("down", "up"):
                self.key(r[1], r[0] == "down")
            elif r[0] == "move":
                self.move(r[1], r[2])
            elif r[0] == "click":
                self.click(r[1])

    def close(self):
        try:
            fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        finally:
            os.close(self.fd)
