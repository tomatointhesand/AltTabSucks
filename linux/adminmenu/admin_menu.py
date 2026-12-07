#!/usr/bin/env python3
"""
The admin menu: Plasma's take on Windows' Win+X menu (Meta+X in the starter set; the bridge's
ToggleAdminMenu runs this for adminMenu() hotkeys), drawn by rofi (a C launcher with native Wayland
support: it opens fast with nothing kept running, which a Python/GTK window couldn't). Bottom-left,
above the panel; the same letters as Windows pick an entry (Meta+X, U, S sleeps; U, U shuts down;
U, I signs out), as do the arrow keys and Enter or a click. "Shut down or sign out" shows its own
list in the same window; Esc goes back from it, and closes the menu from the main list, as does a
click elsewhere or the hotkey again. Entries, keys and commands: admin_menu_logic.py.

Two roles in one file:
  admin_menu.py [--desktop JSON]   from the bridge: start rofi, or close the menu if it's open
  (ROFI_RETV set)                  rofi's script mode: print the list to show, or run the pick
"""

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import admin_menu_logic as L  # noqa: E402

THEME = HERE / "admin-menu.rasi"


def _runtime_dir():
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")


PID_FILE = _runtime_dir() / "alttabsucks-admin-menu.pid"


def log_error(msg):
    path = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "alttabsucks" / "admin-menu.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def rofi_argv():
    argv = ["rofi", "-no-config", "-theme", str(THEME), "-pid", str(PID_FILE),
            "-modes", f"admin:{Path(__file__).resolve()}", "-show", "admin",
            # Esc is custom key 19 (back from the power list), so it isn't rofi's own cancel.
            "-kb-cancel", "Control+g,Control+bracketleft",
            # Unused letters do nothing rather than type into the (hidden) filter.
            "-kb-clear-line", ",".join(["Control+w"] + L.UNUSED_KEYS)]
    for i in range(1, 20):
        argv += [f"-kb-custom-{i}", ""]  # rofi's defaults (Alt+1...) off, then ours:
    for i, k in enumerate(L.HOT_KEYS, start=1):
        argv[argv.index(f"-kb-custom-{i}") + 1] = k
    argv[argv.index("-kb-custom-19") + 1] = "Escape"
    # Arrow keys only move the selection (rofi's defaults also move the filter's cursor).
    argv += ["-kb-move-char-back", "Control+b", "-kb-move-char-forward", "Control+f"]
    return argv


def running_pid():
    try:
        pid = int(PID_FILE.read_text().strip())
        if "rofi" in Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace"):
            return pid
    except (OSError, ValueError):
        pass
    return None


def launch():
    pid = running_pid()
    if pid:  # the hotkey again: close it
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        return 0
    if not shutil.which("rofi"):
        msg = "The admin menu needs rofi: sudo pacman -S rofi"
        log_error(msg)
        if shutil.which("notify-send"):
            subprocess.run(["notify-send", "-a", "AltTabSucks", "Admin menu", msg], check=False)
        return 1
    env = dict(os.environ)
    env.pop("LD_PRELOAD", None)
    os.execvpe("rofi", rofi_argv(), env)


def can_hibernate():
    try:
        out = subprocess.run(["gdbus", "call", "--system", "--dest", "org.freedesktop.login1",
                              "--object-path", "/org/freedesktop/login1",
                              "--method", "org.freedesktop.login1.Manager.CanHibernate"],
                             capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return L.can_hibernate_answer(out)


def run_detached(argv):
    try:
        subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log_error(f"couldn't run {argv}: {e}")


def script_step():
    level = os.environ.get("ROFI_DATA", "main")
    try:
        retv = int(os.environ.get("ROFI_RETV", "0"))
    except ValueError:
        retv = 0
    hibernate = {}

    def shown_for(lv):
        if lv == L.POWER and "v" not in hibernate:
            hibernate["v"] = can_hibernate()
        return L.entries(lv, can_hibernate=hibernate.get("v", False))

    result = L.step(level, retv, os.environ.get("ROFI_INFO", ""), shown_for)
    if result[0] == "quit":
        return 0
    if result[0] == "run":
        argv = L.command_for(result[1])
        if argv:
            run_detached(argv)
        else:
            log_error(f"nothing installed for {result[1]}")
        return 0  # no rows: rofi closes
    _, lv, selected = result
    out = sys.stdout
    out.write("\0use-hot-keys\x1ftrue\n")
    out.write("\0markup-rows\x1ftrue\n")
    out.write("\0no-custom\x1ftrue\n")
    out.write(f"\0data\x1f{lv}\n")
    out.write("\0message\x1f" + ("Shut down or sign out" if lv == L.POWER else "") + "\n")
    if selected == "keep":  # a letter that picks nothing: the list stays as it is
        out.write("\0keep-selection\x1ftrue\n")
    for row in L.rofi_rows(shown_for(lv)):
        out.write(row + "\n")
    return 0


def main():
    if "ROFI_RETV" in os.environ:
        return script_step()
    return launch()


if __name__ == "__main__":
    sys.exit(main())
