#!/usr/bin/env python3
"""
Background input on Linux: send keys and mouse moves to a window you're not in, on a schedule (e.g.
to keep a game from going idle while you work in something else). See bginput_logic.py for the
routines' step language.

  background_input.py [--toggle]   open the picker, or stop the running routine (the hotkey)

One instance (GtkApplication org.alttabsucks.BackgroundInput): a second launch hands its command
line to the first. It quits once no routine runs and its windows are closed.

Delivery is a brief switch: once you've left the keyboard and mouse alone for a few seconds
(idle.py), the window comes forward, gets the burst, and KWin (kwin-bginput.js) puts your window back.
  Wine/Proton apps   wine-helper.ahk (wine_target.py) activates the app inside Wine and sends with
                     Wine's SendInput: keys and mouse look reach the game, your pointer stays put.
  other apps         KWin brings the window forward and a virtual input device (uinput.py) types.

Why not truly in the background: Wayland gives no client a way to send input to another app's
window. Wine's own SendInput reaches Wine's active window, but once you leave the game Wine makes
its desktop window active, and making the game active again from inside Wine makes Wine ask KWin
to bring it forward (KWin does, even with a focus-stealing-prevention rule). Through KWin +
uinput alone, the game gets focus but not the input (the pointer stays on your monitor). Checked
live against Star Citizen under LUG wine.
A small overlay (layer shell: on top, never focused, movable by dragging) shows each burst sent and
the countdown to the next. Routines and choices: $XDG_CONFIG_HOME/alttabsucks/background-input.json.
"""

import json
import os
import random
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
APP_ID = "org.alttabsucks.BackgroundInput"


def _layer_shell_so():
    try:
        out = subprocess.run(["ldconfig", "-p"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    for line in out.splitlines():
        if "libgtk4-layer-shell.so " in line or line.strip().startswith("libgtk4-layer-shell.so.0 "):
            return line.rsplit(" ", 1)[-1]
    return ""


# gtk4-layer-shell has to be preloaded ahead of libwayland-client (see linux/toast/alttabsucks_toast.py).
if "gtk4-layer-shell" not in os.environ.get("LD_PRELOAD", "") and not os.environ.get("ALTTABSUCKS_NO_PRELOAD"):
    so = _layer_shell_so()
    if so:
        env = dict(os.environ, LD_PRELOAD=(so + " " + os.environ.get("LD_PRELOAD", "")).strip())
        os.execve(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]], env)

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell  # noqa: E402
except (ValueError, ImportError):
    Gtk4LayerShell = None

import bginput_logic as L  # noqa: E402
from wine_target import WineSender, wine_app  # noqa: E402
from bginput_runner import Desktop, NotNow, Runner  # noqa: E402

KWIN_PLUGIN = "alttabsucks-bginput"
KWIN_PATH = "/org/alttabsucks/BackgroundInput/KWin"
KWIN_XML = """<node><interface name="org.alttabsucks.BackgroundInputKWin">
  <method name="Windows"><arg type="s" name="json" direction="in"/><arg type="s" name="active" direction="in"/></method>
  <method name="Active"><arg type="s" name="id" direction="in"/></method>
  <method name="TakeRequest"><arg type="s" name="id" direction="out"/></method>
</interface></node>"""
HELP = ("press KEY [ms] · down KEY · up KEY · move DX DY · click [left|right|middle] · wait ms or 10s · "
        "loop (repeat from here) · # comment.  Any number can be a range: wait 8s..12s, move -50..50 0")
CSS = b"""
.bgi-overlay { background: rgba(30,30,30,0.92); color: #efefef; border: 1px solid #555; border-radius: 6px; padding: 8px 10px; }
.bgi-head { font-weight: bold; }
.bgi-focus { font-size: smaller; font-weight: bold; border-radius: 4px; padding: 1px 6px; }
.bgi-focus.on { background: #2f6fbf; color: #ffffff; }
.bgi-focus.off { background: #4a4a4a; color: #d0d0d0; }
.bgi-line { font-family: monospace; color: #7fd48a; }
.bgi-line.flash { font-weight: bold; }
.bgi-status { color: #a0a0a0; font-size: smaller; }
.bgi-error { color: #e05050; }
.bgi-dim { color: alpha(currentColor, 0.6); font-size: smaller; }
"""


def config_path() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "alttabsucks" / "background-input.json"


