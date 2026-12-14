; press.ahk - presses a hotkey on the desktop for tests/windows/e2e.ps1, then reports which window
; ended up in front, and the toast if one showed. Args: results file, keys (Send syntax; "" just
; reports), and optionally the exe of a window to activate first (to press the hotkey "from
; outside" the browser).

#Requires AutoHotkey v2.0
#Include %A_ScriptDir%\append.ahk
#NoTrayIcon

out := A_Args[1]
keys := A_Args[2]
toast := "", toastX := 0, toastY := 0  ; the toast, if one shows (_WatchToast)
try FileDelete(out)

if A_Args.Length >= 3 {
    target := "ahk_exe " A_Args[3]
    if !WinWait(target, , 15) {
        AppendSafely("error=no window for " A_Args[3] "`n", out)
        ExitApp(1)
    }
    WinActivate(target)
    WinWaitActive(target, , 5)
}
before := WinExist("A") ? WinGetProcessName("A") : ""

; SendLevel 1: hotkeys ignore input from other AutoHotkey scripts sent at the default level 0.
SendLevel(1)
if keys != "" {
    SendEvent(keys)
    ; Until things settle: the front window (and its title, which a tab switch changes) and the
    ; Edge windows' places unchanged for 600 ms. Not before 1.2 s (FocusTab brings the browser
    ; forward first and switches the tab a moment later), not after 3 s.
    start := A_TickCount, last := "", since := A_TickCount
    loop {
        Sleep(100)
        _WatchToast()
        now := _Scene()
        if now != last
            last := now, since := A_TickCount
        else if A_TickCount - start >= 1200 && A_TickCount - since >= 600
            break
    } until A_TickCount - start >= 3000
}

; The first AltTabSucks toast to show (ShowProfileToast: an always-on-top AutoHotkey tool window
; with no title bar, up for 500 ms; its title is the script's name, as for any GUI not given one):
; its text and center, checked against the front window at the end.
_WatchToast() {
    global toast, toastX, toastY
    if toast != ""
        return
    for hwnd in WinGetList("ahk_class AutoHotkeyGUI") {
        try {
            style := WinGetStyle(hwnd), ex := WinGetExStyle(hwnd)
            if !(style & 0x10000000) || (style & 0xC00000) || (ex & 0x88) != 0x88  ; WS_VISIBLE, WS_CAPTION; WS_EX_TOPMOST|WS_EX_TOOLWINDOW
                continue
            if WinGetTitle(hwnd) = "AltTabSucks_TabSearch"
                continue
            text := Trim(StrSplit(WinGetText(hwnd), "`n", "`r")[1])
            if text = ""
                continue
            WinGetPos(&x, &y, &w, &h, hwnd)
            toast := text, toastX := x + w // 2, toastY := y + h // 2
            return
        }
    }
}

_Scene() {
    s := WinExist("A") "|" (WinExist("A") ? WinGetTitle("A") : "")
    for hwnd in WinGetList("ahk_class Chrome_WidgetWin_1 ahk_exe msedge.exe") {
        try {
            WinGetPos(&x, &y, &w, &h, hwnd)
            s .= ";" hwnd ":" x "," y "," w "," h
        }
    }
    return s
}

; Also: the front window's handle, the screen width, and each visible Edge window's position, so
; the test can tell cycling (which window is in front) and split snapping (side by side) apart.
edge := ""
for hwnd in WinGetList("ahk_class Chrome_WidgetWin_1 ahk_exe msedge.exe") {
    if !(WinGetStyle(hwnd) & 0x10000000) || WinGetTitle(hwnd) = ""  ; WS_VISIBLE
        continue
    WinGetPos(&x, &y, &w, &h, hwnd)
    edge .= (edge ? ";" : "") hwnd ":" x "," y "," w "," h
}
; And any AltTabSucks popups on screen (error/notice dialogs explain a hotkey that did nothing).
guis := ""
for hwnd in WinGetList("ahk_class AutoHotkeyGUI")
    if WinGetStyle(hwnd) & 0x10000000
        guis .= (guis ? " | " : "") RegExReplace(WinGetText(hwnd), "\s+", " ")
; Was the toast on the window in front at the end (where the hotkey took you)?
toastOnFront := 0
if toast != "" && WinExist("A") {
    WinGetPos(&fx, &fy, &fw, &fh, "A")
    toastOnFront := toastX >= fx && toastX < fx + fw && toastY >= fy && toastY < fy + fh
}
DetectHiddenWindows(false)
AppendSafely("toast=" toast "`ntoastOnFront=" toastOnFront "`n", out)
AppendSafely("before=" before "`nactive=" (WinExist("A") ? WinGetProcessName("A") : "")
    . "`nhwnd=" WinExist("A") "`ntitle=" (WinExist("A") ? WinGetTitle("A") : "") "`nscreen=" A_ScreenWidth
    . "`nedge=" edge "`nguis=" guis "`n", out)
ExitApp(0)
