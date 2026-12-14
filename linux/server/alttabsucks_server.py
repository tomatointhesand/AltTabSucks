#!/usr/bin/env python3
"""
AltTabSucks bridge server — Linux port of Server/AltTabSucksServer.ps1.

The HTTP side (this file) is stdlib only. Originally single-threaded (reasoned in Phase 1 as "one
browser extension polling every 50ms, no concurrency to gain") — that assumption turned out wrong
in production: a real, persistently-running deployment under actual extension traffic showed
sustained concurrent connections (several at once, some plausibly stalled — see the porting
checklist's Phase 1 notes) that a single-threaded server serialized behind whichever connection it
was currently stuck on, wedging every other client including a real browser tab. Now
ThreadingHTTPServer — see AppState.lock for the one place that genuinely needs a lock now that
requests can run concurrently (everything else here is single dict-key get/set, already atomic
under the GIL regardless of threading). Endpoint set, auth model, CORS policy, and body-size caps
are meant to match the PS1 exactly; see CLAUDE.md's "AltTabSucks Server" section for the endpoint
contract consumed by lib/chromium.ahk / lib/firefox.ahk today and by BrowserExtension/background.js
on Linux.

main() additionally starts dbus_bridge (see that module) on its own thread, so the KWin script
can reach the same state via `callDBus` — its scripting sandbox has no XMLHttpRequest. That part
needs dbus-python + PyGObject (system packages, not pip; see _start_dbus_bridge for the install
message). Constructing AppState/make_handler directly (as the tests do) never touches D-Bus.

State lives in an AppState instance rather than module globals, and the handler class is built
per-instance by make_handler(state) — this is what lets tests/test_server.py spin up isolated
server instances (own token, own store) instead of sharing process-wide state, and is also what
dbus_bridge.Bridge shares directly rather than looping back through HTTP.
"""

import hashlib
import json
import re
import secrets
import base64
import subprocess
import sys
import threading
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

from tab_match import tab_url, url_matches_pattern  # GET /findtab (the rule shared with Windows)
import os_settings  # the Hotkeys page's stored settings (settings.json)

PORT = 9876

# Server/token.txt at the repo root — same relative location the Windows server and
# BrowserExtension setup docs already point at, so nothing else about the install needs to change.
REPO_ROOT = Path(__file__).resolve().parents[2]
TOKEN_PATH = REPO_ROOT / "Server" / "token.txt"

TABS_MAX_BODY = 1 * 1024 * 1024   # 1 MB, matches PS1
BOOKMARKS_MAX_BODY = 16 * 1024 * 1024  # a whole bookmark snapshot (POST /bookmarks)
SMALL_MAX_BODY = 4 * 1024         # 4 KB, matches PS1 (/profiles and /switchtab POST bodies)
HOTKEYS_CONFIG_MAX_BODY = 256 * 1024  # generous room for dozens of bindings
DRAIN_CAP = 8 * 1024 * 1024       # hard ceiling for draining a rejected body off the socket

# hotkeys.js lives alongside main.js in the KWin script package and is the Hotkeys UI's source of
# truth — see hotkeys_generator.py's module docstring. hotkeys.json is left over from the earlier
# UI, where it was; fold_legacy_hotkeys_json folds it back into hotkeys.js once, at startup.
# hotkeys-ui.html is the shared (Linux + Windows) static settings page GET /hotkeys-ui serves.
KWIN_CODE_DIR = REPO_ROOT / "linux" / "kwin" / "alttabsucks" / "contents" / "code"
LEGACY_HOTKEYS_JSON_PATH = KWIN_CODE_DIR / "hotkeys.json"
HOTKEYS_JS_PATH = KWIN_CODE_DIR / "hotkeys.js"
HOTKEYS_UI_PATH = REPO_ROOT / "shared" / "hotkeys-ui.html"
# The Hotkeys page's favicon is the extension's icon; only these names are served (GET /icons/<name>).
EXTENSION_ICONS_DIR = REPO_ROOT / "BrowserExtension" / "icons"
EXTENSION_ICON_NAMES = ("icon-16.png", "icon-48.png", "icon-128.png")


def load_or_create_token(token_path: Path) -> tuple[str, bool]:
    """(token, whether it was just generated)."""
    if token_path.exists():
        return token_path.read_text(encoding="utf-8").strip(), False
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    token_path.write_text(token, encoding="utf-8")
    print(f"Generated new auth token: {token}")
    return token, True


def is_extension_origin(origin: str | None) -> bool:
    return bool(origin) and (origin.startswith("chrome-extension://") or origin.startswith("moz-extension://"))


