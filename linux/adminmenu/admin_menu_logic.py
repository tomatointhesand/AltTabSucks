"""
Pure logic for the admin menu (admin_menu.py), Plasma's take on Windows' Win+X menu: its entries,
their keys (the same letters as Windows, so the muscle memory carries over: Win+X, U, S sleeps),
and what each one runs. No GTK: tested by tests/test_admin_menu.py.

A label marks its key with "_" before the letter Windows underlines; an entry whose letter isn't in
its label (Installed apps is F on Windows) shows the key beside it instead. Each action has a list
of commands to try in order: the first whose program is installed is used, and an entry with none
installed is left out (Disk Management without KDE Partition Manager, say). Windows' Mobility
Center has no Plasma counterpart and isn't here.
"""

import html
import shutil

SEPARATOR = None
POWER = "power"  # the "Shut down or sign out" submenu

MAIN = [
    ("Installed apps", "f", "installedApps"),
    ("P_ower Options", "o", "powerOptions"),
    ("Event _Viewer", "v", "eventViewer"),
    ("S_ystem", "y", "system"),
    ("Device _Manager", "m", "deviceManager"),
    ("Net_work Connections", "w", "networkConnections"),
    ("Dis_k Management", "k", "diskManagement"),
    ("Computer Mana_gement", "g", "computerManagement"),
    ("Term_inal", "i", "terminal"),
    ("Terminal (_Admin)", "a", "terminalAdmin"),
    SEPARATOR,
    ("_Task Manager", "t", "taskManager"),
    ("Setti_ngs", "n", "settings"),
    ("File _Explorer", "e", "fileExplorer"),
    ("_Search", "s", "search"),
    ("_Run", "r", "run"),
    SEPARATOR,
    ("Sh_ut down or sign out", "u", POWER),
    ("_Desktop", "d", "desktop"),
]

POWER_MENU = [
    ("S_ign out", "i", "signOut"),
    ("_Sleep", "s", "sleep"),
    ("_Hibernate", "h", "hibernate"),
    ("Sh_ut down", "u", "shutDown"),
    ("_Restart", "r", "restart"),
]


def _gdbus(dest, path, method, *args):
    return ["gdbus", "call", "--session", "--dest", dest, "--object-path", path, "--method", method, *args]


_PLASMA_SHUTDOWN = "org.kde.Shutdown"
_KRUNNER = _gdbus("org.kde.krunner", "/App", "org.kde.krunner.App.display")

COMMANDS = {
    "installedApps": [["plasma-discover", "--mode", "Installed"]],
    "powerOptions": [["systemsettings", "kcm_powerdevilprofilesconfig"]],
    "eventViewer": [["kjournaldbrowser"], ["konsole", "-e", "journalctl", "-b", "-e"]],
    "system": [["systemsettings", "kcm_about-distro"], ["kinfocenter"]],
    "deviceManager": [["kinfocenter", "kcm_pci"]],
    "networkConnections": [["systemsettings", "kcm_networkmanagement"]],
    "diskManagement": [["partitionmanager"], ["gnome-disks"]],
    "computerManagement": [["kinfocenter"]],
    "terminal": [["konsole"]],
    "terminalAdmin": [["konsole", "-e", "sudo", "-i"]],
    "taskManager": [["plasma-systemmonitor"], ["ksysguard"]],
    "settings": [["systemsettings"]],
    "fileExplorer": [["dolphin"]],
    "search": [_KRUNNER],
    "run": [_KRUNNER],
    "desktop": [_gdbus("org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component.invokeShortcut",
                       "Show Desktop")],
    # Plasma's own logout/shutdown/reboot: apps are asked to close and the session is saved, no
    # confirmation dialog (like Windows' menu).
    "signOut": [_gdbus("org.kde.Shutdown", "/Shutdown", _PLASMA_SHUTDOWN + ".logout")],
    "sleep": [["systemctl", "suspend"]],
    "hibernate": [["systemctl", "hibernate"]],
    "shutDown": [_gdbus("org.kde.Shutdown", "/Shutdown", _PLASMA_SHUTDOWN + ".logoutAndShutdown")],
    "restart": [_gdbus("org.kde.Shutdown", "/Shutdown", _PLASMA_SHUTDOWN + ".logoutAndReboot")],
}


