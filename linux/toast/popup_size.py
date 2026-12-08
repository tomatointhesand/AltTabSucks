"""
The tab search popup's size (TabSearchWindow in alttabsucks_toast.py): dragged by its edges and
corners, kept in $XDG_CONFIG_HOME/alttabsucks/tab-search-size.json as the size of its result list,
and fitted to the monitor each time it opens. Windows keeps its own popup's size in
%LOCALAPPDATA%\\AltTabSucks\\tab-search-size.json (lib/tab-search.ahk).
"""

import json
import os
from pathlib import Path

DEFAULT = (760, 440)
MINIMUM = (420, 160)
# Room the rest of the popup (padding, search box, hint line) and a margin take around the list.
CHROME = (80, 200)


def size_path() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "alttabsucks" / "tab-search-size.json"


def load(path: Path = None):
    """(width, height) of the list, as last saved, or the default."""
    try:
        data = json.loads((path or size_path()).read_text(encoding="utf-8"))
        w, h = int(data["width"]), int(data["height"])
        return (w, h) if w > 0 and h > 0 else DEFAULT
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT


def save(width: int, height: int, path: Path = None):
    path = path or size_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"width": int(width), "height": int(height)}), encoding="utf-8")
    tmp.replace(path)


def fit(width, height, monitor_w, monitor_h):
    """The list size to use on a monitor: at least MINIMUM, and the whole popup on the monitor."""
    max_w = max(MINIMUM[0], monitor_w - CHROME[0])
    max_h = max(MINIMUM[1], monitor_h - CHROME[1])
    return (int(min(max(width, MINIMUM[0]), max_w)), int(min(max(height, MINIMUM[1]), max_h)))
