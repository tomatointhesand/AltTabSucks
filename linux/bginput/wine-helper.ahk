; wine-helper.ahk - runs inside a Wine/Proton app's prefix, on its wineserver, for linux/bginput's
; brief switch (wine_target.py starts it with that app's own wine and a portable AutoHotkey).
;
; Why from inside Wine: once you leave a Wine game, Wine makes its desktop window its active
; window. Activating the game from here makes it Wine's active window again (Wine also asks KWin to
; bring it forward; background_input.py puts your window back right after), and input sent through
; Wine's SendInput then goes straight to the game: keys and mouse look, without moving your desktop
; pointer. Bringing the game forward through KWin instead and typing through /dev/uinput doesn't
; reach it (the pointer stays on your monitor and the game hasn't grabbed input yet).
;
; Reads commands on stdin, one per line, answers each on stdout:
;   target EXE                     the app to send to (its process name, e.g. StarCitizen.exe)
;   burst STEP|STEP|...            STEP: down KEY, up KEY, wait MS, move DX DY, click BUTTON;
;                                  activates the app first -> "ok", or "notfg EXE" when it
;                                  wouldn't become active (nothing sent: it would go to EXE)
;   fg                             -> "fg EXE"
; Exits when stdin closes.

#Requires AutoHotkey v2.0
#NoTrayIcon
#SingleInstance Off
SendMode("Input")
CoordMode("Mouse", "Screen")

stdin := FileOpen("*", "r")
stdout := FileOpen("*", "w")
Reply(s) {
    stdout.WriteLine(s)
    stdout.Read(0)  ; flush
}
Foreground() {
    try return WinGetProcessName("A")
    return ""
}

target := ""
settleMs := 150
Reply("ready")
; ReadLine blocks until a line comes; "" only when stdin closed (no command is empty). AtEOF
; can't be used: on a pipe it's true whenever nothing is waiting yet.
loop {
    line := Trim(stdin.ReadLine(), " `r`n")
    if line = ""
        break
    sp := InStr(line, " ")
    cmd := sp ? SubStr(line, 1, sp - 1) : line
    arg := sp ? SubStr(line, sp + 1) : ""
    switch cmd {
        case "target":
            target := arg
            Reply("ok")
        case "fg":
            Reply("fg " Foreground())
        case "burst":
            if target != "" && Foreground() != target {
                try WinActivate("ahk_exe " target)
                if !WinWaitActive("ahk_exe " target, , 1) {
                    Reply("notfg " Foreground())
                    continue
                }
                Sleep(settleMs)  ; the game picks its input back up a moment after activation
            }
            try {
                for step in StrSplit(arg, "|") {
                    w := StrSplit(step, " ")
                    switch w[1] {
                        case "down": Send("{Blind}{" w[2] " down}")
                        case "up": Send("{Blind}{" w[2] " up}")
                        case "wait": Sleep(Integer(w[2]))
                        case "move": MouseMove(Integer(w[2]), Integer(w[3]), 0, "R")
                        case "click": Click(w[2])
                    }
                }
                Reply("ok")
            } catch as e
                Reply("error " e.Message)
        default:
            Reply("error unknown command " cmd)
    }
}
ExitApp(0)
