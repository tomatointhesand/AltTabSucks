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
AssertEq(_TabSearchMonitorSetting(""), "mouse", "  ...no file: the mouse's")
AssertEq(_TabSearchMonitorSetting("not json"), "mouse", "  ...an unreadable one too")
AssertEq(_TabSearchMonitorSetting('{"tabSearchMonitor": "left"}'), "mouse", "  ...an unknown value too")

; ---- the popup's size ---------------------------------------------------------------------------
s := _TabSearchPopupSize("", 2000, 1200)
AssertEq(s.w "x" s.h, "780x560", "no size saved: the default")
s := _TabSearchPopupSize('{"width": 1100, "height": 700}', 2000, 1200)
AssertEq(s.w "x" s.h, "1100x700", "the saved size")
s := _TabSearchPopupSize('{"width": 3000, "height": 2000}', 1800, 1000)
AssertEq(s.w "x" s.h, "1800x1000", "  ...made to fit a smaller monitor")
s := _TabSearchPopupSize('{"width": 100, "height": 50}', 1800, 1000)
AssertEq(s.w "x" s.h, "480x300", "  ...never below the minimum")
s := _TabSearchPopupSize('not json', 1800, 1000)
AssertEq(s.w "x" s.h, "780x560", "  ...an unreadable file: the default")
s := _TabSearchPopupSize('{"width": "wide", "height": 5}', 1800, 1000)
AssertEq(s.w "x" s.h, "780x560", "  ...nonsense: the default")

AssertDone()
