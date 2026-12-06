#!/usr/bin/env python3
"""
The admin menu: Plasma's take on Windows' Win+X menu (Meta+X in the starter set; the bridge's
ToggleAdminMenu runs this for adminMenu() hotkeys). Bottom-left of the monitor you're on, above the
panel; the same letters as Windows pick an entry (Meta+X, U, S sleeps; U, U shuts down; U, I signs
out), as do the arrow keys and Enter or a click. "Shut down or sign out" opens its own list beside
it (Right/Enter/U; Left or Esc goes back). Esc, a click anywhere else, or the hotkey again closes
it. Entries and commands are in admin_menu_logic.py.

  admin_menu.py [--desktop JSON]   JSON: {"activeOutput": connector}, from main.js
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

import admin_menu_logic as L  # noqa: E402

CSS = b"""
window.am-backdrop { background: transparent; }
window.am-menu { background: transparent; }
.am-panel { background: rgba(32,32,32,0.98); color: #efefef; border: 1px solid #5a5a5a; border-radius: 8px; padding: 4px; }
.am-panel list { background: transparent; }
.am-panel row { padding: 5px 14px; border-radius: 4px; min-width: 230px; }
.am-panel row:hover { background: rgba(255,255,255,0.08); }
.am-panel row:selected, .am-panel row:focus { background: #2f6fbf; color: #ffffff; }
.am-panel row.am-sep { padding: 0; min-height: 0; }
.am-key { color: #9a9a9a; }
.am-panel row:selected .am-key { color: #e0e0e0; }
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
    path = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "alttabsucks" / "admin-menu.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def can_hibernate():
    try:
        out = subprocess.run(["gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
                              "--object-path", "/org/freedesktop/login1",
                              "--method", "org.freedesktop.login1.Manager.CanHibernate"],
                             capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return L.can_hibernate_answer(out)


def run_detached(argv, token=""):
    env = dict(os.environ)
    env.pop("LD_PRELOAD", None)  # ours, for gtk4-layer-shell: not for what we start
    if token:
        env["XDG_ACTIVATION_TOKEN"] = token  # lets KWin give the new window focus
    try:
        subprocess.Popen(argv, env=env, start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log_error(f"couldn't run {argv}: {e}")


def parse_args(argv):
    p = argparse.ArgumentParser(prog="admin_menu.py")
    p.add_argument("--desktop", default="", help="main.js's report (JSON)")
    return p.parse_args(argv)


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

    def monitors():
        mons = Gdk.Display.get_default().get_monitors()
        return {(m.get_connector() or ""): m for m in (mons.get_item(i) for i in range(mons.get_n_items()))}

    class AdminMenu(Gtk.Application):
        def __init__(self):
            super().__init__(application_id="org.alttabsucks.AdminMenu", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
            self.menu = None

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
            if self.menu:
                self.menu.close()
                return 0
            try:
                desktop = json.loads(args.desktop) if args.desktop else {}
            except ValueError:
                desktop = {}
            self.hold()
            self.menu = Menu(self, desktop.get("activeOutput", ""))
            return 0

    class Menu:
        def __init__(self, app, active_output):
            self.app = app
            self.can_hibernate = can_hibernate()
            mons = monitors()
            self.backdrops = []
            for m in mons.values():  # a click anywhere else closes the menu
                b = Gtk.Window(application=app, decorated=False, title="AltTabSucks admin menu backdrop")
                b.add_css_class("am-backdrop")
                LS.init_for_window(b)
                LS.set_layer(b, LS.Layer.TOP)
                LS.set_namespace(b, "alttabsucks-admin-menu-backdrop")
                LS.set_monitor(b, m)
                LS.set_exclusive_zone(b, -1)
                LS.set_keyboard_mode(b, LS.KeyboardMode.NONE)
                for edge in (LS.Edge.TOP, LS.Edge.BOTTOM, LS.Edge.LEFT, LS.Edge.RIGHT):
                    LS.set_anchor(b, edge, True)
                click = Gtk.GestureClick(button=0)
                click.connect("pressed", lambda *_: self.close())
                b.add_controller(click)
                b.present()
                self.backdrops.append(b)

            win = Gtk.Window(application=app, decorated=False, title="Admin menu")
            win.add_css_class("am-menu")
            LS.init_for_window(win)
            LS.set_layer(win, LS.Layer.OVERLAY)
            LS.set_namespace(win, "alttabsucks-admin-menu")
            if active_output in mons:
                LS.set_monitor(win, mons[active_output])
            LS.set_keyboard_mode(win, LS.KeyboardMode.EXCLUSIVE)
            LS.set_anchor(win, LS.Edge.BOTTOM, True)
            LS.set_anchor(win, LS.Edge.LEFT, True)
            LS.set_margin(win, LS.Edge.BOTTOM, 6)
            LS.set_margin(win, LS.Edge.LEFT, 6)
            self.win = win

            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            self.main_shown = L.entries("main", can_hibernate=self.can_hibernate)
            self.main_list, self.main_panel = self._list(self.main_shown)
            box.append(self.main_panel)
            self.power_shown = L.entries(L.POWER, can_hibernate=self.can_hibernate)
            self.power_list, self.power_panel = self._list(self.power_shown)
            self.power_panel.set_valign(Gtk.Align.END)
            self.power_panel.set_visible(False)
            box.append(self.power_panel)
            win.set_child(box)

            keys = Gtk.EventControllerKey()
            keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)  # ahead of the list's own keys
            keys.connect("key-pressed", self.on_key)
            win.add_controller(keys)
            win.present()
            self.main_list.grab_focus()

        def _list(self, shown):
            lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.BROWSE)
            for e in shown:
                row = Gtk.ListBoxRow()
                if e is L.SEPARATOR:
                    row.set_child(Gtk.Separator())
                    row.set_selectable(False)
                    row.set_activatable(False)
                    row.set_focusable(False)
                    row.add_css_class("am-sep")
                else:
                    text, beside = L.markup(e[0], e[1])
                    h = Gtk.Box(spacing=12)
                    label = Gtk.Label(xalign=0, hexpand=True)
                    label.set_markup(text)
                    h.append(label)
                    tail = "›" if e[2] == L.POWER else beside
                    if tail:
                        t = Gtk.Label(label=tail)
                        t.add_css_class("am-key")
                        h.append(t)
                    row.set_child(h)
                    row.set_name("action:" + e[2])
                lb.append(row)
            lb.connect("row-activated", lambda _lb, row: self.pick(self._action(row)))
            panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            panel.add_css_class("am-panel")
            panel.append(lb)
            first = next((r for r in self._rows(lb) if r.get_selectable()), None)
            if first:
                lb.select_row(first)
            return lb, panel

        @staticmethod
        def _action(row):
            name = row.get_name() or ""
            return name[len("action:"):] if name.startswith("action:") else None

        @staticmethod
        def _rows(lb):
            i, out = 0, []
            while (r := lb.get_row_at_index(i)) is not None:
                out.append(r)
                i += 1
            return out

        def _select(self, lb, action):
            for r in self._rows(lb):
                if self._action(r) == action:
                    lb.select_row(r)
                    r.grab_focus()

        def power_open(self):
            return self.power_panel.get_visible()

        def open_power(self):
            self._select(self.main_list, L.POWER)
            self.power_panel.set_visible(True)
            first = next((r for r in self._rows(self.power_list) if r.get_selectable()), None)
            if first:
                self.power_list.select_row(first)
                first.grab_focus()

        def close_power(self):
            self.power_panel.set_visible(False)
            self._select(self.main_list, L.POWER)

        def on_key(self, _c, keyval, _code, _state):
            if keyval == Gdk.KEY_Escape:
                self.close_power() if self.power_open() else self.close()
                return True
            if keyval in (Gdk.KEY_Left, Gdk.KEY_KP_Left) and self.power_open():
                self.close_power()
                return True
            if keyval in (Gdk.KEY_Right, Gdk.KEY_KP_Right) and not self.power_open():
                row = self.main_list.get_selected_row()
                if row is not None and self._action(row) == L.POWER:
                    self.open_power()
                return True
            ch = chr(Gdk.keyval_to_unicode(keyval) or 0)
            if ch.isalpha():
                shown = self.power_shown if self.power_open() else self.main_shown
                action = L.action_for_key(shown, ch)
                if action:
                    self.pick(action)
                return True  # a letter that isn't an entry's does nothing, as on Windows
            return False  # arrows, Enter, Tab: the list's own

        def pick(self, action):
            if not action:
                return
            if action == L.POWER:
                self.open_power()
                return
            argv = L.command_for(action)
            if not argv:
                log_error(f"nothing installed for {action}")
                self.close()
                return
            token = ""
            try:
                ctx = Gdk.Display.get_default().get_app_launch_context()
                token = ctx.get_startup_notify_id(None, []) or ""
            except Exception:  # noqa: BLE001 - only focus for the new window depends on it
                pass
            self.close()
            # Once the menu is gone and its keyboard grab with it, so focus can go to what opens.
            GLib.timeout_add(80, lambda: run_detached(argv, token) and False)

        def close(self):
            if self.app.menu is not self:
                return
            self.app.menu = None
            for w in self.backdrops + [self.win]:
                w.destroy()
            self.backdrops = []
            GLib.timeout_add(500, lambda: self.app.release() and False)

    return AdminMenu().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
