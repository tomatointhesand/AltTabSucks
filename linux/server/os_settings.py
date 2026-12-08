"""
The Hotkeys page's stored settings (GET/POST /settings), kept in
$XDG_CONFIG_HOME/alttabsucks/settings.json. The startup manager's on/off isn't stored here: it is
whether its service is enabled (installer.sh startup-enabled). Windows keeps the same file under
%LOCALAPPDATA%\\AltTabSucks (Server/OsSettings.ps1).

  tabSearchMonitor   which monitor the tab search popup opens on:
                       mouse     the one the mouse pointer is on (the default)
                       primary   the primary monitor (Plasma's output priority)
                       browser   the browser window's, when a browser window is in front; else the
                                 mouse's
"""

import json
import os
from pathlib import Path

TAB_SEARCH_MONITORS = ("primary", "mouse", "browser")
DEFAULTS = {"tabSearchMonitor": "mouse"}


def settings_path() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "alttabsucks" / "settings.json"


def load(path: Path = None) -> dict:
    """The stored settings over the defaults; unreadable or unknown values give the default."""
    out = dict(DEFAULTS)
    try:
        data = json.loads((path or settings_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if isinstance(data, dict) and data.get("tabSearchMonitor") in TAB_SEARCH_MONITORS:
        out["tabSearchMonitor"] = data["tabSearchMonitor"]
    return out


def save(changes: dict, path: Path = None):
    path = path or settings_path()
    current = load(path)
    current.update(changes)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
    tmp.replace(path)


POST_HELP = 'expected {"startupManager": true|false} and/or {"tabSearchMonitor": "primary"|"mouse"|"browser"}'


def parse_post(body):
    """A POST /settings body -> (startupManager bool or None, stored changes dict, error or None)."""
    if not isinstance(body, dict):
        return None, {}, POST_HELP
    startup = body.get("startupManager")
    changes = {}
    if "startupManager" in body and not isinstance(startup, bool):
        return None, {}, POST_HELP
    if "tabSearchMonitor" in body:
        if body["tabSearchMonitor"] not in TAB_SEARCH_MONITORS:
            return None, {}, POST_HELP
        changes["tabSearchMonitor"] = body["tabSearchMonitor"]
    if startup is None and not changes:
        return None, {}, POST_HELP
    return startup, changes, None
