#!/usr/bin/env python3
"""
Screen blackout: for each monitor, a black overlay, sleep, or nothing, until you're back at the
keyboard or mouse. Meant for OLED panels while you're away (a black pixel is an unlit one).

  blackout.py [--desktop JSON] [--now]
      The chooser (or, while blacked out, lift it; while the chooser is open, cancel it).
      --desktop: main.js's report, {"fullscreen": [{"output", "caption", "resourceClass"}],
      "activeOutput"}, for the monitor a fullscreen game is on and where to show the chooser.
      --now: skip the chooser and use the last accepted choices.

One instance (GtkApplication org.alttabsucks.Blackout): a second launch hands over to the first.

The chooser lists every monitor with Black / Sleep / Leave on, opening with the last accepted
choices (blackout_logic), shows each monitor's name on its screen, and starts by itself after
COUNTDOWN_SECONDS unless you touch it (then it waits for Start or Enter; Esc cancels).

  black   a layer-shell overlay over everything, the pointer hidden. Not DPMS: with an output off
          KWin stops presenting there, which can stall a game waiting on vsync, and waking it can
          reshuffle windows. Under the overlay everything keeps running; background input's Wine
          path sends inside Wine, so an idle routine doesn't lift it.
  sleep   KWin's per-output DPMS (dpms.py). KWin wakes every sleeping monitor on the next real key
          press or mouse move, anywhere. On the monitor a fullscreen game is on, the chooser warns
          that it may pause the game until the monitor wakes (untested either way).
  on      left alone. While one is, the blackout doesn't take the keyboard (you may be typing
          there): it lifts when the mouse moves or clicks over a black monitor, or on the hotkey.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import blackout_logic as L  # noqa: E402

LABELS = {"black": "Black", "sleep": "Sleep", "on": "Leave on"}
CSS = b"""
window.blackout { background: #000000; }
window.bo-chooser { background: transparent; }
.bo-panel { background: rgba(28,28,28,0.97); color: #efefef; border: 1px solid #555; border-radius: 10px; padding: 16px 18px; }
.bo-title { font-size: 1.3em; font-weight: bold; }
.bo-dim { color: #a8a8a8; font-size: smaller; }
.bo-warn { color: #e8b04a; font-size: smaller; }
.bo-panel button.toggle:checked { background: #2f6fbf; color: #ffffff; font-weight: bold; }
.bo-panel button.toggle:disabled { opacity: 0.35; }
.bo-count { font-weight: bold; color: #7fd48a; }
.bo-count.paused { color: #a8a8a8; }
window.bo-label { background: transparent; }
.bo-name { background: rgba(0,0,0,0.75); color: #ffffff; font-size: 40px; font-weight: bold; border-radius: 12px; padding: 12px 28px; }
"""


def _layer_shell_so():
    try:
        out = subprocess.run(["ldconfig", "-p"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    for line in out.splitlines():
        if "libgtk4-layer-shell.so " in line or line.strip().startswith("libgtk4-layer-shell.so.0 "):
            return line.rsplit(" ", 1)[-1]
    return ""


def log_error(msg):
    path = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "alttabsucks" / "blackout.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def parse_args(argv):
    p = argparse.ArgumentParser(prog="blackout.py")
    p.add_argument("--desktop", default="", help="main.js's report (JSON)")
    p.add_argument("--now", action="store_true", help="skip the chooser: the last accepted choices")
    return p.parse_args(argv)


def set_power(connectors, on):
    """Sleep or wake monitors through dpms.py; problems go to the log."""
    if not connectors:
        return
    try:
        from dpms import Dpms
        d = Dpms()
        try:
            for c, r in d.set(connectors, on).items():
                if r is not True:
                    log_error(f"{c}: {r}")
        finally:
            d.close()
    except Exception as e:  # noqa: BLE001 - the overlay still works without it
        log_error(f"couldn't {'wake' if on else 'sleep'} {connectors}: {e}")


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
    from gi.repository import Gdk, Gio, GLib, Gtk, Gtk4LayerShell as LS

    MODIFIER_KEYS = {getattr(Gdk, "KEY_" + k) for k in (
        "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Meta_L", "Meta_R",
        "Super_L", "Super_R", "ISO_Level3_Shift", "Caps_Lock")}

    def layer(win, monitor, namespace, keyboard, anchors=()):
        LS.init_for_window(win)
        LS.set_layer(win, LS.Layer.OVERLAY)
        LS.set_namespace(win, namespace)
        if monitor is not None:
            LS.set_monitor(win, monitor)
        LS.set_exclusive_zone(win, -1)
        LS.set_keyboard_mode(win, keyboard)
        for edge in anchors:
            LS.set_anchor(win, edge, True)

    ALL_EDGES = (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT)

    class Blackout(Gtk.Application):
        def __init__(self):
            super().__init__(application_id="org.alttabsucks.Blackout", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
            self.overlays, self.slept = [], []
            self.chooser = None
            self.held = False

        # ---- lifecycle ----
        def do_startup(self):
            Gtk.Application.do_startup(self)
            css = Gtk.CssProvider()
            css.load_from_data(CSS)
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        def do_command_line(self, cmd):
            try:
                args = parse_args(cmd.get_arguments()[1:])
            except SystemExit:
                return 1
            if self.overlays or self.slept:
                self.lift()
            elif self.chooser:
                self.chooser.close()
            else:
                try:
                    desktop = json.loads(args.desktop) if args.desktop else {}
                except ValueError:
                    desktop = {}
                self._hold()
                monitors = self.monitors()
                choices = L.initial_choices(list(monitors), L.load_choices())
                if args.now:
                    self.apply(choices)
                else:
                    self.chooser = Chooser(self, monitors, choices, desktop)
            return 0

        def _hold(self):
            if not self.held:
                self.hold()
                self.held = True

        def _release(self):
            if self.held and not self.chooser and not self.overlays:
                self.held = False
                self.release()

        def monitors(self):
            """{connector: Gdk.Monitor}, left to right."""
            mons = Gdk.Display.get_default().get_monitors()
            items = [mons.get_item(i) for i in range(mons.get_n_items())]
            items.sort(key=lambda m: (m.get_geometry().x, m.get_geometry().y))
            return {(m.get_connector() or f"monitor {i + 1}"): m for i, m in enumerate(items)}

        # ---- blacking out ----
        def apply(self, choices):
            """Start: overlays on the black monitors, sleep for the others chosen so."""
            if L.nothing_to_do(choices):
                self._release()
                return
            monitors = self.monitors()
            grab = L.grabs_keyboard(choices)
            self.shown_at = time.monotonic()
            self.start = None
            first = True
            for c, choice in choices.items():
                if choice != "black" or c not in monitors:
                    continue
                win = Gtk.Window(application=self, decorated=False, title="AltTabSucks blackout")
                win.add_css_class("blackout")
                kb = LS.KeyboardMode.EXCLUSIVE if (grab and first) else LS.KeyboardMode.NONE
                layer(win, monitors[c], "alttabsucks-blackout", kb, ALL_EDGES)
                first = False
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
                motion.connect("motion", self.on_motion, monitors[c])
                win.add_controller(motion)
                win.present()
                self.overlays.append(win)
            sleep = [c for c, choice in choices.items() if choice == "sleep" and c in monitors]
            # A moment after the overlays are up: KWin wakes slept monitors on input, and the
            # chooser's own Start click has to be over by then.
            GLib.timeout_add(400, self._sleep_now, sleep)

        def _sleep_now(self, sleep):
            set_power(sleep, False)  # quick: one Wayland round trip per monitor
            # With overlays up, lifting wakes them too; with none, there's nothing of ours to lift
            # (KWin wakes them on input) and the app is done.
            self.slept = sleep if self.overlays else []
            self._release()
            return False

        def on_motion(self, _ctl, x, y, monitor):
            geo = monitor.get_geometry()
            pos = (geo.x + x, geo.y + y)
            if self.start is None or time.monotonic() - self.shown_at < L.GRACE_SECONDS:
                self.start = pos  # measured from where the pointer rests once the grace is over
                return
            self.maybe_lift("motion", pos)

        def maybe_lift(self, kind, pos=None):
            if L.should_dismiss(kind, self.shown_at, time.monotonic(), self.start, pos):
                self.lift()

        def lift(self):
            for win in self.overlays:
                win.destroy()
            self.overlays = []
            slept, self.slept = self.slept, []
            set_power(slept, True)
            self._release()

    class Chooser:
        def __init__(self, app, monitors, choices, desktop):
            self.app, self.choices = app, dict(choices)
            self.games = L.game_outputs(desktop)
            self.left = float(L.COUNTDOWN_SECONDS)
            self.paused = False
            self.pointer_at = None
            self.timer = None
            self.labels = []
            for c, m in monitors.items():
                lw = Gtk.Window(application=app, decorated=False, title="AltTabSucks blackout monitor")
                lw.add_css_class("bo-label")
                layer(lw, m, "alttabsucks-blackout-label", LS.KeyboardMode.NONE, (LS.Edge.TOP,))
                LS.set_margin(lw, LS.Edge.TOP, 60)
                g = m.get_geometry()
                name = Gtk.Label(label=f"{c}  ·  {g.width}×{g.height}")
                name.add_css_class("bo-name")
                lw.set_child(name)
                lw.present()
                self.labels.append(lw)

            active = (desktop or {}).get("activeOutput", "")
            win = Gtk.Window(application=app, decorated=False, title="Black screens")
            win.add_css_class("bo-chooser")
            layer(win, monitors.get(active), "alttabsucks-blackout-chooser", LS.KeyboardMode.EXCLUSIVE)
            self.win = win
            panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            panel.add_css_class("bo-panel")
            title = Gtk.Label(label="Black screens", xalign=0)
            title.add_css_class("bo-title")
            panel.append(title)
            grid = Gtk.Grid(column_spacing=12, row_spacing=8)
            self.buttons = {}
            for row, (c, m) in enumerate(monitors.items()):
                g = m.get_geometry()
                desc = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                desc.append(Gtk.Label(label=f"{c}  {g.width}×{g.height}", xalign=0))
                model = " ".join(x for x in (m.get_manufacturer(), m.get_model()) if x)
                if model:
                    d = Gtk.Label(label=model, xalign=0)
                    d.add_css_class("bo-dim")
                    desc.append(d)
                if c in self.games:
                    w = Gtk.Label(label=f"{self.games[c][:40]} is fullscreen here: Sleep may pause it until the monitor wakes",
                                  xalign=0, wrap=True, max_width_chars=36)
                    w.add_css_class("bo-warn")
                    desc.append(w)
                grid.attach(desc, 0, row, 1, 1)
                group = None
                for col, choice in enumerate(L.CHOICES):
                    b = Gtk.ToggleButton(label=LABELS[choice])
                    if group:
                        b.set_group(group)
                    group = group or b
                    b.set_active(self.choices[c] == choice)
                    b.connect("toggled", self.on_toggle, c, choice)
                    grid.attach(b, 1 + col, row, 1, 1)
                    self.buttons[(c, choice)] = b
            panel.append(grid)
            self.hint = Gtk.Label(xalign=0, wrap=True, max_width_chars=60)
            self.hint.add_css_class("bo-dim")
            panel.append(self.hint)
            bottom = Gtk.Box(spacing=8)
            self.count = Gtk.Label(xalign=0, hexpand=True)
            self.count.add_css_class("bo-count")
            bottom.append(self.count)
            cancel = Gtk.Button(label="Cancel")
            cancel.connect("clicked", lambda *_: self.close())
            start = Gtk.Button(label="Start")
            start.add_css_class("suggested-action")
            start.connect("clicked", lambda *_: self.accept())
            bottom.append(cancel)
            bottom.append(start)
            panel.append(bottom)
            win.set_child(panel)

            keys = Gtk.EventControllerKey()
            # Capture phase: ahead of the focused button, which would take Enter to toggle itself.
            keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            keys.connect("key-pressed", self.on_key)
            win.add_controller(keys)
            motion = Gtk.EventControllerMotion()
            motion.connect("motion", lambda _c, x, y: self.touch(motion=(x, y)))
            win.add_controller(motion)
            click = Gtk.GestureClick(button=0)
            click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            click.connect("pressed", lambda *_: self.touch())
            win.add_controller(click)
            self.update_hint()
            self.tick()
            self.timer = GLib.timeout_add(100, self.tick)
            win.present()

        def touch(self, motion=None):
            # The chooser can open under a resting pointer, which still sends the odd motion event
            # as the surface settles: only a real move counts (from where the pointer first was).
            if motion is not None:
                if self.pointer_at is None:
                    self.pointer_at = motion
                    return
                if (motion[0] - self.pointer_at[0]) ** 2 + (motion[1] - self.pointer_at[1]) ** 2 <= 8 ** 2:
                    return
            if not self.paused:
                self.paused = True
                self.tick()

        def on_key(self, _c, keyval, _code, _state):
            if keyval == Gdk.KEY_Escape:
                self.close()
            elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                self.accept()
            elif keyval in MODIFIER_KEYS:
                return False  # the hotkey's own modifiers, still held or pressed again: not a touch
            else:
                self.touch()
                return False
            return True

        def on_toggle(self, button, c, choice):
            if button.get_active():
                self.choices[c] = choice
                self.update_hint()
            self.touch()

        def update_hint(self):
            v = self.choices.values()
            parts = []
            if "sleep" in v:
                parts.append("Sleeping monitors wake on your next key press or mouse move, wherever it is.")
            if "on" in v and "black" in v:
                parts.append("A monitor is left on, so typing doesn't lift the blackout: move or click the mouse "
                             "over a black monitor, or press the hotkey again.")
            elif "black" in v:
                parts.append("Any key, click or mouse move lifts it.")
            self.hint.set_label(" ".join(parts) or "Nothing to do: every monitor is left on.")

        def tick(self):
            if self.paused:
                self.count.set_label("Paused: Start (Enter) when ready, Esc to cancel")
                self.count.add_css_class("paused")
                return True
            self.left -= 0.1
            if self.left <= 0:
                self.timer = None  # returning False removes it
                self.accept()
                return False
            self.count.set_label(f"Starting in {max(1, int(self.left + 0.999))} s (touch this to pause)")
            return True

        def accept(self):
            choices = dict(self.choices)
            try:
                L.save_choices(choices)
            except OSError as e:
                log_error(f"couldn't save the choices: {e}")
            self._teardown()
            # Let the chooser's own click and key release finish before overlays take input.
            GLib.timeout_add(250, lambda: self.app.apply(choices) and False)

        def close(self):
            self._teardown()
            self.app._release()

        def _teardown(self):
            if self.timer:
                GLib.source_remove(self.timer)
                self.timer = None
            for w in self.labels + [self.win]:
                w.destroy()
            self.labels = []
            self.app.chooser = None

    return Blackout().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
