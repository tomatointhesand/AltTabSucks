; wine-guard.ahk - runs inside a Wine game's prefix, on its wineserver, next to the game
; (run-wine-guard.sh starts it with the game's own wine and the portable AutoHotkey background
; input downloads; a LUG sc-launch.sh calls that for Star Citizen).
;
; Why: Wine keeps its own idea of which keys are down. Leave the game with Alt held - Alt+Tab, or
; any Alt shortcut that takes you to another window - and you let go of Alt somewhere Wine can't
; see, so for Wine it stays down. Back in the game, the next F4 (Star Citizen's camera key) is
; Alt+F4, and Wine closes the game, as Windows would. Ctrl, Shift and Win stick the same way.
;
; While the game's window is the active one, this:
;   - releases Alt, Ctrl, Shift and Win each time the game becomes active again, and
;   - sends F4 to the game as a plain F4, never as Alt+F4. A real Alt+F4 is the desktop's to take
;     before Wine ever sees it, so inside Wine Alt+F4 only ever means a stuck Alt.
; Releasing Alt on its own would put the window in menu mode (which swallows the next keys), so
; a do-nothing key (vkE8, AutoHotkey's own mask key) goes first.
;
; Args: GAME.exe [WATCH.exe ...] - the game's process name, then the programs whose life this
; follows (default: the game): it exits once none of them has had a window (hidden ones count)
; for 10 s, or after 2 minutes if none ever started. Tests: tests/test_wine_guard.py.

#Requires AutoHotkey v2.0
#NoTrayIcon
#SingleInstance Off
Persistent
DetectHiddenWindows(true)
SendMode("Input")
InstallKeybdHook()

game := A_Args.Length ? A_Args[1] : "StarCitizen.exe"
watched := []
loop A_Args.Length - 1
    watched.Push(A_Args[A_Index + 1])
if !watched.Length
    watched.Push(game)

GameActive() => WinActive("ahk_exe " game)
WineHolds(vk) => DllCall("GetAsyncKeyState", "int", vk, "short") & 0x8000

ReleaseModifiers() {
    Send("{Blind}{vkE8}{LAlt up}{RAlt up}{LCtrl up}{RCtrl up}{LShift up}{RShift up}{LWin up}{RWin up}")
}

#HotIf GameActive()
$*F4:: {
    if WineHolds(0x12)  ; VK_MENU: either Alt
        Send("{Blind}{vkE8}{LAlt up}{RAlt up}")
    Send("{Blind}{F4 down}")
}
$*F4 up::Send("{Blind}{F4 up}")
#HotIf

wasActive := GameActive()
SetTimer(WatchFocus, 100)
WatchFocus() {
    global wasActive
    active := GameActive()
    if active && !wasActive
        ReleaseModifiers()
    wasActive := active
}

started := A_TickCount
lastSeen := 0
SetTimer(WatchLife, 1000)
WatchLife() {
    global lastSeen
    for name in watched
        if WinExist("ahk_exe " name) {  ; ProcessExist doesn't find processes under Wine; a window does
            lastSeen := A_TickCount
            return
        }
    if lastSeen ? A_TickCount - lastSeen > 10000 : A_TickCount - started > 120000
        ExitApp(0)
}
