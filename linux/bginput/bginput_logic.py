"""
Pure logic for background input on Linux: the routine language, its bursts, the overlay text, and
the key names both delivery paths understand.
No GTK, no D-Bus: tested by tests/test_bginput_logic.py.

A routine is a list of steps, one per line or separated by ";":
  press KEY [MS]     KEY down, MS (default 50) later KEY up
  down KEY / up KEY  hold or release a key (AutoHotkey key names: z, F4, Space, LShift, ...)
  move DX DY         move the mouse by DX, DY pixels
  click [BUTTON]     left (default), right or middle
  wait MS            pause; "10s" for seconds
  loop               everything after this repeats; before it runs once (no "loop": all repeats)
  # ...              a comment
Every number can be a random range, "A..B": "wait 8s..12s", "move -50..50 -50..50".
"""

import re
from dataclasses import dataclass, field

BURST_GAP = 1000      # a wait this long (ms) or longer ends a burst
MIN_LOOP_WAIT = 100   # the repeating part must wait at least this long per round

# AutoHotkey key name (lowercase) -> Linux input event code (linux/input-event-codes.h). The Wine
# helper takes the AutoHotkey names as they are; uinput (brief switch) needs the codes.
_LETTERS = {c: code for c, code in zip("qwertyuiop", range(16, 26))}
_LETTERS.update(zip("asdfghjkl", range(30, 39)))
_LETTERS.update(zip("zxcvbnm", range(44, 51)))
KEY_CODES = dict(_LETTERS)
KEY_CODES.update({str(d): 2 + (d - 1) % 10 if d else 11 for d in range(10)})
KEY_CODES.update({f"f{n}": 58 + n for n in range(1, 11)})
KEY_CODES.update({"f11": 87, "f12": 88})
KEY_CODES.update({f"f{n}": 183 + n - 13 for n in range(13, 25)})
KEY_CODES.update({
    "esc": 1, "escape": 1, "-": 12, "=": 13, "backspace": 14, "bs": 14, "tab": 15, "[": 26, "]": 27,
    "enter": 28, "return": 28, "ctrl": 29, "control": 29, "lctrl": 29, "lcontrol": 29, ";": 39, "'": 40,
    "`": 41, "shift": 42, "lshift": 42, "\\": 43, ",": 51, ".": 52, "/": 53, "rshift": 54,
    "numpadmult": 55, "alt": 56, "lalt": 56, "space": 57, "capslock": 58, "numlock": 69,
    "scrolllock": 70, "numpad7": 71, "numpad8": 72, "numpad9": 73, "numpadsub": 74, "numpad4": 75,
    "numpad5": 76, "numpad6": 77, "numpadadd": 78, "numpad1": 79, "numpad2": 80, "numpad3": 81,
    "numpad0": 82, "numpaddot": 83, "numpadenter": 96, "rctrl": 97, "rcontrol": 97, "numpaddiv": 98,
    "printscreen": 99, "ralt": 100, "home": 102, "up": 103, "pgup": 104, "left": 105, "right": 106,
    "end": 107, "down": 108, "pgdn": 109, "insert": 110, "ins": 110, "delete": 111, "del": 111,
    "pause": 119, "lwin": 125, "rwin": 126, "appskey": 127,
})
BUTTON_CODES = {"left": 0x110, "right": 0x111, "middle": 0x112}


def key_ok(key: str) -> bool:
    return key.lower() in KEY_CODES


@dataclass
class Step:
    kind: str                 # down, up, wait, move, click
    key: str = ""
    ms: tuple = ()            # wait: (lo, hi)
    dx: tuple = ()
    dy: tuple = ()
    button: str = ""


@dataclass
class Parsed:
    steps: list
    loop_at: int              # index of the first repeating step (0 with no "loop")
    errors: list


@dataclass
class Burst:
    actions: list
    wait: tuple = ()          # (lo, hi) ms after the actions, or () for none


@dataclass
class Plan:
    once: list
    repeat: list
    errors: list = field(default_factory=list)


def parse_range(tok: str, seconds: bool):
    """ "50", "-3", "1.5s", "8s..12s", "-50..50" -> (lo, hi) (ms when seconds allowed), or None."""
    parts = tok.split("..")
    if len(parts) > 2:
        return None
    vals = []
    for p in parts:
        mult = 1
        if seconds:
            m = re.fullmatch(r"(?i)(.*?)(ms|s)", p)
            if m:
                p, mult = m.group(1), 1000 if m.group(2).lower() == "s" else 1
        if not re.fullmatch(r"-?\d+(\.\d+)?", p):
            return None
        vals.append(round(float(p) * mult))
    lo, hi = vals[0], vals[-1]
    return (lo, hi) if lo <= hi else (hi, lo)


