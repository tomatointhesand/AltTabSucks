# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

AutoHotkey (AHK) automation scripts for Windows productivity. **The script itself can't run on Linux/WSL** — it needs a real Windows machine with AutoHotkey installed. Pure-logic tests (`tests/ahk/test-*.ahk`) are the exception: `bash dev-scripts/run-ahk-tests.sh` runs them under Wine on Linux (fetches a portable AutoHotkey v2 into its own Wine prefix on first run) or natively on Windows from Git Bash. Anything needing a real Windows shell — COM (`Shell.Application`), real windows, `WinActivate` — still has to be verified on Windows, so keep testable decision logic in its own pure file (see `lib/explorer-logic.ahk`).

**Real Windows from Linux**: `bash dev-scripts/run-windows-tests.sh` runs everything on a Windows 11 test VM (quickemu, in `$ALTTABSUCKS_VM_DIR`, default `~/VMs`; one-time setup in `tests/windows/README.md`; driven by `dev-scripts/windows-vm.sh start|stop|reset|ssh|sync|snapshot`): it rolls the VM back to a clean snapshot, copies the working tree (uncommitted changes included) to `C:\alttabsucks`, then runs the AHK tests, the PowerShell tests (under PowerShell 7) and `tests/windows/e2e.ps1`. The end-to-end tests do a fresh install (`installer.ps1`, first-run dialogs answered by `tests/windows/drive-first-run.ahk`), starter hotkeys, a Hotkeys UI save → reload, a broken edit → no reload, the `hotkeys.json` fold-in, folder hotkeys against real Explorer, the extension in the VM's Edge connecting to the new server, tab-focus hotkeys pressed on the desktop (`tests/windows/press.ahk`: from another app, from inside Edge, cycling between two matching tabs, opening a missing one), split/merge through the starter Alt+X/Alt+Z (including the side-by-side snap), profile cycling (all windows and a single profile, from inside and outside the browser), hotkeys launching Edge when it's closed, the startup manager (off after install, switched on/off through `/settings` and the Hotkeys page's settings panel, taking over seeded Run entries and giving them back, a `--run` that relaunches AltTabSucks through its task and times Notepad/Charmap, the history row, `startup-scan`, restore at uninstall), the Hotkeys page's own JavaScript driven in Edge through the DevTools protocol (`tests/windows/cdp.ps1`, a throwaway Edge profile with `--remote-debugging-port`, since Chromium refuses remote debugging on the default profile: load, edit/remove/add rows, the key recorder, dropped/invalid reports, the 409 refusal), and uninstall stopping the server. Then `tests/windows/logon.ps1` installs again, switches UAC on and reboots the VM (`windows-vm.sh reboot`; it auto-logs on), and checks the real logon: a "logon" history row, AltTabSucks.ahk elevated through its task with no consent.exe waiting, Notepad (taken over from a Run key) started and not elevated. `tests/windows/helpers.ps1` has the shared test helpers. The VM's default `browser` snapshot has Edge with the extension loaded unpacked from `C:\alttabsucks\BrowserExtension`; e2e starts Edge with `--load-extension` pointing there, since Chromium never re-reads an unpacked extension's files by itself (it needs Reload), so without the flag Edge runs the snapshot's old copy and the fixed test token `alttabsucks-vm-test`, which e2e writes to `Server\token.txt` before installing. SSH sessions have no desktop, so e2e launches GUI things through one-off interactive scheduled tasks (`Start-OnDesktop`). **The server runs under PowerShell 7** (`Server/launch-hidden.vbs` starts `pwsh.exe`; the server has `#Requires -Version 7.4`), so modern .NET APIs and C# (via `Add-Type`) are fine there.

**Real Linux**: `bash dev-scripts/run-linux-tests.sh` does the same on a minimal Arch + Plasma Wayland VM (`dev-scripts/linux-vm.sh start|stop|reboot|reset|ssh|root|desktop|sync|key|screenshot|snapshot`; setup in `tests/linux/README.md`): reset to the `browser` snapshot, sync to `~tester/alttabsucks`, the Python unit suites, then `tests/linux/e2e.sh` (install in the Plasma session via `linux-vm.sh desktop`, hotkeys as real key presses through QEMU `sendkey`, the extension pairing in Chromium, a startup manager `--run`, a reboot and the logon run, uninstall). Chromium needs `--password-store=basic` there (the autologin's KWallet is locked) and `--disable-features=DisableLoadExtensionCommandLineSwitch` for `--load-extension`; `tests/linux/cdp.py` is a stdlib DevTools client. **Linux changes are committed but pushed only after this suite passes.**

Supports **Chromium-based browsers** (Brave, Chrome, Edge, Opera) and **Firefox** for profile-aware tab control.

## Running & Reloading

- **Run**: Double-click `AltTabSucks.ahk` in Windows Explorer
- **Reload**: `Ctrl+Alt+Shift+'` — restarts the server task (`installer.ps1 -Action restart`, waits until it answers) then reloads AHK; the extension re-pushes tabs as soon as it reconnects. Hotkey changes saved from the web UI don't need this (AHK auto-reloads)
- **Debug**: Right-click tray icon → "Window Spy"

## AltTabSucks Server

PowerShell HTTP server (`localhost:9876`) that bridges AHK ↔ browser extension for profile-aware tab control.

- **Auto-start (preferred)**: `.\installer.ps1 -Action install` from the repo root (scripts live in `Server/`) — requires **PowerShell 7.6+** (`winget install Microsoft.PowerShell`); triggers UAC, registers Task Scheduler task that restarts on crash, writes startup bat, launches AHK immediately
  - Manage: `.\installer.ps1 -Action status|start|stop|uninstall`
  - `stop` also kills any orphaned `AltTabSucksServer.ps1` processes holding the port
- **Manual**: `.\Server\startServer.ps1`
- **Load extension**: browser extensions page → Developer mode → Load unpacked → `BrowserExtension/` → set profile name in Options (the token arrives by itself, see below)

**Auth token**: On first run, `AltTabSucksServer.ps1` generates `Server/token.txt` (gitignored) containing a random 32-byte base64 secret. All requests must include `X-AltTabSucks-Token: <secret>` or receive 403. AHK reads the token at startup from that file; the extension reads it from `chrome.storage.local`. **Nobody pastes it**: the Hotkeys page's own requests need no token (the browser marks them `Sec-Fetch-Site: same-origin` with `Host: localhost:9876`, which another site or a DNS-rebinding domain can't produce), and the extension fetches it with `POST /extension-token` (no token; answered only for `chrome-extension://`/`moz-extension://` origins while pairing is open: 10 minutes after the server generates a new token, or after `POST /extension-pairing` with the token, which `installer.ps1 -Action install|pair`, the tray menu's "Connect browser extension" and `installer.sh install|pair` call). Rules in `Server/RequestAuth.ps1` (tests: `tests/ps/test-request-auth.ps1`) and the same in `linux/server/alttabsucks_server.py` (`is_own_page_request`, `pairing_token`).

## Code Organization

`AltTabSucks.ahk` is the entry point — it self-elevates and `#Include`s everything in `lib/`. **All logic belongs in `lib/`.**

- `lib/config.ahk` — browser paths and settings (**gitignored**; AltTabSucks.ahk detects the browser when it's missing, and the Settings window writes it)
- `lib/app-hotkeys.ahk` — new hotkeys go here (**gitignored** — contains real URLs/paths)
- `lib/app-hotkeys.template.ahk` — the hand-written seed `installer.ps1` copies to a missing `app-hotkeys.ahk` (a few utility hotkeys; the starter set is added on top at first launch)
- **Hotkeys page settings**: its header's ⚙ Settings button opens a hidden panel of OS-specific options from `GET /settings` (`{platform, startupManager: {enabled}}`); `POST /settings {"startupManager": bool}` switches the startup manager (both servers run their installer's `startup-on`/`startup-off`), `POST /startup-manager/open` opens its editor (Windows: through Explorer, so not elevated)
- `lib/hotkeys-ui.ahk` — runtime for the web Hotkeys UI (`GET /hotkeys-ui` serves `shared/hotkeys-ui.html`, shared with the Linux port). **`lib/app-hotkeys.ahk` is the UI's source of truth** (Linux: `hotkeys.js`): `Server/AppHotkeys.ps1` parses its recognizable single-line hotkeys (FocusTab/CycleChromiumProfile/ManageAppWindows/split/merge/ShowTabSearch/FocusOrOpenFolder/`Run`, literal args or P1-style profile vars, trailing `; Title`, `; [disabled] ` prefix) for `GET /hotkeys-config`, and `POST /hotkeys-config` rewrites just those lines, leaving everything else untouched, keeping `app-hotkeys.ahk.bak`, and returning 409 if `fileHash` is stale. **Self-healing**: recognized lines that no longer validate come back as `invalid` and are removed by the next save; posted bindings that are invalid, of an unknown type, or reuse a key (hand-written hotkeys included) are dropped and reported. A 1s file-stamp timer reloads the script when `app-hotkeys.ahk` changes, but only after `/Validate` passes; otherwise it shows a TrayTip with the error and keeps running. On startup `_InitUiHotkeys` POSTs `/init-hotkeys`, which once folds a leftover `lib/hotkeys.json` from the earlier JSON-based UI back into the file, or adds starter hotkeys from `lib/hotkeys.template.json` (`__PROFILE__` → the browser's default profile, `__DOWNLOADS__` → the Downloads folder): the whole set to a file with no hotkeys, and to any other file the entries marked `"upgrade": true` (new features, not examples). Each entry is offered once, by its `id`, remembered in a marker comment; one the file already has (same action, any key) is skipped, and one whose key is taken is added switched off, with a TrayTip either way (`Add-StarterHotkeys`/`Format-StarterNotice`). Give each new template entry an `id`, and `"upgrade": true` if existing installs should get it. Linux: `linux/server/hotkeys.starter.json` (same rules; also `__DOWNLOADS__` → the XDG Downloads folder as `~/...`, `__REPO_ROOT__` → the clone, and `"ifInstalled"` skips an entry whose command isn't on PATH), applied by `linux/server/starter_hotkeys.py` from `installer.sh`'s `install_kwin_script`, which also creates a missing `hotkeys.js` (`add_starter_hotkeys` in `hotkeys_generator.py`). Tests: `bash dev-scripts/run-ps-tests.sh` (`tests/ps/`, runs on Linux via portable PowerShell)
- `lib/tab-search.ahk` — the tab search popup (`ShowTabSearch()`, Ctrl+Alt+Shift+A in the starter set): open tabs, recently closed, bookmarks, like the Quick Tabs extension. The searching happens in the server (`Server/TabSearch.ps1`: a C# store compiled with `Add-Type`, the Windows side of `linux/server/tab_search*.py`; `GET /tab-search?format=tsv`, `POST /tab-search/action`, recently closed/bookmark/favicon uploads from the extension, saved under `%LOCALAPPDATA%\AltTabSucks`); this file shows a ListView with native group headers and favicons and brings the browser window forward. Bookmarks come from the extension's snapshot (no live search: the server is single-threaded). Tests: `tests/ps/test-tab-search.ps1`, and e2e drives the popup with `tests/windows/tab-search.ahk`
- `linux/bginput/` — background input (Linux only for now; a Windows version is kept on the `feature/background-input-windows` branch): send keys/mouse moves to a window you're not in on a schedule, e.g. to keep a game from going idle. Routines are step text (`press KEY [ms]`, `down`/`up KEY`, `move DX DY`, `click`, `wait 10s`, `loop`; any number a range `A..B`; `bginput_logic.py`; `bginput_runner.py`, the run with its desktop questions injected; tests in `linux/bginput/tests`). GTK4 app `background_input.py` (single instance `org.alttabsucks.BackgroundInput`; `--toggle` = picker or stop, which the bridge's `ToggleBackgroundInput` runs for `backgroundInput()` hotkeys, starter Ctrl+Alt+Shift+U, the Hotkeys UI's Linux-only `backgroundInput` type; `--target CLASS --routine NAME|--steps TEXT [--idle S] [--report FILE] [--auto]` starts one directly). **Auto-start**: the picker's "Start this routine by itself whenever CLASS opens" sets `autoStart` `{class: routine}` in its config; `main.js` reports every new window to the bridge's `WindowOpened`, which (`background_input_autostart`) launches `--target CLASS --routine NAME --auto` (ignored while a routine runs; waits up to 15 s for the window); its overlay is a layer-shell surface (never focused, dragged by its margins, kept on its monitor) with a FOCUSED/NOT FOCUSED badge read live from KWin's active window on each 250 ms refresh. Delivery is a **brief switch**: it waits for the user to be idle `idleSeconds` (`idle.py`: ext-idle-notify-v1 over ctypes, since Plasma's ScreenSaver idle time is "not supported"; joysticks/throttles/pedals, which the compositor doesn't count, from their evdev devices in `joystick.py`, so flying on a stick isn't idle), but **never more than 60 s** (`Runner.MAX_IDLE_WAIT_MS`; without a limit, steady scrolling held every burst off until Star Citizen logged the user out), then sends anyway (with the target in front nothing is sent while the user is active; after `idleSeconds` of idle it counts down 60 s, reset by any input, measured from the last input so a long absence keeps the normal rhythm; elsewhere the 60 s limit counts from leaving the target and doesn't move): `kwin-bginput.js` (loaded while the app runs; reports windows/activations over D-Bus, activates windows it's asked to, polled) brings the window forward, `uinput.py` (stdlib ioctls; needs `/dev/uinput` access: the uaccess udev rule in its error message) sends the burst, and the previous window comes back. **Wine/Proton targets** go through `wine_target.py` instead: it finds the app's prefix and wine from `/proc/<pid>` and runs `wine-helper.ahk` through a portable AutoHotkey (downloaded once to `~/.local/share/alttabsucks/ahk`) on the app's wineserver, which activates the game inside Wine and sends with Wine's SendInput (keys and mouse look reach it, the desktop pointer doesn't move); KWin + uinput gives the game focus but not the input (the pointer stays on the user's monitor). No true background mode: Wayland has no cross-app input, Wine makes its desktop window active once you leave the game, and re-activating the game from inside Wine makes KWin raise it (even with a focus-stealing-prevention rule). All checked live against Star Citizen under LUG wine. Config `$XDG_CONFIG_HOME/alttabsucks/background-input.json`; errors to `$XDG_STATE_HOME/alttabsucks/background-input.log`
- `linux/blackout/` — screen blackout, Linux only for now (`blackout.py`, single instance `org.alttabsucks.Blackout`; the bridge's `ToggleBlackout` runs it for `blackout()` hotkeys, starter Ctrl+Alt+Shift+Escape, the Hotkeys UI's Linux-only `blackout` type, with `--desktop` JSON from `main.js`: fullscreen windows by output, borderless ones that exactly cover their monitor included, and the active output). A chooser (layer shell, on the active monitor, each monitor's name shown on its screen) offers per monitor **Black** (a layer-shell overlay, pointer hidden), **Sleep** (KWin's per-output `org_kde_kwin_dpms` through `dpms.py`, a ctypes Wayland client: `dpms.py show|on|off CONNECTOR...`; `kscreen-doctor --dpms` only does all monitors) or **Leave on**; it starts by itself after 5 s unless touched (then Start/Enter, Esc cancels), opens with the last accepted choices (`$XDG_CONFIG_HOME/alttabsucks/blackout.json`), and warns, without blocking it, that Sleep on a monitor a fullscreen game is on may pause the game until it wakes (KWin stops presenting on a sleeping output; untested). `--now` skips the chooser. Lifted by a key, click, scroll or a pointer move over 40 px on a black monitor (nothing in the first 0.5 s); it only takes the keyboard when no monitor is left on. KWin wakes every sleeping monitor on any real input. Decisions in `blackout_logic.py`, tested in `linux/blackout/tests`. Background input's Wine path sends inside Wine, so an idle routine doesn't lift it. Ctrl+Alt+Shift+Esc was logind's Secure Attention Key on this machine (systemd 257+), which opened a second login and wrecked the session: switched off with `/etc/systemd/logind.conf.d/50-no-secure-attention-key.conf` (`HandleSecureAttentionKey=ignore`)
- `linux/wineguard/` — keeps a stuck modifier from closing a Wine game: Wine keeps its own key state, so Alt let go of in another window (after Alt+Tab or an Alt shortcut that leaves the game) stays down for Wine, and the game's next F4 is Alt+F4 (Wine's DefWindowProc closes the window; Star Citizen's camera key). `wine-guard.ahk` runs on the game's own wineserver (portable AutoHotkey, like background input's helper) and, while the game is active, releases Alt/Ctrl/Shift/Win whenever it becomes active again and sends F4 as plain F4 (mask key vkE8 first, so releasing Alt doesn't open menu mode). Exits once the game and its launcher have had no window for 10 s (`ProcessExist` doesn't find processes under Wine; `WinExist` with hidden windows does). `run-wine-guard.sh WINE GAME.exe [WATCH.exe ...]` starts it (WINEPREFIX set; a LUG `sc-launch.sh` calls it after its `wineserver -k`). Tests: `python3 -m unittest discover -s linux/wineguard/tests` (real Wine on a private Xvfb display and the AutoHotkey test prefix, a stand-in game that logs its keys; the driver sends at `SendLevel 1`, since AutoHotkey hotkeys skip other scripts' tagged keys)
- `StartupManager.ahk` + `lib/startup-manager.ahk` — the startup manager, a second entry point (not included by `AltTabSucks.ahk`). **Off by default**: `installer.ps1 -Action startup-on` (run by the Hotkeys page's settings, `POST /settings`) registers it as the **AltTabSucks Startup** logon task (RunLevel Limited, priority 4, through `%LOCALAPPDATA%\AltTabSucks\start-startup-manager.vbs`, which waits for the script in case the repo's drive is mapped late). It launches the items in `%LOCALAPPDATA%\AltTabSucks\startup.json` in order. Each item has `delay` seconds after the previous item's launch, or with `afterReady`, after the previous item is ready. Ready means its process's first visible window, or with `ready: "process"`, its process running, or with `ready: "launched"` (scripts get it: a `.bat`'s name is no process's), just launched (`StartupWatched`). An `.ahk` process is found by its hidden main window. AltTabSucks.ahk itself is the `builtin: "alttabsucks"` item, started elevated through the on-demand **AltTabSucks AHK** task (no UAC prompt), and ready once its tray icon is in the taskbar (`TrayIconShown`). The window (resizable; opens tall enough for every item, up to the work area) shows countdowns and statuses, edits the list in place (auto-saves), and closes itself `autoCloseSeconds` after everything is up (`StartupAllUp`: an item that timed out is still watched, and the window waits for it) unless clicked or `stayOpen` is set (its "Keep this window open after startup" checkbox). Status colors: green check mark when up, amber timeouts, red failures (`StartupOutcome`, drawn by `_SmLvCustomDraw`). Each run appends one JSON line to `startup-history.jsonl` (per item: settings plus `launchMs`/`processMs`/`readyMs` since start), and its History view tabulates them. Runtime errors also go to `startup-errors.log`. `--logon` (the task), `--run` (the same, for tests, trigger "manual"), no args = the editor (tray menu → Startup items, opened through Explorer so it isn't elevated). Pure logic in `lib/startup-logic.ahk` and `lib/json.ahk`, tested by `tests/ahk/test-startup.ahk`
- `linux/startup/` — the Linux startup manager, the same feature with the same `startup.json`/history format: `startup_logic.py` (port of `startup-logic.ahk`), `startup_runner.py` (the run: launch, watch, time out; probes injected), `autostart_items.py` (takes `~/.config/autostart` entries over with `Hidden=true`, restores them; `$XDG_CONFIG_HOME/alttabsucks/startup.json`, history under `$XDG_STATE_HOME/alttabsucks`), `startup_manager.py` (GTK4 window, app id `org.alttabsucks.Startup`; processes from `/proc`, windows from `kwin-window-watch.js`, which it loads into KWin while it runs and which reports windows back over D-Bus and places the logon window bottom-right). The built-in AltTabSucks item starts the server/toast services and is ready when the server answers and the KWin script is loaded. `alttabsucks-startup.service` runs `--logon` (graphical-session.target). Off by default: `installer.sh startup-on|startup-off` (run by the server's `POST /settings`) enables it (taking over what was taken over before, else nothing: its notice asks) or disables it and gives the autostart entries back; `startup-enabled` exits 0 when it's on; install keeps it on only where it was on. Tests: `python3 -m unittest discover -s linux/startup/tests`
- `lib/tray-icon.ahk` — `TrayIconShown(hwnd)` and `TrayIconKeep()`: started at logon, AltTabSucks.ahk can come up before the taskbar, which loses its tray icon, and as an elevated process it doesn't get the `TaskbarCreated` broadcast that would re-add it. `TrayIconKeep` lets that message through and re-adds a missing icon for the first two minutes. `tests/windows/logon.ps1` checks the icon after a real logon (`tests/windows/tray-icon.ahk`)
- `Server/StartupItems.ps1` — takes Windows' Run-key/Startup-folder entries over when the startup manager is switched on (adds them to `startup.json`, switches them off via the `StartupApproved` values Task Manager uses, recording the previous value) and restores them when it's switched off or at uninstall. `installer.ps1 -Action startup-scan` lists entries that are on and not taken over (the manager's "not in this list yet" notice), and `-Action startup-import` (elevated) takes them over. `startup-on` asks before taking over (`-TakeOverStartup Ask|Yes|No`; Ask uses the answer stored before, else asks; with no console, as from the server, it decides nothing and the manager's notice asks). A No is stored as `takeOver: false` in `startup.json`, and the logon run then skips the notice (the editor still shows it). `startup-off` removes the logon task, gives the entries back and gives the AltTabSucks AHK task a logon trigger again (how AltTabSucks.ahk starts while the manager is off). Tests: `tests/ps/test-startup-items.ps1`
- `lib/utils.ahk` — stub loader that includes split utility modules
- `lib/globals.ahk` — shared configuration globals
- `lib/general.ahk` — general UI helpers and clipboard utilities
- `lib/window-management.ahk` — window/app management helpers
- `lib/explorer.ahk` — `FocusOrOpenFolder(path)` for folder hotkeys: activates an Explorer window/tab already showing the folder (switching tabs on Windows 11), launches it otherwise, and ignores repeat presses while a launch is still in flight. Use it instead of a bare `Run(folderPath)`, which opens a duplicate window on every press. It's the Hotkeys UI's `folder` type. Linux: `focusOrOpenFolder(path)` in `main.js`, with `FocusFolder` in `dbus_bridge.py` asking each Dolphin (`org.kde.dolphin-<pid>`, `/dolphin/Dolphin_N`, `isUrlOpen`/`openDirectories`) which window shows the folder
- `lib/listview-groups.ahk` — ListView group headers (`LvAddGroup`/`LvSetGroup`), used by tab search and the startup manager's History view (a group per run)
- `lib/explorer-logic.ahk` — its pure decision logic, tested by `tests/ahk/test-explorer.ahk`
- `lib/settings.ahk` — settings GUI and config persistence
- `lib/window-switcher.ahk` — typeahead window switcher with DWM preview
- `lib/chromium.ahk` — Chromium profile cycling + tab focus; dispatches to Firefox equivalents when `CHROMIUM_EXE = ""`
- `lib/firefox.ahk` — Firefox profile cycling + tab focus
- `lib/toast.ahk` — visual feedback overlays
- `lib/star-citizen.ahk` — SC-scoped hotkeys (`#HotIf WinActive("Star Citizen")`)

**Startup chain**: the server task fires at logon with no delay (priority 4, allowed on battery), and so does the AltTabSucks AHK task, which starts AltTabSucks.ahk elevated. With the startup manager on, the AltTabSucks Startup task fires instead of the AHK task's trigger, and the manager starts AltTabSucks.ahk first via the (then on-demand) AltTabSucks AHK task. Inside AltTabSucks.ahk, `_PostProfilesToServer`/`_PostFirefoxProfilesToServer` run after 2s and `_InitUiHotkeys` after 3s.

**Gitignored local files**: `lib/config.ahk`, `lib/app-hotkeys.ahk`, and `Server/token.txt` are never committed.


## AHK v1 vs v2

They are **not compatible** — check `#Requires` at the top of each file before editing.

| v1 | v2 |
|---|---|
| `MsgBox % var` | `MsgBox(var)` |
| `Send, text` | `Send("text")` |
| `#IfWinActive` | `#HotIf WinActive(...)` |
| `Loop, parse, str, delim` | `Loop Parse(str, delim)` |

## Hotkey Conventions

- General hotkeys: `^!+<key>` (Ctrl+Alt+Shift+key)
- App-scoped: wrap in `#HotIf WinActive("Window Title")` ... `#HotIf`
- `.tmp` files (`*.ahk.tmp.*`) are AHK reload artifacts — not source files

## Architecture Patterns

### Window Management (`lib/window-management.ahk`)
`ManageAppWindows(processName, exePath, mode)`:
- Filters to only WS_VISIBLE, unowned windows (avoids Discord tray, child dialogs)
- `"cycle"`: none → launch; 1 → toggle minimize/activate; 2+ → advance through list
- `"toggle"`: active → minimize all; inactive → activate first visible
- On activate, shows `ShowProfileToast` with app name (via `_SwitcherExeName`) and titlebar color
- `exePath` can be a `Func` object (e.g. `() => LaunchStoreApp(...)`) for Store/MSIX apps
- `CYCLE_SINGLE_AS_TOGGLE` global (default `false`): cycle mode falls back to toggle when only one window

### Settings GUI (`lib/settings.ahk`)
`ShowSettingsGui()` — opened via `^!+,`. Themed dark/light, resizable, categorized:
- **Browser**: Chromium EXE/UserData, Firefox EXE/profiles.ini (with Browse buttons)
- **Window Cycling**: `CYCLE_SINGLE_AS_TOGGLE` checkbox
- **Window Switcher**: preview toggle (`SWITCHER_SHOW_PREVIEW`), preview side (`SWITCHER_PREVIEW_SIDE`: "right"/"left"), preview size slider (`SWITCHER_PREVIEW_SIZE`: 10–200%)
- **Appearance**: `THEME` dropdown ("auto"/"light"/"dark")

`_WriteConfigFile()` persists all settings to `lib/config.ahk` (gitignored). Browser path changes trigger `Reload()`; all other changes take effect immediately without reload.

### Window Switcher (`lib/window-switcher.ahk`)
`ShowWindowSwitcher(dir := "down")` — typeahead Alt+Tab replacement. Hotkeys: `!Tab` (down), `!+Tab`/`!vkC0` (up, backtick), `!WheelDown`/`!WheelUp`.

**Globals**: `SWITCHER_SHOW_PREVIEW`, `SWITCHER_PREVIEW_SIDE`, `SWITCHER_PREVIEW_SIZE`.

**Behavior**:
- Lists all visible, unowned, non-cloaked top-level windows in Z-order; defaults to row 2 (previous window)
- Typeahead filters by exe name + title; `_SwitcherExeName` maps/capitalises process names
- Two-column layout (exe name | title), column width dynamic from longest exe name
- Dark/light themed via `_ApplySwitcherTheme`; DWM rounded corners (Win11)
- **Activation**: popup always activates immediately when all held modifiers are released; no persistent mode
- **Mod-release detection**: uses `GetKeyState(mod, "P")` (physical state) to ignore AHK synthetic key-ups
- **Alt+char typeahead**: `WM_SYSKEYDOWN` intercepted, `ToUnicodeEx` (Alt-stripped) translates to char, `EM_REPLACESEL` inserts into edit, `EM_SETSEL` clears auto-select-all
- `_SwitcherRefresh`: Win32 DllCalls throughout (GetTopWindow, GetWindowLong, GetWindowTextW, QueryFullProcessImageNameW with PID cache, WM_SETREDRAW batching)
- `_SwitcherAutoActivateTimer`: started after `g.Show()` (not before `_SwitcherRefresh`) so delay is measured from when popup is visible

**DWM Thumbnail Preview** (`_SwitcherPreviewTimer`, 30ms debounce):
- `DwmRegisterThumbnail(previewHwnd, targetHwnd)` — compositor renders at display refresh rate, zero CPU
- `DwmQueryThumbnailSourceSize` → aspect-correct scaling (max `640×SWITCHER_PREVIEW_SIZE/100` × `400×SWITCHER_PREVIEW_SIZE/100`)
- Preview GUI uses `+ToolWindow` so it is excluded from the switcher's own window list
- `_SwitcherPreviewClose()` called on all close paths: `CloseSwitcher`, `_SwitcherActivate`, Escape, `_SwitcherWMActivate`

### Chromium Profile Cycling (`lib/chromium.ahk`)
Browser is configured via `CHROMIUM_EXE` and `CHROMIUM_USERDATA` globals in `lib/config.ahk`. At startup, `_InitChromiumState()`:
- Saves the foreground-lock timeout via `SPI_GETFOREGROUNDLOCKTIMEOUT` and sets it to 0 so `WinActivate` can always steal focus; restores it on exit via `OnExit(_RestoreFgLockTimeout)`
- Reads `Server\token.txt` into `_serverToken` for authenticating HTTP requests
- Derives `_chromiumExe` (bare filename) via `SplitPath` and populates `_chromiumProfileDirCache` from the browser's `Local State` JSON. Fallback for browsers without `info_cache` (e.g. Opera): scans the user data dir for `Default`/`Profile N` subdirectories, then falls back to a single `"Default"` entry so the extension Options dropdown always has at least one choice
- When Firefox is configured instead (`CHROMIUM_EXE = ""`), detects it via the Windows registry (`HKLM\SOFTWARE\Mozilla\Mozilla Firefox`)

All window filters use `"ahk_class Chrome_WidgetWin_1 ahk_exe " . _chromiumExe`. All WinHttp requests include `X-AltTabSucks-Token` header.

`CycleChromiumProfile(profileName)` dispatches to `CycleFirefoxProfile(profileName)` when `CHROMIUM_EXE = ""`. Otherwise uses a two-level HWND cache:
1. Fetch active tab titles from AltTabSucks (`GET /activetitles?profile=`) → build `titlesKey`
2. Cache hit (same `titlesKey` + valid HWNDs) → reuse list; miss → enumerate by window class+exe, match by title
3. Cycle via `Mod(currentIdx, length) + 1`; sample titlebar color; `WinActivate`; show toast

`CycleChromiumProfile(ALL_PROFILES, launchProfileName)` (`"__all__"`, same sentinel as the hotkeys UI and Linux port) cycles every visible browser window regardless of profile (Chromium or Firefox, via `_VisibleBrowserWindows` + `_ActivateNextWindow`); with none open it launches `launchProfileName`.

### Tab Focus (`lib/chromium.ahk`)
`FocusTab(profileName, urlPatterns, openUrl)` dispatches to `FocusTabFirefox` when `CHROMIUM_EXE = ""`. Otherwise:
- `urlPatterns` is a single string or an Array of strings; all matching tabs across all patterns are unioned and cycled together
1. **Steals focus to a browser window before HTTP requests** — required to preserve AHK input eligibility
2. `GET /findtab` called once per pattern; results unioned (deduped), each pattern's server sort order preserved (audible first, then leftmost)
3. Cycle index resets when arriving from outside the browser
4. `POST /switchtab` → extension dequeues within 50ms via `chrome.tabs.update` + `chrome.windows.update`
5. Polls with chained 50ms timers (up to 1.5s) until a browser window is active, then shows toast

With no browser window open, `FocusTab` skips `/findtab` entirely and launches the browser: the server keeps a closed browser's last tab list (the extension can't report its own exit), so any match would be a dead tab. `FocusTabFirefox` has the same fast path.

### Firefox Profile Cycling (`lib/firefox.ahk`)
Firefox is configured via `FIREFOX_EXE` and `FIREFOX_PROFILE_INI` globals in `lib/config.ahk`. At startup, `_InitFirefoxState()`:
- Parses `profiles.ini` via `ReadFirefoxProfilesInfo()` to build a `displayName → absPath` map
- Posts the profile name list to `POST /profiles` after a 2-second delay (Firefox starts slowly)

`CycleFirefoxProfile(profileName)`: same two-level HWND cache pattern as Chromium, using `"ahk_class MozillaWindowClass ahk_exe firefox.exe"`. Falls back to all visible Firefox windows when the server has no data for the profile. Only launches a new Firefox instance if no windows exist at all (avoids "Firefox is already running" error).

`FocusTabFirefox(profileName, urlPatterns, openUrl)`: same query/cycle pattern as `FocusTab`. When no matching tabs are found and Firefox is already running, POSTs `{profile, openUrl}` to `/switchtab` so the extension opens the URL via `chrome.tabs.create` — never runs `firefox.exe` while Firefox is open to avoid the "already running" IPC error. Only falls back to `Run(firefox.exe -P ...)` when no Firefox windows exist at all.

**Profile names**: use the `Name=` field from `profiles.ini` (visible at `about:profiles` in Firefox). This is what `_firefoxProfileDirCache` keys on and what the extension Options dropdown shows.

### BrowserExtension (`BrowserExtension/background.js`)
MV3 service worker with a dual role:
- **Push**: calls `POST /tabs` with current tab state on every tab event (`onCreated`, `onRemoved`, `onUpdated` title/URL change, `onFocusChanged`, etc.)
- **Pull**: polls `GET /switchtab?profile=` every 50ms; on a 200 response:
  - If `cmd.openUrl` is set: calls `chrome.tabs.create({ url })` (used by Firefox to avoid "already running" errors)
  - Otherwise: calls `chrome.tabs.update(tabId, { active: true })` and, if `chrome.windows` is available (Chrome only), `chrome.windows.update(windowId, { focused: true })`

**Keepalive**: Chrome suspends MV3 service workers between events, which would stop the 50ms poll. Prevented by `chrome.runtime.getPlatformInfo(() => setTimeout(keepAlive, 20000))` — a known workaround.

**URL normalization**: tabs are posted with URL truncated to `origin + first path segment` (e.g. `https://mail.google.com/mail` not the full URL). URL patterns in `FocusTab` must match this normalized form.

**Dual manifests**: `manifest.json` is for Chrome (includes `windows` permission); `manifest-firefox.json` is for Firefox (omits `windows` — Firefox MV3 rejects it, and `chrome.windows` is gated on `if (chrome.windows)` in background.js). The Firefox packaging script swaps in `manifest-firefox.json` before signing. Never merge the two manifests back into one.

**Options page**: profile dropdown auto-populated from `GET /profiles` on open; refresh button (↺) re-fetches. On save, if profile name changed, calls `DELETE /tabs?profile=<oldName>` to remove stale server-side tab state.

**Icons**: `BrowserExtension/icons/` — generated by `dev-scripts/generate-icons.ps1` (requires `System.Drawing`). Regenerate if icon design changes.

### AltTabSucks Server (`Server/AltTabSucksServer.ps1`)
CORS is restricted to `chrome-extension://` and `moz-extension://` origins. All non-OPTIONS requests require the `X-AltTabSucks-Token` header matching `token.txt`. `GET /switchtab` ignores requests from browser-page origins (present `Origin` that isn't an extension) to prevent simple-request queue drain attacks.

Endpoints:
- `POST /tabs` — store tab state for a profile (called by extension on every tab event); body capped at 1 MB
- `DELETE /tabs?profile=` — remove a profile's tab state (called by options page when profile name changes)
- `GET /tabs` — return all stored profile tab state as JSON
- `GET /activetitles?profile=` — newline-separated active tab titles per window
- `GET /findtab?profile=&url=` — `windowId|tabId` lines matching URL pattern (wildcard-escaped before `-like`); sorted micActive → audible → leftmost
- `POST /switchtab` — queue a tab-focus command; accepts `{profile, windowId, tabId}` or `{profile, openUrl}`; body capped at 4 KB
- `GET /switchtab?profile=` — dequeue pending command for a profile
- `POST /profiles` — AHK pushes browser profile display-name list at startup
- `GET /profiles` — extension Options page fetches to populate profile dropdown
- `GET /debugtabs` — full state dump (shown by `^!+l` overlay)

### Firefox Extension Packaging (`dev-scripts/package-firefox-extension.ps1`)
Packages and optionally signs the Firefox extension for sideloading:
- **Unsigned** (default): zips `BrowserExtension/` with `manifest-firefox.json` swapped in as `manifest.json`
- **Signed** (`-Sign`): stages a temp dir, runs `web-ext sign --channel unlisted` against AMO, auto-increments the patch version, renames output to `AltTabSucks-firefox.xpi`, writes version back to both manifests
- AMO credentials stored in `.amo-credentials` (gitignored); script prompts on first run
- Requires Node.js (script offers to install via `winget` if missing)
- Gecko extension ID: `alttabsucks@piratesailing.com`

### Game Automation (`lib/star-citizen.ahk`)
Uses `W_Pressed_Flag` as a coordination flag: `~w` sets it on keydown; looping hotkeys check it to allow user interruption by pressing `w`.

## AutoHotkey Resources

- AHK v2 docs: https://www.autohotkey.com/docs/v2/
- AHK v1 docs: https://www.autohotkey.com/docs/v1/
- Key notation: `^`=Ctrl, `!`=Alt, `+`=Shift, `#`=Win, `~`=pass-through