def is_own_page_request(sec_fetch_site: str | None, host: str | None, origin: str | None, port: int) -> bool:
    """The Hotkeys page's own requests, let in without the token. The browser marks them
    same-origin (Sec-Fetch-Site, a header page scripts can't set; any other site's request says
    cross-site or same-site), and Host is this server's own name: a DNS-rebinding attacker's domain
    pointed at 127.0.0.1 arrives with its own name. Nothing else is served from this origin, so
    same-origin means our page. A local program could fake these headers, but it could read
    token.txt just as well. Same rules as Server/RequestAuth.ps1's Test-OwnPageRequest."""
    hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}
    return (sec_fetch_site == "same-origin" and (host or "").lower() in hosts
            and (not origin or origin.lower() in {"http://" + h for h in hosts}))


# How long POST /extension-token hands out the token after the server generates it or someone asks
# for pairing (installer.sh pair): long enough to load the extension.
PAIRING_SECONDS = 600


def pairing_token(origin: str | None, pairing_until: float, now: float, secret: str) -> str | None:
    """POST /extension-token: the token, for a browser extension (its Origin, which web pages
    can't fake) while pairing is open; None otherwise. Same as RequestAuth.ps1's Get-PairingToken."""
    return secret if is_extension_origin(origin) and now < pairing_until else None


class AppState:
    """All server-side state, keyed by browser profile display name — same shape as the PS1's
    hashtables. One instance per running server; tests create a fresh one per server they spin up."""

    def __init__(self, secret: str):
        self.secret = secret
        self.pairing_until = 0.0  # time.time() until which POST /extension-token answers (see pairing_token)
        self.store: dict[str, list] = {}         # profile -> windows (list of {id, focused, tabs:[...]})
        self.switch_queue: dict[str, dict] = {}   # profile -> pending switch command, or absent/None
        self.profile_list: list[str] = []         # display names — self-discovered at startup on
                                                    # Linux (see _load_chromium_config); pushed via
                                                    # POST /profiles on Windows (AHK) or Firefox
        self.running_resource_classes: list[str] = []  # distinct resourceClass values currently
                                                    # open, per main.js's periodic PushRunningResourceClasses
                                                    # — feeds hotkeys-ui.html's resourceClass typeahead.
                                                    # Everything else in this file flows KWin-script-
                                                    # to-server, never the other way (the sandbox has
                                                    # no way to be called *into* on demand) — same
                                                    # push shape as the browser extension's POST /tabs.
        self.running_resource_class_names: dict[str, str] = {}  # resourceClass -> resourceName,
                                                    # pushed alongside running_resource_classes so the
                                                    # typeahead is also searchable by an app's binary/
                                                    # package name, not just its (often unrelated,
                                                    # reversed-domain) resourceClass — see
                                                    # dbus_bridge.merge_resource_class_names.
        self.chromium_profile_dirs: dict[str, str] = {}  # display name -> profile dir name
        self.chromium_exe: str = ""            # from config.py; e.g. "brave" (see dbus_bridge's
                                                 # LaunchChromiumProfile — not always the same as
                                                 # the resourceClass hotkeys.js matches windows by)
        self.chromium_resource_class: str = ""  # from config.py's CHROMIUM_RESOURCE_CLASS — the
                                                 # *window* resourceClass (e.g. "brave-browser"),
                                                 # the value chromium_exe's own comment says it's
                                                 # not always the same as. Single source of truth
                                                 # for every profileCycle/tabFocus/splitTab/
                                                 # mergeTabs binding's resourceClass now (see
                                                 # hotkeys_generator's module docstring) — set once
                                                 # via `./installer.sh configure`, not per-binding.
        self.chromium_extra_flags: list[str] = []  # from config.py CHROMIUM_EXTRA_FLAGS
        # Real paths by default (see the module-level constants); overridable per-instance so
        # tests can point these at a tmp dir instead of writing the real hotkeys.js on every
        # /hotkeys-config POST test.
        self.legacy_hotkeys_json_path: Path = LEGACY_HOTKEYS_JSON_PATH
        self.hotkeys_js_path: Path = HOTKEYS_JS_PATH
        self.settings_path: Path = os_settings.settings_path()  # the Hotkeys page's stored settings
        # Same overridability reasoning as the two paths above: POST /hotkeys-config runs this
        # after writing hotkeys.js, to actually deploy it — real installer.sh in production,
        # overridden to a harmless stub (["true"]/["false"]) in tests so they exercise the real
        # subprocess.run()-and-report-the-result code path without ever touching the real
        # installer.sh or the real KWin script installation.
        self.deploy_command: list = [str(REPO_ROOT / "installer.sh"), "reload-hotkeys"]
        # The Hotkeys page's settings (GET/POST /settings, POST /startup-manager/open) run
        # installer.sh startup-enabled|startup-on|startup-off|startup; a stub in tests.
        self.installer_command: list = [str(REPO_ROOT / "installer.sh")]
        # Only switch_queue's GET /switchtab dequeue needs this: it's a check-then-clear
        # (read switch_queue[profile], then set it back to None) — the one read-modify-write in
        # this whole file, and now that requests can genuinely run concurrently
        # (ThreadingHTTPServer), two threads racing that same profile's dequeue could both see
        # the queued command and one delivery would be lost, or (less likely) corrupted. Every
        # other dict access anywhere in this file is a single get/set/pop on one key, already
        # atomic under the GIL regardless of threading — doesn't need this lock.
        self.lock = threading.Lock()
        # Tab search popup data (recently closed, bookmark snapshots, live profiles, the KWin
        # handshake) — see tab_search_state.py. Not loaded from disk here: main() does that, so
        # tests never read the real file (they point .path at a tmp dir instead).
        import tab_search_state
        self.tab_search = tab_search_state.TabSearchState(tab_search_state.default_state_path())
        import favicon_store  # the popup's favicons; next to browser-data.json (tests override .dir)
        self.favicons = favicon_store.FaviconStore(tab_search_state.default_state_path().parent / "favicons")


