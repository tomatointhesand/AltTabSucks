"""
Pure logic for screen blackout (blackout.py): what each monitor starts as in the chooser, what
starting it means for the keyboard, when input lifts it, and its sticky config. No GTK, no
Wayland: tested by tests/test_blackout.py.

Each monitor is one of:
  black   a black overlay (an OLED's pixels are off; everything underneath keeps running)
  sleep   powered down through KWin's per-output DPMS (KWin wakes every sleeping monitor on the
          next real key press or mouse move, wherever it happens)
  on      left alone
"""

import json
import os
from pathlib import Path

CHOICES = ("black", "sleep", "on")
GRACE_SECONDS = 0.5
DISMISS_DISTANCE = 40
COUNTDOWN_SECONDS = 5


def config_path() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "alttabsucks" / "blackout.json"


def load_choices(path: Path = None) -> dict:
    """The last accepted {connector: choice}, or {} when there's none (or it's unreadable)."""
    try:
        data = json.loads((path or config_path()).read_text(encoding="utf-8"))
        return {k: v for k, v in data.get("monitors", {}).items() if v in CHOICES}
    except (OSError, ValueError, AttributeError):
        return {}


def save_choices(choices: dict, path: Path = None):
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"monitors": choices}, indent=2), encoding="utf-8")
    tmp.replace(path)


def initial_choices(connectors, saved: dict, game_outputs) -> dict:
    """What the chooser opens with: the last accepted choice per monitor, black for one it hasn't
    seen. A monitor showing a fullscreen game can't sleep (with its output off, KWin stops
    presenting there and a game waiting on vsync can stall): black instead."""
    out = {}
    for c in connectors:
        choice = saved.get(c, "black")
        if choice == "sleep" and c in game_outputs:
            choice = "black"
        out[c] = choice
    return out


def grabs_keyboard(choices: dict) -> bool:
    """Whether the blackout takes the keyboard (so any key lifts it). Not while a monitor is left
    on: you may still be typing there."""
    return "on" not in choices.values() and "black" in choices.values()


def nothing_to_do(choices: dict) -> bool:
    return all(v == "on" for v in choices.values())


def should_dismiss(kind: str, shown_at: float, now: float, start=None, pos=None) -> bool:
    """Whether an input event on a black monitor lifts the blackout. kind: key, button, scroll or
    motion (with the pointer's first position over the overlay, start, and its current one, pos)."""
    if now - shown_at < GRACE_SECONDS:
        return False
    if kind == "motion":
        if start is None or pos is None:
            return False
        return (pos[0] - start[0]) ** 2 + (pos[1] - start[1]) ** 2 > DISMISS_DISTANCE ** 2
    return kind in ("key", "button", "scroll")


def game_outputs(desktop: dict) -> dict:
    """{connector: game title} for monitors with a fullscreen window, from main.js's report:
    {"fullscreen": [{"output", "caption", "resourceClass"}, ...]}."""
    out = {}
    for w in (desktop or {}).get("fullscreen", []):
        name = w.get("output")
        if name and name not in out:
            out[name] = w.get("caption") or w.get("resourceClass") or "a fullscreen window"
    return out