def command_for(action, which=shutil.which):
    """The command to run for an action: the first candidate whose program is installed, or None."""
    for argv in COMMANDS.get(action, []):
        if which(argv[0]):
            return list(argv)
    return None


def entries(level, which=shutil.which, can_hibernate=False):
    """The menu as shown: (label, key, action) and SEPARATOR, unavailable entries left out (and with
    them any separator left at an end or doubled). level: "main" or POWER."""
    out = []
    for e in (MAIN if level == "main" else POWER_MENU):
        if e is SEPARATOR:
            if out and out[-1] is not SEPARATOR:
                out.append(e)
            continue
        action = e[2]
        if action == "hibernate" and not can_hibernate:
            continue
        if action != POWER and command_for(action, which) is None:
            continue
        out.append(e)
    while out and out[-1] is SEPARATOR:
        out.pop()
    return out


def action_for_key(shown, char):
    """The action an entry's key picks in a menu as shown, or None."""
    char = (char or "").lower()
    for e in shown:
        if e is not SEPARATOR and e[1] == char:
            return e[2]
    return None


def markup(label, key):
    """(Pango markup with the key's letter underlined, the key to show beside it or "")."""
    i = label.find("_")
    if i < 0 or i + 1 >= len(label):
        return html.escape(label), key.upper()
    return (html.escape(label[:i]) + "<u>" + html.escape(label[i + 1]) + "</u>" + html.escape(label[i + 2:]),
            "")


def can_hibernate_answer(reply):
    """From logind's CanHibernate reply as gdbus prints it, e.g. "('yes',)"."""
    return any(f"'{v}'" in (reply or "") for v in ("yes", "challenge"))


# ---- rofi script mode (admin_menu.py) ------------------------------------------------------------
# rofi runs admin_menu.py for each list it shows: ROFI_RETV says why (0 first call, 1 an entry
# picked with Enter or a click, 10-28 custom key 1-19), ROFI_INFO is the picked row's action and
# ROFI_DATA which list was showing. Custom keys 1-18 are the menu's letters (HOT_KEYS), 19 is Esc.

HOT_KEYS = sorted({e[1] for e in MAIN + POWER_MENU if e is not SEPARATOR})
ESC_RETV = 28
assert len(HOT_KEYS) <= 18, "rofi has 19 custom keys, one of them Esc"
# Letters no entry uses do nothing (as on Windows) rather than type into rofi's hidden filter.
UNUSED_KEYS = [c for c in "abcdefghijklmnopqrstuvwxyz0123456789" if c not in HOT_KEYS] + ["space"]


def step(level, retv, info, shown_for):
    """What one script call does: ("show", level, selected row or None), ("run", action) or
    ("quit",). shown_for(level) -> that list as shown (entries())."""
    level = level if level in ("main", POWER) else "main"
    if retv == 0:
        return ("show", "main", None)
    if retv == ESC_RETV:
        # Back to the main list (on its first row: rofi 2.1 ignores new-selection after a custom key).
        return ("show", "main", None) if level == POWER else ("quit",)
    if retv == 1:
        action = info or None
    elif 10 <= retv < 10 + len(HOT_KEYS):
        action = action_for_key(shown_for(level), HOT_KEYS[retv - 10])
    else:
        action = None
    if action is None:
        return ("show", level, "keep")
    if action == POWER:
        return ("show", POWER, None)
    return ("run", action)


def rofi_rows(shown):
    """The rows rofi shows: Pango markup, with the action as the row's info. Separators are left
    out (rofi has no unselectable divider that arrow keys skip)."""
    out = []
    for e in shown:
        if e is SEPARATOR:
            continue
        text, beside = markup(e[0], e[1])
        if e[2] == POWER:
            text += "  ›"
        elif beside:
            text += f"  <span alpha='55%'>{beside}</span>"
        out.append(f"{text}\0info\x1f{e[2]}")
    return out