def log_error(msg: str):
    path = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "alttabsucks" / "background-input.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def default_routines():
    def r(name, steps):
        return {"name": name, "steps": steps, "idleSeconds": 3}
    return [
        r("Nudge the mouse", "# a small random mouse move every 8 to 12 seconds\nmove -50..50 -50..50\nwait 8s..12s"),
        r("Tap a key", "# a Space press about once a minute\npress Space\nwait 50s..70s"),
        r("Look around", "# every 10 s: F4, then hold z while the mouse drifts\n"
                         "press F4\nwait 100\ndown z\nwait 50\nmove 1..100 1..100\nwait 50\nup z\nwait 10s"),
    ]


def load_config() -> dict:
    try:
        cfg = json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    if not isinstance(cfg.get("routines"), list) or not cfg["routines"]:
        cfg["routines"] = default_routines()
    for r in cfg["routines"]:
        for k, v in (("name", "Routine"), ("steps", ""), ("idleSeconds", 3)):
            r.setdefault(k, v)
    return cfg


def save_config(cfg: dict):
    path = config_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError as e:
        log_error(f"couldn't save {path}: {e}")


class KWinScript:
    """Loads kwin-bginput.js into KWin while the app runs."""

    def __init__(self, conn):
        self.conn = conn

    def _call(self, path, iface, method, args, sig, reply=None):
        return self.conn.call_sync("org.kde.KWin", path, iface, method, GLib.Variant(sig, args) if sig else None,
                                   GLib.VariantType(reply) if reply else None, 0, 3000, None)

    def load(self):
        try:
            self.unload()
            runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp")
            path = runtime / f"alttabsucks-bginput-{os.getpid()}.js"
            path.write_text((HERE / "kwin-bginput.js").read_text(encoding="utf-8"), encoding="utf-8")
            sid = self._call("/Scripting", "org.kde.kwin.Scripting", "loadScript", (str(path), KWIN_PLUGIN), "(ss)", "(i)").unpack()[0]
            self._call(f"/Scripting/Script{sid}", "org.kde.kwin.Script", "run", None, None)
        except (OSError, GLib.Error) as e:
            log_error(f"couldn't load the KWin script ({e}); no window list")

    def unload(self):
        try:
            self._call("/Scripting", "org.kde.kwin.Scripting", "unloadScript", (KWIN_PLUGIN,), "(s)", "(b)")
        except GLib.Error:
            pass
        for p in Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp").glob(f"alttabsucks-bginput-{os.getpid()}.js"):
            p.unlink(missing_ok=True)


