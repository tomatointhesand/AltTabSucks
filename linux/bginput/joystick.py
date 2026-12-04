"""
Joystick, throttle, pedal and gamepad input, for background input's idle check: the compositor's
idle time (idle.py) only counts the keyboard, mouse and touch, so flying on a stick looked like
being away and the routine sent into the game mid-flight.

Reads the evdev devices udev marks ID_INPUT_JOYSTICK (systemd's uaccess rule lets the session user
read them; no root), rescanning every few seconds for ones plugged in later. Buttons and hats always
count; an axis counts once it has moved more than AXIS_DEADZONE of its range from where it last
counted, so a worn pot's jitter doesn't keep you "active" forever.
"""

import fcntl
import glob
import os
import select
import struct
import threading
import time

EV_KEY, EV_ABS = 0x01, 0x03
ABS_HAT0X, ABS_HAT3Y = 0x10, 0x17
AXIS_DEADZONE = 0.01  # of the axis's range
RESCAN_SECONDS = 5
_EVENT = struct.Struct("llHHi")  # struct input_event on 64-bit: timeval, type, code, value


def axis_threshold(minimum: int, maximum: int) -> int:
    return max(1, int((maximum - minimum) * AXIS_DEADZONE))


def counts_as_input(ev_type: int, code: int, value: int, last: dict, thresholds: dict) -> bool:
    """Whether one evdev event is you using the device. last: {axis code: value when it last
    counted} (updated here); thresholds: {axis code: smallest move that counts}."""
    if ev_type == EV_KEY:
        return True
    if ev_type != EV_ABS:
        return False
    if ABS_HAT0X <= code <= ABS_HAT3Y:
        return value != 0
    if code not in last:  # an axis whose position we didn't get on opening: this is where it rests
        last[code] = value
        return False
    if abs(value - last[code]) >= thresholds.get(code, 1):
        last[code] = value
        return True
    return False


def is_joystick(event_path: str) -> bool:
    """From udev's database: /run/udev/data/c13:<minor> has E:ID_INPUT_JOYSTICK=1."""
    try:
        minor = os.minor(os.stat(event_path).st_rdev)
        with open(f"/run/udev/data/c13:{minor}", encoding="utf-8", errors="replace") as f:
            return "E:ID_INPUT_JOYSTICK=1\n" in f.read()
    except OSError:
        return False


def _eviocgabs(code: int) -> int:
    # _IOR('E', 0x40 + code, struct input_absinfo): six int32s
    return (2 << 30) | (24 << 16) | (ord("E") << 8) | (0x40 + code)


class JoystickWatch:
    """last_input: time.monotonic() of the last joystick input, or None. idle_ms(): since then."""

    def __init__(self):
        self.last_input = None
        self.devices = {}  # fd -> {"path", "last", "thresholds"}
        threading.Thread(target=self._run, daemon=True).start()

    def idle_ms(self) -> float:
        t = self.last_input
        return float("inf") if t is None else (time.monotonic() - t) * 1000

    def _scan(self):
        open_paths = {d["path"] for d in self.devices.values()}
        for path in sorted(glob.glob("/dev/input/event*")):
            if path in open_paths or not is_joystick(path):
                continue
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                continue
            thresholds, last = {}, {}
            for code in range(0x40):
                buf = bytearray(24)
                try:
                    fcntl.ioctl(fd, _eviocgabs(code), buf)
                except OSError:
                    continue
                value, minimum, maximum = struct.unpack_from("iii", buf)
                if maximum > minimum:
                    thresholds[code] = axis_threshold(minimum, maximum)
                    last[code] = value
            self.devices[fd] = {"path": path, "last": last, "thresholds": thresholds}

    def _drop(self, fd):
        self.devices.pop(fd, None)
        try:
            os.close(fd)
        except OSError:
            pass

    def _run(self):
        next_scan = 0.0
        while True:
            now = time.monotonic()
            if now >= next_scan:
                self._scan()
                next_scan = now + RESCAN_SECONDS
            if not self.devices:
                time.sleep(RESCAN_SECONDS)
                continue
            try:
                ready, _, _ = select.select(list(self.devices), [], [], RESCAN_SECONDS)
            except OSError:
                ready = []
            for fd in ready:
                try:
                    data = os.read(fd, _EVENT.size * 64)
                except BlockingIOError:
                    continue
                except OSError:  # unplugged
                    self._drop(fd)
                    continue
                dev = self.devices[fd]
                for i in range(0, len(data) - _EVENT.size + 1, _EVENT.size):
                    _s, _us, ev_type, code, value = _EVENT.unpack_from(data, i)
                    if counts_as_input(ev_type, code, value, dev["last"], dev["thresholds"]):
                        self.last_input = time.monotonic()


_shared = None
_shared_lock = threading.Lock()


def shared_watch() -> JoystickWatch:
    """One watcher for the app's lifetime (each run reuses it)."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = JoystickWatch()
        return _shared
