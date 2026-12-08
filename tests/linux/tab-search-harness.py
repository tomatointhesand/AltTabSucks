#!/usr/bin/env python3
"""
Shows the real tab search popup (linux/toast/alttabsucks_toast.py's TabSearchWindow) with made-up
results and no server, for checking its mouse handling on the test VM's desktop: resizing by its
edges, single click to open, ✕ to close a tab. What it would send to the server goes to the log
file (one JSON line per POST), as does the popup's list size after each resize.

  LD_PRELOAD=/usr/lib/libgtk4-layer-shell.so python3 tab-search-harness.py LOG
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "linux" / "toast"))

import alttabsucks_toast as T  # noqa: E402
from gi.repository import GLib, Gtk  # noqa: E402

LOG = Path(sys.argv[1])
DATA = {"showProfile": False, "sections": [
    {"category": "tabs", "items": [
        {"kind": "tab", "profile": "P", "windowId": 1, "tabId": 11, "title": "First tab", "url": "https://one.example/"},
        {"kind": "tab", "profile": "P", "windowId": 1, "tabId": 12, "title": "Second tab", "url": "https://two.example/"},
    ]},
    {"category": "bookmarks", "items": [
        {"kind": "bookmark", "profile": "P", "title": "A bookmark", "url": "https://bm.example/"},
    ]},
]}


def log(entry):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def main():
    app = Gtk.Application(application_id="org.alttabsucks.TabSearchHarness")

    def activate(_app):
        # Launched over SSH, the popup can lose focus to whatever was in front (no activation
        # token), and losing focus closes it: here it's only logged.
        T.TabSearchWindow._on_active_changed = lambda self, *a: log({"active": self.win.is_active()})
        on_key = T.TabSearchWindow._on_key

        def logged_key(self, c, keyval, code, state):
            log({"key": T.Gdk.keyval_name(keyval)})
            return on_key(self, c, keyval, code, state)
        T.TabSearchWindow._on_key = logged_key
        ts = T.TabSearchWindow()
        ts.win.set_application(app)
        ts._request = lambda q: GLib.idle_add(ts._apply, ts._seq, DATA)
        ts._post = lambda path, body: log({"post": path, "body": body})
        last = {}

        def watch():  # the list size and place whenever they change (a drag)
            now = {"size": list(ts._size), "pos": [ts._left, ts._top], "visible": ts.win.get_visible()}
            if now != last.get("v"):
                last["v"] = now
                log(now)
            return True
        GLib.timeout_add(300, watch)
        ts.show(0, 0, 100, 100)
        GLib.timeout_add(800, lambda: log({"shown": list(ts._size), "pos": [ts._left, ts._top],
                                           "outer": [ts.win.get_width(), ts.win.get_height()]}) and False)
        app.hold()

    app.connect("activate", activate)
    app.run(None)


if __name__ == "__main__":
    main()