class SwitchSender:
    """A sender for brief switch: KWin brings the window forward, uinput sends, KWin switches back."""

    SETTLE = 0.4

    def __init__(self, app, target_id):
        self.app, self.target_id = app, target_id
        self.dev = None

    def start(self):
        from uinput import UInput
        try:
            self.dev = UInput()
        except OSError as e:
            raise RuntimeError(f"can't open /dev/uinput ({e.strerror}). Let your session use it: "
                               f"echo 'KERNEL==\"uinput\", SUBSYSTEM==\"misc\", TAG+=\"uaccess\", OPTIONS+=\"static_node=uinput\"' "
                               f"| sudo tee /etc/udev/rules.d/60-alttabsucks-uinput.rules, then log out and in") from e

    def _wait_active(self, wid, seconds=1.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.app.active_id == wid:
                return True
            time.sleep(0.02)
        return False

    def send(self, resolved):
        prev = self.app.active_id
        if prev != self.target_id:
            self.app.request_activation(self.target_id)
            if not self._wait_active(self.target_id):
                raise NotNow("couldn't bring the window forward, trying again")
            # Games pick their input back up a moment after getting focus (Wine: FocusIn, then the
            # game re-acquires raw input); input sent sooner is lost.
            time.sleep(self.SETTLE)
        try:
            self.dev.run(resolved)
            time.sleep(0.03)  # let the window read the last input before it loses focus
        finally:
            if prev and prev != self.target_id:
                self.app.request_activation(prev)
                self._wait_active(prev)

    def close(self):
        if self.dev:
            self.dev.close()
            self.dev = None


class WineSwitchSender:
    """Brief switch for Wine/Proton apps: the Wine helper activates the app inside Wine and sends
    through Wine (see wine-helper.ahk), then KWin puts your window back."""

    def __init__(self, app, wine):
        self.app = app
        self.wine = WineSender(wine, log=lambda m: None)

    def start(self):
        self.wine.start()

    def send(self, resolved):
        prev = self.app.active_id
        try:
            self.wine.send(resolved)
            time.sleep(0.03)  # let the game read the last input before it loses focus
        finally:
            if prev:
                self.app.request_activation(prev)
                end = time.monotonic() + 1.0
                while time.monotonic() < end and self.app.active_id != prev:
                    time.sleep(0.02)

    def close(self):
        self.wine.close()


class AppDesktop(Desktop):
    def __init__(self, app, target_id, idle_watch, joystick_watch=None):
        self.app, self.target_id, self.idle_watch = app, target_id, idle_watch
        self.joystick_watch = joystick_watch

    def target_exists(self):
        return not self.app.windows_known or any(w["id"] == self.target_id for w in self.app.windows)

    def target_active(self):
        return self.app.active_id == self.target_id

    def idle_ms(self):
        """Keyboard/mouse idle from the compositor, which doesn't count joysticks: those come from
        joystick.py (flying on a stick isn't being away)."""
        idle = self.idle_watch.idle_ms() if self.idle_watch else float("inf")
        if self.joystick_watch:
            idle = min(idle, self.joystick_watch.idle_ms())
        return idle


class Overlay:
    def __init__(self, app, cfg):
        self.app, self.cfg = app, cfg
        win = Gtk.Window(application=app, decorated=False, resizable=False, title="AltTabSucks background input")
        self.win = win
        self.layered = bool(Gtk4LayerShell and Gtk4LayerShell.is_supported())
        if self.layered:
            Gtk4LayerShell.init_for_window(win)
            Gtk4LayerShell.set_layer(win, Gtk4LayerShell.Layer.OVERLAY)
            Gtk4LayerShell.set_keyboard_mode(win, Gtk4LayerShell.KeyboardMode.NONE)
            Gtk4LayerShell.set_namespace(win, "alttabsucks-background-input")
            Gtk4LayerShell.set_anchor(win, Gtk4LayerShell.Edge.BOTTOM, True)
            Gtk4LayerShell.set_anchor(win, Gtk4LayerShell.Edge.RIGHT, True)
            # On the monitor it was last dragged on; else the compositor picks (the active one).
            self.monitor = self._monitor_named(cfg.get("overlayMonitor", ""))
            if self.monitor is not None:
                Gtk4LayerShell.set_monitor(win, self.monitor)
            self.right = int(cfg.get("overlayRight", 16))
            self.bottom = int(cfg.get("overlayBottom", 16))
            self._place()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        box.add_css_class("bgi-overlay")
        top = Gtk.Box(spacing=8)
        self.head = Gtk.Label(xalign=0, hexpand=True, ellipsize=3, max_width_chars=40)
        self.head.add_css_class("bgi-head")
        self.stop_btn = Gtk.Button(label="Stop")
        self.stop_btn.connect("clicked", lambda *_: app.stop_routine("stopped"))
        top.append(self.head)
        # Whether the target window is in front right now, from KWin on every refresh (the
        # status line only changes when the routine checks for a due burst, so it can lag).
        self.focus = Gtk.Label()
        self.focus.add_css_class("bgi-focus")
        top.append(self.focus)
        top.append(self.stop_btn)
        self.line = Gtk.Label(xalign=0, label="nothing sent yet", width_chars=44)
        self.line.add_css_class("bgi-line")
        self.status = Gtk.Label(xalign=0)
        self.status.add_css_class("bgi-status")
        for w in (top, self.line, self.status):
            box.append(w)
        win.set_child(box)
        if self.layered:
            drag = Gtk.GestureDrag()
            drag.connect("drag-update", self._drag_update)
            drag.connect("drag-end", self._drag_end)
            box.add_controller(drag)
        win.present()

    @staticmethod
    def _monitor_named(connector):
        from gi.repository import Gdk
        mons = Gdk.Display.get_default().get_monitors()
        items = [mons.get_item(i) for i in range(mons.get_n_items())]
        return next((m for m in items if connector and m.get_connector() == connector), None)

    def _bounds(self):
        """The monitor the overlay is on (or, when the compositor picks it, the smallest one, which
        fits anywhere) and the overlay's size (an estimate until it's drawn)."""
        from gi.repository import Gdk
        if self.monitor is not None:
            g = self.monitor.get_geometry()
            mw, mh = g.width, g.height
        else:
            mons = Gdk.Display.get_default().get_monitors()
            geos = [mons.get_item(i).get_geometry() for i in range(mons.get_n_items())] or [None]
            mw = min((g.width for g in geos if g), default=1920)
            mh = min((g.height for g in geos if g), default=1080)
        return mw, mh, self.win.get_width() or 400, self.win.get_height() or 90

    def _place(self):
        self.right, self.bottom = L.clamp_margins(self.right, self.bottom, *self._bounds())
        Gtk4LayerShell.set_margin(self.win, Gtk4LayerShell.Edge.RIGHT, self.right)
        Gtk4LayerShell.set_margin(self.win, Gtk4LayerShell.Edge.BOTTOM, self.bottom)

    def _drag_update(self, _g, dx, dy):
        # The surface follows the pointer, so each offset is the movement since the last update.
        # It can overshoot when the surface lags behind: _place keeps it on its monitor.
        self.right -= int(dx)
        self.bottom -= int(dy)
        self._place()

    def _drag_end(self, *_):
        self.cfg["overlayRight"], self.cfg["overlayBottom"] = self.right, self.bottom
        if self.monitor is None:
            m = Gtk4LayerShell.get_monitor(self.win)
            if m is not None:
                self.monitor = m
        if self.monitor is not None and self.monitor.get_connector():
            self.cfg["overlayMonitor"] = self.monitor.get_connector()
        save_config(self.cfg)

    def update(self, name, target, runner, focused):
        final = runner.finished
        self.head.set_label(("■ " if final else "● ") + f"{name} → {target}")
        self.focus.set_visible(not final)
        self.focus.set_label("FOCUSED" if focused else "NOT FOCUSED")
        self.focus.add_css_class("on" if focused else "off")
        self.focus.remove_css_class("off" if focused else "on")
        self.line.set_label(runner.last_line or "nothing sent yet")
        flash = runner.last_sent_at is not None and time.monotonic() - runner.last_sent_at < 0.6
        (self.line.add_css_class if flash else self.line.remove_css_class)("flash")
        self.status.set_label(runner.status_line())
        self.stop_btn.set_sensitive(not final)

    def close(self):
        self.win.destroy()


class Picker:
    def __init__(self, app, cfg):
        self.app, self.cfg = app, cfg
        self.routine_idx = 0
        self.loading = False
        self.wins = []
        win = Gtk.Window(application=app, title="Background input", default_width=700, default_height=640)
        self.win = win
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12, margin_bottom=12,
                        margin_start=12, margin_end=12)
        outer.append(Gtk.Label(label="Send to", xalign=0))
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.listbox.connect("row-activated", lambda *_: self.start())
        self.listbox.connect("row-selected", lambda *_: self.validate())
        sw = Gtk.ScrolledWindow(min_content_height=190, vexpand=True)
        sw.set_child(self.listbox)
        outer.append(sw)
        hint = Gtk.Label(xalign=0, wrap=True, label="Once you've been idle for a moment, the window comes forward for a fraction of a second, gets the input, and you're put back.")
        hint.add_css_class("bgi-dim")
        outer.append(hint)

        row = Gtk.Box(spacing=8)
        row.append(Gtk.Label(label="Routine"))
        self.routines = Gtk.DropDown(model=Gtk.StringList(), hexpand=True)
        self.routines.connect("notify::selected", self._routine_chosen)
        row.append(self.routines)
        new = Gtk.Button(label="New")
        new.connect("clicked", lambda *_: self.new_routine())
        delete = Gtk.Button(label="Delete")
        delete.connect("clicked", lambda *_: self.delete_routine())
        row.append(new)
        row.append(delete)
        row.append(Gtk.Label(label="Name"))
        self.name = Gtk.Entry(width_chars=18)
        self.name.connect("changed", lambda *_: self.edited())
        row.append(self.name)
        outer.append(row)

        self.steps = Gtk.TextView(monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=6, bottom_margin=6,
                                  left_margin=6, right_margin=6)
        self.steps.get_buffer().connect("changed", lambda *_: self.edited())
        sw2 = Gtk.ScrolledWindow(min_content_height=150)
        sw2.set_child(self.steps)
        outer.append(sw2)
        help_label = Gtk.Label(label=HELP, xalign=0, wrap=True)
        help_label.add_css_class("bgi-dim")
        outer.append(help_label)

        row = Gtk.Box(spacing=6)
        row.append(Gtk.Label(label="Send once I've left the keyboard and mouse alone for"))
        self.idle = Gtk.SpinButton.new_with_range(1, 60, 1)
        self.idle.connect("value-changed", lambda *_: self.edited())
        row.append(self.idle)
        row.append(Gtk.Label(label="s"))
        outer.append(row)

        # Auto-start: the bridge starts this routine whenever a window of this app opens (main.js
        # reports every new window; WindowOpened in dbus_bridge.py reads cfg["autoStart"]).
        self.auto = Gtk.CheckButton()
        self.auto_loading = False
        self.auto.connect("toggled", self._auto_toggled)
        outer.append(self.auto)
        self.error = Gtk.Label(xalign=0, wrap=True)
        self.error.add_css_class("bgi-error")
        outer.append(self.error)
        buttons = Gtk.Box(spacing=8)
        self.start_btn = Gtk.Button(label="Start")
        self.start_btn.add_css_class("suggested-action")
        self.start_btn.connect("clicked", lambda *_: self.start())
        close = Gtk.Button(label="Close")
        close.connect("clicked", lambda *_: self.win.close())
        buttons.append(self.start_btn)
        buttons.append(close)
        outer.append(buttons)
        win.set_child(outer)
        keys = Gtk.EventControllerKey()
        # Capture phase, ahead of the focused widget: Enter starts the routine (a focused dropdown
        # or button would take it otherwise), except in the steps box, where it's a new line.
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        win.add_controller(keys)
        win.connect("close-request", self._closing)

        self.fill_routines(cfg.get("lastRoutine", ""))
        self.fill_windows()
        win.present()

    def _on_key(self, _c, keyval, _code, _state):
        if keyval == 0xFF1B:  # Escape
            self.win.close()
            return True
        if keyval in (0xFF0D, 0xFF8D):  # Return, KP_Enter
            focus = self.win.get_focus()
            if focus is not None and (focus is self.steps or focus.is_ancestor(self.steps)):
                return False
            self.start()
            return True
        return False

    # ---- windows ----
    def fill_windows(self):
        prefer = self.cfg.get("lastProcess", "")
        selected = self.selected_window()
        keep = selected["id"] if selected else None
        self.wins = list(self.app.windows)
        while (child := self.listbox.get_first_child()) is not None:
            self.listbox.remove(child)
        for w in self.wins:
            w["wine"] = bool(w.get("pid")) and wine_app(w["pid"]) is not None
            label = f"{w['resourceClass']}  —  {w['caption']}" + ("   · Wine" if w["wine"] else "")
            self.listbox.append(Gtk.Label(label=label, xalign=0, ellipsize=3, margin_top=3, margin_bottom=3, margin_start=6))
        idx = None
        for i, w in enumerate(self.wins):
            if keep and w["id"] == keep:
                idx = i
        if idx is None:
            for i, w in enumerate(self.wins):
                if prefer and w["resourceClass"] == prefer:
                    idx = i
                    break
        if idx is None and self.wins:
            # Not the window you're in (row 0): you're switching away from the one to send to.
            idx = 1 if len(self.wins) > 1 and self.wins[0]["id"] == self.app.active_before_picker else 0
        if idx is not None:
            self.listbox.select_row(self.listbox.get_row_at_index(idx))
        self.validate()

    def selected_window(self):
        row = self.listbox.get_selected_row()
        return self.wins[row.get_index()] if row is not None and row.get_index() < len(self.wins) else None

    # ---- routines ----
    def fill_routines(self, prefer):
        names = [r["name"] for r in self.cfg["routines"]]
        idx = names.index(prefer) if prefer in names else 0
        self.loading = True
        self.routines.set_model(Gtk.StringList.new(names))
        self.routines.set_selected(idx)
        self.loading = False
        self.load_routine(idx)

    def _routine_chosen(self, *_):
        if not self.loading:
            self.load_routine(self.routines.get_selected())

    def load_routine(self, idx):
        r = self.cfg["routines"][idx]
        self.routine_idx = idx
        self.loading = True
        self.name.set_text(r["name"])
        self.steps.get_buffer().set_text(r["steps"])
        self.idle.set_value(int(r.get("idleSeconds", 3)))
        self.loading = False
        self.validate()

    def edited(self):
        if self.loading:
            return
        r = self.cfg["routines"][self.routine_idx]
        name = self.name.get_text().strip()
        buf = self.steps.get_buffer()
        r["steps"] = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        r["idleSeconds"] = int(self.idle.get_value())
        if name and name != r["name"]:
            auto = self.cfg.get("autoStart", {})
            for cls in [c for c, n in auto.items() if n == r["name"]]:
                auto[cls] = name  # auto-start follows the routine by its name
            r["name"] = name
            self.loading = True
            self.routines.set_model(Gtk.StringList.new([x["name"] for x in self.cfg["routines"]]))
            self.routines.set_selected(self.routine_idx)
            self.loading = False
        self.validate()
        self.app.save_soon()

    def new_routine(self):
        self.cfg["routines"].append({"name": f"New routine {len(self.cfg['routines']) + 1}", "steps": "press Space\nwait 60s",
                                     "idleSeconds": 3})
        self.fill_routines(self.cfg["routines"][-1]["name"])
        save_config(self.cfg)

    def delete_routine(self):
        if len(self.cfg["routines"]) <= 1:
            self.error.set_label("Keep at least one routine (edit this one instead).")
            return
        del self.cfg["routines"][self.routine_idx]
        self.fill_routines(self.cfg["routines"][min(self.routine_idx, len(self.cfg["routines"]) - 1)]["name"])
        save_config(self.cfg)

    def errors(self):
        r = self.cfg["routines"][self.routine_idx]
        errs = list(L.plan(L.parse(r["steps"]), "switch").errors)
        w = self.selected_window()
        if w is None:
            errs.insert(0, "Pick the window to send to.")
        return errs

    def _auto_toggled(self, button):
        if self.auto_loading:
            return
        w = self.selected_window()
        if w is None:
            return
        cls = w["resourceClass"].lower()
        auto = self.cfg.setdefault("autoStart", {})
        name = self.cfg["routines"][self.routine_idx]["name"]
        if button.get_active():
            auto[cls] = name
        elif auto.get(cls) == name:
            del auto[cls]
        save_config(self.cfg)

    def _update_auto(self):
        w = self.selected_window()
        name = self.cfg["routines"][self.routine_idx]["name"]
        self.auto_loading = True
        if w is None:
            self.auto.set_label("Start this routine by itself when the app opens")
            self.auto.set_active(False)
            self.auto.set_sensitive(False)
        else:
            cls = w["resourceClass"]
            self.auto.set_label(f"Start this routine by itself whenever {cls} opens")
            self.auto.set_active(self.cfg.get("autoStart", {}).get(cls.lower()) == name)
            self.auto.set_sensitive(True)
        self.auto_loading = False

    def validate(self):
        r = self.cfg["routines"][self.routine_idx]
        self._update_auto()
        errs = self.errors()
        shown = errs[:2] + ([f"(+{len(errs) - 2} more)"] if len(errs) > 2 else [])
        self.error.set_label("\n".join(shown))
        self.start_btn.set_sensitive(not errs)

    def start(self):
        if self.errors():
            self.validate()
            return
        w = self.selected_window()
        r = self.cfg["routines"][self.routine_idx]
        self.cfg["lastRoutine"], self.cfg["lastProcess"] = r["name"], w["resourceClass"]
        save_config(self.cfg)
        self.win.close()
        self.app.start_routine(w, dict(r))

    def _closing(self, *_):
        save_config(self.cfg)
        self.app.picker = None
        GLib.idle_add(self.app.maybe_quit)
        return False


class BackgroundInputApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.cfg = None
        self.picker = None
        self.overlay = None
        self.windows, self.windows_known = [], False
        self.active_id = ""
        self.active_before_picker = ""
        self.request = ""
        self.active_run = None          # {runner, thread, stop, name, target, sender}
        self.kwin = None
        self._save_pending = False
        self.report_path = None  # --report: where to write how the routine ended (tests)

    # ---- lifecycle ----
    def do_startup(self):
        Gtk.Application.do_startup(self)
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        from gi.repository import Gdk
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.cfg = load_config()
        conn = self.get_dbus_connection()
        if conn:
            node = Gio.DBusNodeInfo.new_for_xml(KWIN_XML)
            conn.register_object(KWIN_PATH, node.interfaces[0], self._on_kwin_call, None, None)
            self.kwin = KWinScript(conn)
            self.kwin.load()
        self.hold()  # released in maybe_quit

    def do_shutdown(self):
        if self.active_run:
            self._stop_now("stopped")
        if self.kwin:
            self.kwin.unload()
        Gtk.Application.do_shutdown(self)

    def do_command_line(self, command_line):
        try:
            args = parse_args(command_line.get_arguments()[1:])
        except SystemExit:  # bad arguments (argparse printed why); keep a running routine going
            return 1
        if args.target:
            if args.auto and self.active_run and not self.active_run["runner"].finished:
                return 0  # auto-start for a second window of the app: one routine at a time
            self._start_when_listed(args, time.monotonic() + (15 if args.auto else 5))
        elif self.active_run and not self.active_run["runner"].finished:
            self.stop_routine("stopped")
        else:
            self.show_picker()
        return 0

    def _start_when_listed(self, args, deadline):
        """--target: start a routine without the picker, once KWin has listed the windows."""
        window = next((w for w in self.windows if w["resourceClass"].lower() == args.target.lower()), None)
        if window is None and time.monotonic() < deadline:
            # KWin hasn't listed the windows yet, or (auto-start) the app's window is still opening.
            GLib.timeout_add(100, self._start_when_listed, args, deadline)
            return False
        routine = next((dict(r) for r in self.cfg["routines"] if r["name"] == args.routine), None) if args.routine else None
        if args.steps is not None:
            routine = {"name": args.routine or "Routine", "steps": args.steps.replace("\\n", "\n"),
                       "idleSeconds": args.idle}
        problem = ("no window of " + args.target) if window is None else ("no routine " + str(args.routine)) if routine is None else ""
        if not problem:
            errs = L.plan(L.parse(routine["steps"]), "switch").errors
            problem = problem or (errs[0] if errs else "")
        if problem:
            log_error(f"--target {args.target}: {problem}")
            if args.report:
                Path(args.report).write_text(json.dumps({"why": problem}), encoding="utf-8")
            self.maybe_quit()
            return False
        self.report_path = args.report
        self.start_routine(window, routine)
        return False

    def maybe_quit(self):
        if not self.picker and not self.active_run and not self.overlay:
            self.release()
        return False

    # ---- KWin ----
    def _on_kwin_call(self, _conn, _sender, _path, _iface, method, params, invocation):
        if method == "Windows":
            data, active = params.unpack()
            try:
                self.windows = json.loads(data)
                first = not self.windows_known
                self.windows_known = True
            except ValueError:
                first = False
            self.active_id = active
            if first and self.picker and not self.active_before_picker:
                self.active_before_picker = active  # the window you were in when the picker opened
            if self.picker and not self.picker.wins:
                self.picker.fill_windows()
            invocation.return_value(None)
        elif method == "Active":
            self.active_id = params.unpack()[0]
            invocation.return_value(None)
        elif method == "TakeRequest":
            req, self.request = self.request, ""
            invocation.return_value(GLib.Variant("(s)", (req,)))

    def request_activation(self, wid):
        self.request = wid

    # ---- picker ----
    def show_picker(self):
        if self.picker:
            self.picker.win.present()
            return
        self.active_before_picker = self.active_id
        self.picker = Picker(self, self.cfg)

    def save_soon(self):
        if not self._save_pending:
            self._save_pending = True

            def save():
                self._save_pending = False
                save_config(self.cfg)
                return False
            GLib.timeout_add(600, save)

    # ---- running ----
    def start_routine(self, window, routine):
        if self.active_run:
            self._stop_now("replaced")
        from idle import IdleWatch
        from joystick import shared_watch
        idle_ms = max(1, int(routine.get("idleSeconds", 3))) * 1000
        plan = L.plan(L.parse(routine["steps"]), "switch")
        idle_watch = IdleWatch(idle_ms)
        wine = wine_app(window["pid"]) if window.get("pid") else None
        sender = WineSwitchSender(self, wine) if wine else SwitchSender(self, window["id"])
        runner = Runner(plan, sender, AppDesktop(self, window["id"], idle_watch, shared_watch()), mode="switch",
                        idle_ms=idle_ms)
        stop = threading.Event()
        self.active_run = {"runner": runner, "stop": stop, "name": routine["name"], "target": window["resourceClass"],
                           "target_id": window["id"],
                    "sender": sender, "why": "stopped"}
        if self.overlay:
            self.overlay.close()
        self.overlay = Overlay(self, self.cfg)
        run = self.active_run
        run["thread"] = threading.Thread(target=self._worker, args=(run,), daemon=True)
        run["thread"].start()
        run["timer"] = GLib.timeout_add(250, self._refresh)
        self._refresh()

    def _worker(self, run):
        runner, stop = run["runner"], run["stop"]
        try:
            runner.status = "starting"
            run["sender"].start()
            last = None
            while not stop.is_set():
                delay = runner.step()
                last = self._trace(run, runner, delay, last)
                if delay is None:
                    break
                # Never asleep for long: between bursts the runner follows you in and out of the
                # window (your input there moves the next burst back).
                stop.wait(min(delay, Runner.IDLE_POLL_MS) / 1000)
        except Exception as e:  # noqa: BLE001 - shown in the overlay and logged
            log_error("routine failed: " + "".join(traceback.format_exception(e)))
            runner.why = f"couldn't run: {e}"
        runner.stop(run["why"])
        try:
            run["sender"].close()
        except Exception:  # noqa: BLE001
            pass
        GLib.idle_add(self._finished, run)

    def _trace(self, run, runner, delay, last):
        """One log line whenever the routine's state changes (focus, idle, what it's waiting for,
        a burst sent): enough to see afterwards why a burst went or didn't, without a line every
        250 ms."""
        import re
        desk = runner.desktop
        focused = desk.target_active()
        idle = desk.idle_ms()
        kind = re.sub(r"\d+", "#", runner.status)
        sig = (focused, idle >= runner.idle_ms, kind, runner.sent)
        if sig != last:
            since = "-" if runner.waiting_since is None else f"{runner.clock() - runner.waiting_since:.1f}s ago"
            log_error(f"trace {run['name']}: focused={focused} idle={'inf' if idle == float('inf') else int(idle)}ms "
                      f"waiting_since={since} next={delay}ms sent={runner.sent} | {runner.status_line()}")
        return sig

    def _refresh(self):
        run = self.active_run
        if not run or not self.overlay:
            return False
        self.overlay.update(run["name"], run["target"], run["runner"], self.active_id == run["target_id"])
        return True

    def stop_routine(self, why):
        if self.active_run:
            self.active_run["why"] = why
            self.active_run["stop"].set()

    def _stop_now(self, why):
        run = self.active_run
        self.stop_routine(why)
        run["thread"].join(3)
        self._finished(run)

    def _finished(self, run):
        if self.active_run is not run:
            return False
        GLib.source_remove(run["timer"])
        if self.report_path:
            runner = run["runner"]
            active = next((w["resourceClass"] for w in self.windows if w["id"] == self.active_id), "")
            Path(self.report_path).write_text(json.dumps({
                "why": runner.why, "sent": runner.sent, "lastLine": runner.last_line, "activeAfter": active}), encoding="utf-8")
            self.report_path = None
        if self.overlay:
            self.overlay.update(run["name"], run["target"], run["runner"], self.active_id == run["target_id"])
        self.active_run = None

        def close():
            if self.overlay and not self.active_run:
                self.overlay.close()
                self.overlay = None
            self.maybe_quit()
            return False
        GLib.timeout_add(2500, close)
        return False


def parse_args(argv):
    import argparse
    p = argparse.ArgumentParser(prog="background_input.py", description="Background input: the picker, or stop the running routine.")
    p.add_argument("--toggle", action="store_true", help="the picker, or stop the running routine (the default)")
    p.add_argument("--target", help="start without the picker: the first window of this app (KWin resource class)")
    p.add_argument("--routine", help="with --target: a saved routine's name")
    p.add_argument("--steps", help="with --target: the routine's steps instead (\\n or ; between steps)")
    p.add_argument("--idle", type=int, default=3, help="switch: seconds without input from you before each burst")
    p.add_argument("--report", help="write how the routine ended to this file (JSON)")
    p.add_argument("--auto", action="store_true",
                   help="started because the app opened (auto-start): leave a running routine alone, "
                        "wait for the app's window")
    return p.parse_args(argv)


def main():
    app = BackgroundInputApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
