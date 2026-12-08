; tab-search-logic.ahk - pure decisions for lib/tab-search.ahk, tested by tests/ahk/test-tab-search.ahk.
#Requires AutoHotkey v2.0

; Which monitor the tab search popup opens on, by the Hotkeys page's setting
; (%LOCALAPPDATA%\AltTabSucks\settings.json, Server/OsSettings.ps1):
;   "mouse"    the one the mouse pointer is on (the default)
;   "primary"  the primary monitor
;   "browser"  the browser window's (its centre), when a browser window is in front; else the
;              pointer's
; browserRect: {x, y, w, h} of the browser window in front, or "" when it isn't one. monitors: an
; Array of {l, t, r, b}, by monitor number. Anything that lands on no monitor gives the primary.
_TabSearchMonitorFor(mode, browserRect, mouseX, mouseY, monitors, primary) {
    if mode = "browser" && IsObject(browserRect) {
        if n := _MonitorAt(monitors, browserRect.x + browserRect.w // 2, browserRect.y + browserRect.h // 2)
            return n
    }
    if mode = "mouse" || mode = "browser" {
        if n := _MonitorAt(monitors, mouseX, mouseY)
            return n
    }
    return primary
}

_MonitorAt(monitors, x, y) {
    for i, m in monitors
        if x >= m.l && x < m.r && y >= m.t && y < m.b
            return i
    return 0
}

; The setting from settings.json's text ("" when there's no file): unknown values give "mouse".
_TabSearchMonitorSetting(jsonText) {
    try {
        mode := Json_Parse(jsonText).Get("tabSearchMonitor", "mouse")
        if mode = "primary" || mode = "mouse" || mode = "browser"
            return mode
    }
    return "mouse"
}

; The popup's client size, from tab-search-size.json's text ("" when there's none: the default),
; kept within the work area it opens on and never below the minimum. {w, h} in the GUI's units.
_TabSearchPopupSize(jsonText, maxW, maxH) {
    static minW := 480, minH := 300
    w := 780, h := 560
    try {
        m := Json_Parse(jsonText)
        sw := m.Get("width", 0), sh := m.Get("height", 0)
        if IsNumber(sw) && IsNumber(sh) && sw > 0 && sh > 0
            w := Integer(sw), h := Integer(sh)
    }
    w := Max(minW, Min(w, maxW))
    h := Max(minH, Min(h, maxH))
    return {w: w, h: h}
}