def parse(text: str) -> Parsed:
    steps, errors, loop_at = [], [], None
    for line_no, line in enumerate(text.replace("\r", "").split("\n"), 1):
        for part in line.split(";"):
            part = part.strip()
            if not part or part.startswith("#"):
                continue
            words = part.split()
            cmd, args = words[0].lower(), words[1:]

            def bad(msg):
                errors.append(f"line {line_no}: {msg} ({part})")

            if cmd == "loop":
                if args:
                    bad("loop takes nothing after it")
                elif loop_at is not None:
                    bad("only one loop")
                else:
                    loop_at = len(steps)
            elif cmd == "press":
                if not 1 <= len(args) <= 2:
                    bad("press KEY [MS]")
                elif not key_ok(args[0]):
                    bad(f"unknown key {args[0]}")
                else:
                    hold = parse_range(args[1], True) if len(args) == 2 else (50, 50)
                    if not hold or hold[0] < 0:
                        bad("hold time must be a number of ms")
                    else:
                        steps += [Step("down", key=args[0]), Step("wait", ms=hold), Step("up", key=args[0])]
            elif cmd in ("down", "up"):
                if len(args) != 1:
                    bad(f"{cmd} KEY")
                elif not key_ok(args[0]):
                    bad(f"unknown key {args[0]}")
                else:
                    steps.append(Step(cmd, key=args[0]))
            elif cmd == "move":
                dx = parse_range(args[0], False) if len(args) == 2 else None
                dy = parse_range(args[1], False) if len(args) == 2 else None
                if not dx or not dy:
                    bad("move DX DY, e.g. move -50..50 10")
                else:
                    steps.append(Step("move", dx=dx, dy=dy))
            elif cmd == "click":
                button = args[0].lower() if len(args) == 1 else "left"
                if len(args) > 1 or button not in BUTTON_CODES:
                    bad("click [left|right|middle]")
                else:
                    steps.append(Step("click", button=button))
            elif cmd == "wait":
                ms = parse_range(args[0], True) if len(args) == 1 else None
                if not ms or ms[0] < 0:
                    bad("wait MS, e.g. wait 500 or wait 8s..12s")
                else:
                    steps.append(Step("wait", ms=ms))
            else:
                bad(f"unknown step {words[0]}")
    if not steps and not errors:
        errors.append("no steps")
    return Parsed(steps, loop_at or 0, errors)


def _bursts(steps):
    bursts, actions = [], []
    for s in steps:
        if s.kind == "wait" and s.ms[1] >= BURST_GAP:
            bursts.append(Burst(actions, s.ms))
            actions = []
        else:
            actions.append(s)
    if actions:
        bursts.append(Burst(actions))
    return bursts


def _burst_min_ms(b):
    return (b.wait[0] if b.wait else 0) + sum(s.ms[0] for s in b.actions if s.kind == "wait")


def plan(parsed: Parsed, mode: str = "background") -> Plan:
    """Parsed routine -> bursts: the steps sent together (short waits included) and the pause after
    them. mode "switch" (brief focus switch) needs every key released inside its burst: a key held
    through a long wait would stay down in whatever window you're in."""
    errors = list(parsed.errors)
    p = Plan(_bursts(parsed.steps[:parsed.loop_at]), _bursts(parsed.steps[parsed.loop_at:]), errors)
    if p.repeat and sum(_burst_min_ms(b) for b in p.repeat) < MIN_LOOP_WAIT:
        errors.append(f"the repeating part needs a wait (at least {MIN_LOOP_WAIT} ms per round)")
    if mode == "switch":
        for b in p.once + p.repeat:
            held = {}
            for s in b.actions:
                if s.kind == "down":
                    held[s.key.lower()] = s.key
                elif s.kind == "up":
                    held.pop(s.key.lower(), None)
            for key in held.values():
                errors.append(f"with a brief switch, release {key} before a wait of {BURST_GAP // 1000} s or more")
    return p


def pick(rng, rnd) -> int:
    """(lo, hi) -> a value in it. rnd(lo, hi) is random.randint in the app, fixed in tests."""
    return rng[0] if rng[0] == rng[1] else rnd(rng[0], rng[1])


def step_text(step: Step, dx: int = 0, dy: int = 0) -> str:
    """What the overlay shows for one sent step (waits show nothing)."""
    if step.kind == "down":
        return f"{step.key}↓"
    if step.kind == "up":
        return f"{step.key}↑"
    if step.kind == "move":
        return f"mouse {_signed(dx)},{_signed(dy)}"
    if step.kind == "click":
        return f"{step.button} click"
    return ""


def _signed(n: int) -> str:
    return f"+{n}" if n > 0 else str(n)


def clamp_margins(right: int, bottom: int, mon_w: int, mon_h: int, w: int, h: int):
    """The overlay's bottom-right margins kept inside its monitor (mon_w x mon_h) for a w x h
    overlay. A saved position can be out of range (an earlier drag ran past the monitor, or it was
    saved on a bigger monitor), and a layer surface placed there is off-screen."""
    return (max(0, min(int(right), mon_w - w)), max(0, min(int(bottom), mon_h - h)))


def format_ms(ms: float) -> str:
    """ms -> "10 s", "1.5 s", "850 ms" """
    if ms < 1000:
        return f"{round(ms)} ms"
    if ms < 10000:
        s = round(ms / 1000, 1)
        return f"{s:g} s"
    return f"{round(ms / 1000)} s"
