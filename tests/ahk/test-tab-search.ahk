; test-tab-search.ahk - tests for lib/tab-search-logic.ahk: which monitor the tab search popup
; opens on. See dev-scripts/run-ahk-tests.sh.

#Requires AutoHotkey v2.0
#NoTrayIcon
#Include %A_ScriptDir%\assert.ahk
#Include %A_ScriptDir%\..\..\lib\json.ahk
#Include %A_ScriptDir%\..\..\lib\tab-search-logic.ahk

; Two monitors side by side; the primary is number 2 (on the right).
MONS := [{l: 0, t: 0, r: 1920, b: 1080}, {l: 1920, t: 0, r: 4480, b: 1440}]
PRIMARY := 2
BROWSER_LEFT := {x: 100, y: 100, w: 1200, h: 800}   ; a browser window on monitor 1

AssertEq(_TabSearchMonitorFor("primary", BROWSER_LEFT, 50, 50, MONS, PRIMARY), 2, "primary: wherever the browser and the mouse are")
AssertEq(_TabSearchMonitorFor("mouse", BROWSER_LEFT, 3000, 500, MONS, PRIMARY), 2, "mouse: the pointer's monitor")
AssertEq(_TabSearchMonitorFor("mouse", "", 10, 10, MONS, PRIMARY), 1, "  ...on the left one too")
AssertEq(_TabSearchMonitorFor("browser", BROWSER_LEFT, 3000, 500, MONS, PRIMARY), 1, "browser: the browser window's monitor, not the pointer's")
AssertEq(_TabSearchMonitorFor("browser", "", 3000, 500, MONS, PRIMARY), 2, "  ...no browser in front: the pointer's")
AssertEq(_TabSearchMonitorFor("browser", "", 10, 10, MONS, PRIMARY), 1, "  ...on the left one too")
AssertEq(_TabSearchMonitorFor("browser", {x: -5000, y: 0, w: 100, h: 100}, 10, 10, MONS, PRIMARY), 1,
    "  ...a browser window off every monitor: the pointer's")
AssertEq(_TabSearchMonitorFor("mouse", "", -10, -10, MONS, PRIMARY), 2, "a pointer off every monitor: the primary")
AssertEq(_MonitorAt(MONS, 1920, 0), 2, "an edge belongs to the monitor that starts there")

AssertEq(_TabSearchMonitorSetting('{"tabSearchMonitor": "browser"}'), "browser", "the setting from settings.json")
AssertEq(_TabSearchMonitorSetting(""), "primary", "  ...no file: the primary")
AssertEq(_TabSearchMonitorSetting("not json"), "primary", "  ...an unreadable one too")
AssertEq(_TabSearchMonitorSetting('{"tabSearchMonitor": "left"}'), "primary", "  ...an unknown value too")

AssertDone()
