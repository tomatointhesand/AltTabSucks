#!/usr/bin/env python3
"""
Screen blackout: a black overlay on every monitor until you touch the keyboard or mouse. Meant for
OLED panels while you're away (a black pixel is an unlit one), without switching the displays off.

Why not power the displays off (DPMS): with the outputs off, KWin stops presenting frames, and a
game that waits on vsync (Wine/DXVK) can stall its render loop. Waking them can also reshuffle
windows. Under this overlay everything keeps running and stays where it was. Background input's
Wine path (linux/bginput) sends input inside Wine, not through the compositor, so an idle routine
keeps going without lifting the blackout.

  blackout.py   show it, or take it away if it's showing (single instance org.alttabsucks.Blackout:
                a second launch hands over to the first)

What lifts it: a key press, a mouse button, a scroll, or the pointer moving more than
DISMISS_DISTANCE pixels, but nothing in the first GRACE_SECONDS (the hotkey's own keys, a hand
still settling on the mouse). The overlay is a layer-shell surface (gtk4-layer-shell, preloaded
like the toast daemon's), above fullscreen windows, with the pointer hidden over it.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

GRACE_SECONDS = 0.5
DISMISS_DISTANCE = 40


def should_dismiss(kind: str, shown_at: float, now: float, start=None, pos=None) -> bool:
    """Whether an input event lifts the blackout. kind: key, button, scroll or motion (with the
    pointer's first position over the overlay, start, and its current one, pos)."""
    if now - shown_at < GRACE_SECONDS:
        return False
    if kind == "motion":
        if start is None or pos is None:
            return False
        return (pos[0] - start[0]) ** 2 + (pos[1] - start[1]) ** 2 > DISMISS_DISTANCE ** 2
    return kind in ("key", "button", "scroll")


def _layer_shell_so():
    try:
        out = subprocess.run(["ldconfig", "-p"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    for line in out.splitlines():
        if "libgtk4-layer-shell.so " in line or line.strip().startswith("libgtk4-layer-shell.so.0 "):
            return line.rsplit(" ", 1)[-1]
    return ""


def main():
    # gtk4-layer-shell has to be preloaded ahead of libwayland-client (see linux/toast/alttabsucks_toast.py).
    if "gtk4-layer-shell" not in os.environ.get("LD_PRELOAD", ""):
        so = _layer_shell_so()
        if so:
            env = dict(os.environ, LD_PRELOAD=(so + " " + os.environ.get("LD_PRELOAD", "")).strip())
            os.execve(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]], env)

    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gdk, Gio, Gtk, Gtk4LayerShell

    css = Gtk.CssProvider()
    css.load_from_data(b"window.blackout { background: #000000; }")

    class Blackout(Gtk.Application):
        def __init__(self):
            super().__init__(application_id="org.alttabsucks.Blackout", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
            self.windows = []
            self.shown_at = 0.0
            self.start = None

        def do_command_line(self, _cmd):
            if self.windows:
                self.lift()
            else:
                self.show()
            return 0

        def show(self):
            display = Gdk.Display.get_default()
            Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            monitors = display.get_monitors()
            self.shown_at = time.monotonic()
            self.start = None
            for i in range(monitors.get_n_items()):
                win = Gtk.Window(application=self, decorated=False, title="AltTabSucks blackout")
                win.add_css_class("blackout")
                Gtk4LayerShell.init_for_window(win)
                Gtk4LayerShell.set_layer(win, Gtk4LayerShell.Layer.OVERLAY)
                Gtk4LayerShell.set_namespace(win, "alttabsucks-blackout")
                Gtk4LayerShell.set_monitor(win, monitors.get_item(i))
                Gtk4LayerShell.set_exclusive_zone(win, -1)
                for edge in (Gtk4LayerShell.Edge.TOP, Gtk4LayerShell.Edge.BOTTOM,
                             Gtk4LayerShell.Edge.LEFT, Gtk4LayerShell.Edge.RIGHT):
                    Gtk4LayerShell.set_anchor(win, edge, True)
                # One surface takes the keyboard, so a key press lands here (and not in the app
                # underneath) and lifts the blackout.
                Gtk4LayerShell.set_keyboard_mode(
                    win, Gtk4LayerShell.KeyboardMode.EXCLUSIVE if i == 0 else Gtk4LayerShell.KeyboardMode.NONE)
                win.set_cursor_from_name("none")
                keys = Gtk.EventControllerKey()
                keys.connect("key-pressed", lambda *_: self.maybe_lift("key") or True)
                win.add_controller(keys)
                click = Gtk.GestureClick(button=0)
                click.connect("pressed", lambda *_: self.maybe_lift("button"))
                win.add_controller(click)
                scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
                scroll.connect("scroll", lambda *_: self.maybe_lift("scroll") or True)
                win.add_controller(scroll)
                motion = Gtk.EventControllerMotion()
                motion.connect("motion", self.on_motion, win)
                win.add_controller(motion)
                win.present()
                self.windows.append(win)

        def on_motion(self, _ctl, x, y, win):
            # Positions per surface: translate to one space through the monitor's origin.
            geo = Gtk4LayerShell.get_monitor(win).get_geometry()
            pos = (geo.x + x, geo.y + y)
            if self.start is None or time.monotonic() - self.shown_at < GRACE_SECONDS:
                self.start = pos  # measure from where the pointer rests once the grace is over
                return
            self.maybe_lift("motion", pos)

        def maybe_lift(self, kind, pos=None):
            if should_dismiss(kind, self.shown_at, time.monotonic(), self.start, pos):
                self.lift()

        def lift(self):
            for win in self.windows:
                win.destroy()
            self.windows = []

    return Blackout().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
