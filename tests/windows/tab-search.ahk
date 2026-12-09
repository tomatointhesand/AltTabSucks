; tab-search.ahk - drives the tab search popup (lib/tab-search.ahk) for tests/windows/e2e.ps1, like a
; person would. Args: results file, then steps, run in order:
;   open           press Alt+A and wait for the popup
;   type:<text>    set the search box's text (fires the same change event as typing)
;   key:<keys>     press keys (Send syntax) while the popup is in front, e.g. key:{Down}, key:^w
;   read           log the list's rows ("row=<title>`t<address>")
;   click:title    click the first result row's title with the mouse (a single click opens it)
;   click:x        click the first result row's ✕ (closes that tab)
;                  Both move down the list a few pixels at a time from its top (past the section
;                  header) until the click does something: the popup closes, or a row goes.
;   size           log the popup's client size ("size=<w>x<h>")
;   resize:<dw>,<dh>  make the popup that much bigger, as dragging its frame would
;   wait:<ms>      pause
; Logs "popup=open|closed" after every step, and "error=..." if a step can't run.

#Requires AutoHotkey v2.0
#Include %A_ScriptDir%\append.ahk
#NoTrayIcon

out := A_Args[1]
try FileDelete(out)
Log(line) => AppendSafely(line "`n", out)
popup := "AltTabSucks_TabSearch ahk_class AutoHotkeyGUI"
SetTitleMatchMode(3)  ; exact title
; A step that throws is a failed step, not an error dialog left on the VM's desktop: log it and
; finish, so e2e reads the error (and "done") at once instead of waiting out its timeout.
OnError((e, *) => (Log("error=" e.Message " (" e.What ")"), Log("popup=" (WinExist(popup) ? "open" : "closed")), Log("done"), ExitApp(1)))

; SendLevel 1: the popup's keys are AltTabSucks hotkeys, which ignore level-0 input from other scripts.
SendLevel(1)
for step in A_Args {
    if A_Index = 1
        continue
    colon := InStr(step, ":")
    name := colon ? SubStr(step, 1, colon - 1) : step
    arg := colon ? SubStr(step, colon + 1) : ""
    switch name {
        case "open":
            ; Up to three tries: the popup closes when it loses focus, and a window the previous
            ; step brought forward (Enter switching Edge to a tab) can take focus a moment late.
            loop 3 {
                SendEvent("!a")
                if !WinWait(popup, , 10)
                    continue
                WinWaitActive(popup, , 3)
                Sleep(500)
                if WinExist(popup)
                    break
                Log("retry=the popup closed again right after opening")
            }
            if !WinExist(popup) {
                Log("error=popup didn't open")
                break
            }
        case "type":
            ControlSetText(arg, "Edit1", popup)
            Sleep(700)
        case "key":
            if WinExist(popup)
                WinActivate(popup), WinWaitActive(popup, , 3)
            SendEvent(arg)
            Sleep(1000)
        case "read":
            try {
                for row in StrSplit(ListViewGetContent("", "SysListView321", popup), "`n", "`r")
                    Log("row=" row)
            } catch as e {
                Log("error=can't read the list: " e.Message)
            }
        case "click":
            ClickFirstRow(arg)
        case "size":
            WinGetClientPos(, , &cw, &ch, popup)
            Log("size=" cw "x" ch)
        case "resize":
            d := StrSplit(arg, ",")
            WinGetPos(&wx, &wy, &ww, &wh, popup)
            WinMove(, , ww + d[1], wh + d[2], popup)
            Sleep(1200)  ; the popup keeps the size 400 ms after the last change
        case "wait":
            Sleep(Integer(arg))
    }
    Log("popup=" (WinExist(popup) ? "open" : "closed"))
}
Log("done")
ExitApp(0)

ClickFirstRow(which) {
    WinActivate(popup), WinWaitActive(popup, , 3)
    ControlGetPos(&lx, &ly, &lw, &lh, "SysListView321", popup)
    ; An open tab's ✕ is the row's last 36 px, left of the scroll bar when there is one.
    scroll := ControlGetStyle("SysListView321", popup) & 0x200000 ? SysGet(2) : 0  ; WS_VSCROLL, SM_CXVSCROLL
    x := which = "x" ? lx + lw - 2 - scroll - 18 : lx + 80
    before := RowCount()
    Log("rows-before=" before)
    if before < 1 {
        Log("error=no rows to click")
        return
    }
    CoordMode("Mouse", "Client")
    y := ly + 4
    while y < ly + 140 {
        Click(x, y)
        Sleep(400)
        if !WinExist(popup) || RowCount() < before {
            Log("clicked=" which " at y+" (y - ly))
            return
        }
        y += 6
    }
    Log("error=clicking " which " did nothing")
}

RowCount() {
    try return ListViewGetContent("Count", "SysListView321", popup)
    return -1
}