def make_handler(state: AppState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "AltTabSucks/1.0"
        protocol_version = "HTTP/1.1"
        # Root-caused a real hang via a live deployment (not just testing): with no timeout set,
        # every blocking read here — the request-line/header read inside parse_request() *and*
        # our own _read_body()/_drain_unread_body() — waits forever if a client stalls mid-request
        # (a malformed/partial send from a persistent keep-alive connection, observed in practice
        # under the extension's rapid, occasionally-duplicated 50ms polling — see the porting
        # checklist). Switching to ThreadingHTTPServer (above) means one stalled connection no
        # longer blocks every *other* client, but it'd still leak a thread forever without this —
        # setting `timeout` makes socketserver.StreamRequestHandler.setup() call
        # socket.settimeout(), and BaseHTTPRequestHandler.handle_one_request() already wraps
        # request handling in a try/except TimeoutError that closes just that one connection — no
        # further server-side change needed beyond turning the timeout on. Kept short (this is a
        # loopback-only server; legitimate requests complete in milliseconds) rather than the more
        # usual generous default, specifically so a burst of several simultaneous stalls — which
        # is what actually happened here, not just one in isolation — can't add up to a long
        # user-visible delay even though each one is individually bounded.
        timeout = 3

        def log_message(self, fmt, *args):
            pass  # PS1 doesn't log per-request either; keep stdout to the token banner only

        # ---- shared plumbing -------------------------------------------------

        def _origin(self) -> str | None:
            return self.headers.get("Origin")

        def _apply_cors(self):
            origin = self._origin()
            if is_extension_origin(origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, X-AltTabSucks-Token")
                self.send_header("Access-Control-Max-Age", "86400")
                self.send_header("Vary", "Origin")

        def _end(self, status: int, body: bytes = b"", content_type: str | None = None):
            try:
                self.send_response(status)
                self._apply_cors()
                if content_type:
                    self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                # Client vanished mid-response — normal/expected on any TCP server (a
                # disconnected browser tab, a killed curl, etc.), not a real error. Swallowed
                # here rather than propagating into socketserver's default handle_error(), which
                # would otherwise log a full traceback for what's a routine occurrence.
                self.close_connection = True

        def _end_json(self, status: int, obj):
            self._end(status, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

        def _end_text(self, status: int, text: str):
            self._end(status, text.encode("utf-8"), "text/plain; charset=utf-8")

        def _end_html(self, status: int, html: str):
            self._end(status, html.encode("utf-8"), "text/html; charset=utf-8")

        def _check_auth(self) -> bool:
            # AHK/the KWin script send no Origin header and are unaffected by CORS but must still
            # send the token; OPTIONS preflights are exempt (checked by caller before this runs).
            # The Hotkeys page's own requests need none (is_own_page_request).
            if self.headers.get("X-AltTabSucks-Token") == state.secret:
                return True
            return is_own_page_request(self.headers.get("Sec-Fetch-Site"), self.headers.get("Host"),
                                       self._origin(), self.server.server_address[1])

        def _drain_unread_body(self):
            """Consumes any declared-but-unread request body (bounded by DRAIN_CAP) so a
            keep-alive connection isn't left desynced by whatever's still sitting in the socket
            buffer — otherwise it gets parsed as garbage for the "next request" on this socket.
            Called before every early-return error response that hasn't read the body itself
            (auth failures, oversized bodies). Only skips draining (and force-closes instead)
            when the declared length is missing/malformed or too large to bound the drain by."""
            length = self.headers.get("Content-Length")
            try:
                length = int(length)
            except (TypeError, ValueError):
                length = 0
            if length <= 0:
                return
            if length > DRAIN_CAP:
                self.close_connection = True
                return
            remaining = length
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 65536))
                if not chunk:
                    break
                remaining -= len(chunk)

        def _read_body(self, max_len: int) -> bytes | None:
            """Returns the body, or None (and already wrote a 413) if it exceeds max_len."""
            length = self.headers.get("Content-Length")
            try:
                length = int(length)
            except (TypeError, ValueError):
                length = -1
            if length < 0 or length > max_len:
                self._drain_unread_body()
                self._end(413)
                return None
            return self.rfile.read(length)

        # ---- dispatch ----------------------------------------------------

        def do_OPTIONS(self):
            self._end(204)

        def do_GET(self):
            # /hotkeys-ui is a public static page, not an API call — a plain browser navigation
            # can't attach the X-AltTabSucks-Token header, so it can't be behind the same auth
            # check. Nothing sensitive lives in the page itself (no token baked in); its own API
            # calls are let in by _check_auth's is_own_page_request instead.
            if urlsplit(self.path).path == "/hotkeys-ui":
                try:
                    html = HOTKEYS_UI_PATH.read_text(encoding="utf-8")
                except OSError:
                    self._end(404)
                    return
                self._end_html(200, html)
                return
            # Its favicon: no token either, the browser fetches it on its own.
            if urlsplit(self.path).path.startswith("/icons/"):
                name = urlsplit(self.path).path[len("/icons/"):]
                try:
                    png = (EXTENSION_ICONS_DIR / name).read_bytes() if name in EXTENSION_ICON_NAMES else None
                except OSError:
                    png = None
                if png is None:
                    self._end(404)
                else:
                    self._end(200, png, "image/png")
                return

            if not self._check_auth():
                self._drain_unread_body()
                self._end(403)
                return
            parts = urlsplit(self.path)
            path = parts.path
            qs = parse_qs(parts.query)
            profile = qs.get("profile", [None])[0]

            if path == "/profiles":
                self._end_json(200, state.profile_list)
            elif path == "/running-resource-classes":
                # {resourceClass, resourceName} pairs, not a bare string list — resourceName rides
                # along so hotkeys-ui.html's typeahead can also match an app's binary/package name
                # (see dbus_bridge.merge_resource_class_names for why that's not just a nicety).
                self._end_json(200, [
                    {"resourceClass": rc, "resourceName": state.running_resource_class_names.get(rc, "")}
                    for rc in state.running_resource_classes
                ])
            elif path == "/tabs":
                self._end_json(200, state.store)
            elif path == "/activetitles":
                windows = state.store.get(profile, [])
                titles = []
                for w in windows:
                    active = next((t for t in w.get("tabs", []) if t.get("active")), None)
                    if active:
                        titles.append(active.get("title", ""))
                self._end_text(200, "\n".join(titles))
            elif path == "/findtab":
                url_pattern = qs.get("url", [None])[0] or ""
                windows = state.store.get(profile, [])
                found = []
                for w in windows:
                    for tab in w.get("tabs", []):
                        if url_matches_pattern(tab_url(tab), url_pattern):
                            title = re.sub(r"[\r\n]+", " ", tab.get("title") or "")
                            found.append({
                                "line": f"{w.get('id')}|{tab.get('id')}|{title}",
                                "micActive": bool(tab.get("micActive")),
                                "audible": bool(tab.get("audible")),
                                "index": int(tab.get("index", 0)),
                            })
                # micActive first, then audible, then leftmost by tab index — matches PS1's sort
                found.sort(key=lambda f: (not f["micActive"], not f["audible"], f["index"]))
                self._end_text(200, "\n".join(f["line"] for f in found))
            elif path == "/switchtab":
                origin = self._origin()
                # Reject simple-request GETs from non-extension origins so a webpage can't drain
                # the queue ahead of the real extension — same guard as the PS1.
                if origin and not is_extension_origin(origin):
                    self._end(204)
                    return
                if profile:
                    state.tab_search.mark_poll(profile)  # the extension polls only while its browser runs
                with state.lock:
                    # Tab search closes first, all at once; the switch slot waits for the next poll.
                    closes = state.tab_search.take_closes(profile) if profile else []
                    cmd = {"closeTabs": closes} if closes else state.switch_queue.get(profile)
                    if cmd and not closes:
                        state.switch_queue[profile] = None
                if cmd:
                    self._end_json(200, cmd)
                else:
                    self._end(204)
            elif path == "/debugtabs":
                lines = []
                for prof, windows in state.store.items():
                    lines.append(f"=== {prof} ===")
                    for w in windows:
                        label = f"  Window {w.get('id')}" + (" (focused)" if w.get("focused") else "")
                        lines.append(label)
                        for tab in w.get("tabs", []):
                            flags = ""
                            if tab.get("micActive"):
                                flags += " [MIC]"
                            if tab.get("audible"):
                                flags += " [audible]"
                            if tab.get("active"):
                                flags += " [active]"
                            lines.append(f"    [{tab.get('index')}] {tab.get('title')}{flags}")
                    lines.append("")
                self._end_text(200, "\n".join(lines))
            elif path == "/favicon":
                png = state.favicons.get(qs.get("key", [""])[0])
                if png is None:
                    self._end(404)
                else:
                    self._end(200, png, "image/png")
            elif path == "/tab-search":
                # The tab search popup's query, on every keystroke. See tab_search.py.
                import tab_search
                query = qs.get("q", [""])[0]
                live = state.tab_search.live_profiles()

                def search_bookmarks(words):
                    # Empty query: nothing to ask the browser, the snapshot lists everything.
                    browsers = live if words else set()
                    return state.tab_search.search_bookmarks(" ".join(words), state.switch_queue, browsers)

                self._end_json(200, tab_search.search(
                    query, state.store, state.tab_search.recent, live, search_bookmarks,
                    current_caption=state.tab_search.current_caption))
            elif path == "/hotkeys-config":
                import hotkeys_generator
                text = _read_hotkeys_js(state)
                hk_config = hotkeys_generator.parse_hotkeys_js(text)
                # Posted back by save() so it can't silently overwrite a hand edit made since.
                hk_config["fileHash"] = _text_hash(text)
                hk_config["sourceFile"] = "hotkeys.js"
                # Informational only — see hotkeys_generator's module docstring for why this is a
                # single configured value instead of a per-binding field the way it used to be.
                hk_config["browserResourceClass"] = state.chromium_resource_class
                self._end_json(200, hk_config)
            elif path == "/settings":
                self._end_json(200, _settings(state))
            elif path == "/suggest-launch-command":
                # Best-effort — see launch_command_suggester's own module docstring for the
                # matching heuristic and why it can't promise correctness. Scanned fresh on every
                # call rather than cached: .desktop files essentially never change mid-session,
                # but this endpoint is only ever hit interactively (a human editing one hotkey
                # field in the Hotkeys UI), never a hot path, so there's nothing worth caching for.
                resource_class = qs.get("resourceClass", [None])[0] or ""
                import launch_command_suggester
                entries = launch_command_suggester.load_desktop_entries()
                argv = launch_command_suggester.suggest_launch_command(resource_class, entries)
                self._end_json(200, {"argv": argv})
            else:
                self._end(404)

        def do_POST(self):
            # The extension asks for the token while it has none (or a stale one): handed out only
            # to extension origins, and only while pairing is open (pairing_token).
            if urlsplit(self.path).path == "/extension-token":
                self._drain_unread_body()
                given = pairing_token(self._origin(), state.pairing_until, time.time(), state.secret)
                if given:
                    self._end_json(200, {"token": given})
                else:
                    self._end(403)
                return
            if not self._check_auth():
                self._drain_unread_body()
                self._end(403)
                return
            path = urlsplit(self.path).path

            if path == "/extension-pairing":
                # Opens pairing (installer.sh pair): extensions without the token get it from
                # POST /extension-token for the next few minutes.
                self._drain_unread_body()
                state.pairing_until = time.time() + PAIRING_SECONDS
                self._end_json(200, {"minutes": PAIRING_SECONDS // 60})
            elif path == "/profiles":
                body = self._read_body(SMALL_MAX_BODY)
                if body is None:
                    return
                try:
                    parsed = json.loads(body)
                except json.JSONDecodeError:
                    self._end(400)
                    return
                state.profile_list = parsed  # replaces, doesn't accumulate — matches PS1's assignment
                self._end(204)

            elif path == "/tabs":
                body = self._read_body(TABS_MAX_BODY)
                if body is None:
                    return
                try:
                    parsed = json.loads(body)
                except json.JSONDecodeError:
                    self._end(400)
                    return
                state.store[parsed.get("profile")] = parsed.get("windows")
                self._end(204)

            elif path == "/switchtab":
                body = self._read_body(SMALL_MAX_BODY)
                if body is None:
                    return
                try:
                    payload = json.loads(body)
                except json.JSONDecodeError:
                    self._end(400)
                    return
                profile = payload.get("profile")
                if payload.get("splitTab"):
                    state.switch_queue[profile] = {"splitTab": True}
                elif payload.get("mergeTabs"):
                    state.switch_queue[profile] = {"mergeTabs": True}
                elif payload.get("openUrl"):
                    state.switch_queue[profile] = {"openUrl": payload["openUrl"]}
                else:
                    state.switch_queue[profile] = {"windowId": payload.get("windowId"), "tabId": payload.get("tabId")}
                self._end(204)

            elif path == "/open-extension-page":
                # The Hotkeys page's "Manage extension" link: a web page can't open
                # brave://extensions itself, the extension can. Asks the one in the browser you're
                # using (the profile with a focused window), else any connected one.
                self._drain_unread_body()
                live = state.tab_search.live_profiles()
                focused = [p for p, wins in state.store.items() if any(w.get("focused") for w in wins or [])]
                candidates = [p for p in focused if p in live] or focused or sorted(live)
                if not candidates:
                    self._end_json(409, {"error": "no browser with the AltTabSucks extension is connected"})
                    return
                state.switch_queue[candidates[0]] = {"openExtensionsPage": True}
                self._end_json(200, {"profile": candidates[0]})

            elif path == "/settings":
                # The Hotkeys page's settings panel: {"startupManager": true|false} switches the
                # startup manager on or off (installer.sh startup-on|startup-off);
                # {"tabSearchMonitor": ...} is stored (os_settings.py). Either or both.
                body = self._read_body(SMALL_MAX_BODY)
                if body is None:
                    return
                try:
                    parsed = json.loads(body)
                except json.JSONDecodeError:
                    parsed = None
                wanted, changes, problem = os_settings.parse_post(parsed)
                if problem:
                    self._end_json(400, {"error": problem})
                    return
                if changes:
                    try:
                        os_settings.save(changes, state.settings_path)
                    except OSError as e:
                        self._end_json(500, {"error": f"couldn't save the settings: {e}"})
                        return
                err = None if wanted is None else _run_installer(state, "startup-on" if wanted else "startup-off", 60)
                if err:
                    self._end_json(500, {"error": err})
                else:
                    self._end_json(200, _settings(state))

            elif path == "/startup-manager/open":
                self._drain_unread_body()
                err = _run_installer(state, "startup", 10)  # returns at once; the window opens by itself
                self._end_json(500, {"error": err}) if err else self._end_json(200, {"ok": True})

            elif path in ("/favicons", "/favicons/missing"):
                # The extension uploading favicons for the tab search popup — see favicon_store.py.
                # Keys are computed here from page URLs, so they always match the search results'.
                import tab_search
                body = self._read_body(TABS_MAX_BODY)
                if body is None:
                    return
                try:
                    payload = json.loads(body or b"{}")
                    if path == "/favicons/missing":
                        by_key = {}
                        for url in payload.get("pageUrls") or []:
                            key = tab_search.icon_key(str(url))
                            if key and key not in by_key:
                                by_key[key] = str(url)
                        missing = set(state.favicons.missing(list(by_key)))
                        self._end_json(200, {"missing": [u for k, u in by_key.items() if k in missing]})
                        return
                    stored = 0
                    for item in payload.get("items") or []:
                        key = tab_search.icon_key(str(item.get("pageUrl", "")))
                        if key and state.favicons.put_base64(key, str(item.get("data", ""))):
                            stored += 1
                    self._end_json(200, {"stored": stored})
                except (ValueError, AttributeError, TypeError) as e:
                    self._end_json(400, {"error": str(e) or "bad request"})
                return

            elif path in ("/recently-closed", "/bookmarks", "/bookmark-results",
                          "/tab-search/action", "/tab-search/closed"):
                body = self._read_body(BOOKMARKS_MAX_BODY if path == "/bookmarks" else TABS_MAX_BODY)
                if body is None:
                    return
                try:
                    payload = json.loads(body or b"{}")
                    if not isinstance(payload, dict):
                        raise ValueError("expected a JSON object")
                    if path == "/recently-closed":
                        state.tab_search.set_recent(str(payload["profile"]), list(payload.get("items") or []))
                    elif path == "/bookmarks":
                        state.tab_search.set_bookmarks(str(payload["profile"]), list(payload.get("items") or []))
                    elif path == "/bookmark-results":
                        state.tab_search.deliver_bookmark_results(str(payload["requestId"]), list(payload.get("items") or []))
                    elif path == "/tab-search/action":
                        _tab_search_action(state, payload)
                    else:
                        state.tab_search.finish({"kind": "cancel"})
                except (ValueError, KeyError, TypeError) as e:
                    self._end_json(400, {"error": str(e) or "bad request"})
                    return
                self._end(204)

            elif path == "/hotkeys-config":
                body = self._read_body(HOTKEYS_CONFIG_MAX_BODY)
                if body is None:
                    return
                try:
                    config = json.loads(body)
                except json.JSONDecodeError:
                    self._end_json(400, {"error": "invalid JSON"})
                    return
                import hotkeys_generator
                text = _read_hotkeys_js(state)
                if config.get("fileHash") != _text_hash(text):
                    self._end_json(409, {"error": "hotkeys.js changed since this page loaded it. "
                                                  "Reload the page and redo your change."})
                    return
                bindings = config.get("bindings")
                result = hotkeys_generator.rewrite_hotkeys_js(
                    text, bindings if isinstance(bindings, list) else [], state.chromium_resource_class)
                if result["text"] == text:
                    self._end_json(200, {"ok": True, "bindingCount": result["saved"],
                                         "dropped": result["dropped"], "note": "Nothing changed."})
                    return
                _write_hotkeys_js(state, result["text"])

                # Deploy immediately rather than making Save a two-step "save, then separately
                # remember to press Ctrl+Alt+Shift+' or run installer.sh" — same command that
                # hotkey itself runs (installer.sh reload-hotkeys), just triggered from here
                # instead of from a runCommand binding. Synchronous: ThreadingHTTPServer means a
                # few hundred ms of kpackagetool6 work blocks only this one request's thread, and
                # the whole point is telling the UI whether the deploy actually succeeded rather
                # than firing it detached and hoping.
                deployed = False
                deploy_error = None
                try:
                    proc = subprocess.run(
                        state.deploy_command, capture_output=True, text=True, timeout=15,
                    )
                    deployed = proc.returncode == 0
                    if not deployed:
                        deploy_error = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
                except (OSError, subprocess.TimeoutExpired) as e:
                    deploy_error = str(e)

                if deployed:
                    note = "Deployed to the running KWin script."
                elif deploy_error:
                    note = f"Saved, but deploy failed ({deploy_error}) — press Ctrl+Alt+Shift+' or run ./installer.sh reload-hotkeys by hand."
                else:
                    note = "Saved — press Ctrl+Alt+Shift+' or run ./installer.sh reload-hotkeys to deploy."

                self._end_json(200, {
                    "ok": True,
                    "bindingCount": result["saved"],
                    "dropped": result["dropped"],
                    "deployed": deployed,
                    "note": note,
                })

            else:
                self._drain_unread_body()
                self._end(404)

        def do_DELETE(self):
            if not self._check_auth():
                self._drain_unread_body()
                self._end(403)
                return
            parts = urlsplit(self.path)
            if parts.path == "/tabs":
                profile = parse_qs(parts.query).get("profile", [None])[0]
                state.store.pop(profile, None)
                self._end(204)
            else:
                self._end(404)

    return Handler


def _tab_search_action(state, a: dict):
    """What picking (or closing) a result in the tab search popup does. Queues the browser side
    for the extension, and hands main.js what it needs to raise the right window (Wayland only
    lets the compositor do that): {"kind": "tab", profile, windowId} for an open tab,
    {"kind": "open", profile, url} once a tab is being restored/opened in a running browser, or
    {"kind": "launch", profile, url} when that profile's browser has to be started first (the
    queued newTabUrl waits for its extension). Closing a tab only queues; the popup stays open."""
    kind = a.get("kind")
    profile = str(a["profile"])
    live = profile in state.tab_search.live_profiles()
    queue = state.switch_queue
    if kind == "close":
        state.tab_search.add_close(profile, int(a["tabId"]))  # its own list: see add_close
        return
    if kind == "tab":
        queue[profile] = {"windowId": int(a["windowId"]), "tabId": int(a["tabId"])}
        result = {"kind": "tab", "profile": profile, "windowId": int(a["windowId"])}
    elif kind in ("recent", "bookmark"):
        url = str(a["url"])
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError("only http(s) URLs can be opened")
        if live and kind == "recent" and a.get("sessionId"):
            queue[profile] = {"restoreSession": str(a["sessionId"])}
        else:
            queue[profile] = {"newTabUrl": url}
        result = {"kind": "open" if live else "launch", "profile": profile, "url": url}
    else:
        raise ValueError(f"unknown kind {kind!r}")
    state.tab_search.finish(result)


def _run_installer(state, action: str, timeout: int):
    """Runs installer.sh <action>; None when it succeeded, else what went wrong."""
    try:
        proc = subprocess.run(state.installer_command + [action], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)
    if proc.returncode == 0:
        return None
    return (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()


def _settings(state) -> dict:
    """GET /settings: the OS-specific settings the Hotkeys page shows (same shape as Windows')."""
    return {"platform": "linux",
            "startupManager": {"enabled": _run_installer(state, "startup-enabled", 10) is None},
            "tabSearchMonitor": os_settings.load(state.settings_path)["tabSearchMonitor"]}


def _read_hotkeys_js(state) -> str:
    try:
        return state.hotkeys_js_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def _write_hotkeys_js(state, text: str):
    """Writes hotkeys.js, keeping the previous version as hotkeys.js.bak (gitignored)."""
    path = state.hotkeys_js_path
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.with_name(path.name + ".bak").write_bytes(path.read_bytes())
    path.write_text(text, encoding="utf-8")


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fold_legacy_hotkeys_json(state) -> dict | None:
    """One-time switch from the earlier UI, where hotkeys.json was the source of truth and
    hotkeys.js was regenerated from it: its bindings (disabled ones included, which hotkeys.js
    never held) go back into hotkeys.js, and hotkeys.json is renamed out of the way so this only
    ever runs once. No redeploy needed: the enabled set is exactly what hotkeys.js already had."""
    legacy = state.legacy_hotkeys_json_path
    if not legacy.exists():
        return None
    import hotkeys_generator
    try:
        bindings = json.loads(legacy.read_text(encoding="utf-8")).get("bindings") or []
    except (OSError, json.JSONDecodeError, AttributeError):
        bindings = []
    text = _read_hotkeys_js(state)
    result = hotkeys_generator.fold_legacy_hotkeys_json(text, bindings, state.chromium_resource_class)
    if bindings and result["text"] != text:
        _write_hotkeys_js(state, result["text"])
    legacy.rename(legacy.with_name(legacy.name + ".folded-" + time.strftime("%Y%m%d-%H%M%S")))
    for d in result["dropped"]:
        print(f"hotkeys.json fold-in: dropped {d['title'] or d['key']!r}: {d['reason']}")
    return result


def _start_dbus_bridge(state):
    """Imports and starts dbus_bridge, failing with an actionable message rather than a bare
    ImportError/connection traceback if the (system, not pip) dependencies or session bus aren't
    available. Only called from main() — never at module import time — so the HTTP handler logic
    and its test suite stay dependency-free regardless of whether this succeeds."""
    try:
        import dbus
        import dbus_bridge
    except ImportError as e:
        sys.exit(
            "AltTabSucks server: missing the D-Bus bridge's dependencies "
            f"({e}).\nInstall on Arch with: sudo pacman -S python-dbus python-gobject\n"
            "(These aren't pip packages — they wrap the system libdbus/GLib.)"
        )
    try:
        dbus_bridge.start(state)
    except dbus.exceptions.DBusException as e:
        sys.exit(f"AltTabSucks server: couldn't connect to the D-Bus session bus ({e}).")


def _load_chromium_config(state):
    """Populates state.profile_list/chromium_profile_dirs (via profile_discovery.py) and
    state.chromium_exe/chromium_extra_flags, all from linux/server/config.py, if that (gitignored,
    optional) file exists — see profile_discovery.py's docstring for why profile discovery
    happens server-side on Linux instead of being pushed by a hotkey-layer process the way AHK's
    _InitChromiumState does on Windows. Missing config.py (not yet copied from
    config.template.py) just means empty state, same as a fresh Windows install before
    app-hotkeys.ahk/config.ahk exist — not a fatal error, so main() doesn't guard this."""
    try:
        import config
    except ImportError:
        return
    import profile_discovery
    profiles = profile_discovery.discover_chromium_profiles(getattr(config, "CHROMIUM_USERDATA", ""))
    state.chromium_profile_dirs = profiles
    state.profile_list = list(profiles.keys())
    state.chromium_exe = getattr(config, "CHROMIUM_EXE", "")
    state.chromium_extra_flags = getattr(config, "CHROMIUM_EXTRA_FLAGS", [])
    state.chromium_resource_class = getattr(config, "CHROMIUM_RESOURCE_CLASS", "")


def main():
    secret, new_token = load_or_create_token(TOKEN_PATH)
    state = AppState(secret)
    if new_token:  # a new install: the extension picks the token up by itself (POST /extension-token)
        state.pairing_until = time.time() + PAIRING_SECONDS
    _load_chromium_config(state)
    state.tab_search.load()
    fold_legacy_hotkeys_json(state)
    _start_dbus_bridge(state)
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(state))
    # Without this, server_close() joins every live worker thread before returning — so a single
    # stuck connection (the exact scenario this file's Handler.timeout comment describes) would
    # delay shutdown (systemctl stop, Ctrl+C) by however long that thread takes to time out, one
    # more place the same underlying problem could still bite even with threading in place.
    httpd.daemon_threads = True
    print(f"AltTabSucks server listening on http://127.0.0.1:{PORT}/ (Ctrl+C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        print("Server stopped.")


if __name__ == "__main__":
    sys.exit(main())
