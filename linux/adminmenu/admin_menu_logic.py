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
