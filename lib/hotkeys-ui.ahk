; hotkeys-ui.ahk - runtime side of the web hotkeys UI (http://localhost:9876/hotkeys-ui).
; lib/app-hotkeys.ahk is the UI's source of truth: the server parses its recognizable single-line
; hotkeys for the page and rewrites just those lines on Save (Server/AppHotkeys.ps1). This file
; reloads the script when app-hotkeys.ahk changes.

; Startup, via the server: folds a leftover lib\hotkeys.json from the earlier JSON-based UI back
; into app-hotkeys.ahk, or adds starter hotkeys from lib\hotkeys.template.json (__PROFILE__ filled
; in by the browser's default profile): the whole set to a file with no hotkeys yet, and starter
; hotkeys for new features to any file, switched off if their key is taken. Each happens once;
; the watcher below then reloads to apply the result.
_InitUiHotkeys(attempt := 1) {
    try {
        resp := _UiServerPost("/init-hotkeys", '{"profile":"' JsonEscape(_DefaultBrowserProfile()) '"}')
        if resp = ""
            return
        dropped := RegExMatch(resp, '"dropped":\[[^\]]+\]') ? " Some couldn't be added - see the Hotkeys UI save report." : ""
        if RegExMatch(resp, '"folded":\s*(\d+)', &m) && m[1] > 0
            TrayTip("Moved " m[1] " Hotkeys UI bindings into app-hotkeys.ahk." dropped " Press Ctrl+Alt+/ to view and edit them.", "AltTabSucks")
        else if (notice := Json_Parse(resp).Get("notice", "")) != ""
            TrayTip(notice, "AltTabSucks")
    } catch {
        if attempt < 10  ; server may still be starting
            SetTimer(() => _InitUiHotkeys(attempt + 1), -3000)
    }
}
; POSTs to the local server. Throws if it can't be reached; on an error response shows it and
; returns "".
_UiServerPost(path, body) {
    http := ComObject("WinHttp.WinHttpRequest.5.1")
    http.Open("POST", "http://localhost:9876" path, false)
    http.SetRequestHeader("Content-Type", "application/json")
    http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
    http.Send(body)
    if http.Status = 200
        return http.ResponseText
    TrayTip(path ": HTTP " http.Status " " http.ResponseText, "AltTabSucks: Hotkeys UI", "Iconx")
    return ""
}
; "Default"-dir profile for Chromium browsers, "default-release" (or the first) for Firefox.
_DefaultBrowserProfile() {
    cache := CHROMIUM_EXE != "" ? _chromiumProfileDirCache : _firefoxProfileDirCache
    for name, dir in cache
        if dir = "Default" || name = "default-release"
            return name
    for name in cache
        return name
    return ""
}
SetTimer(_InitUiHotkeys, -3000)

; Reload when app-hotkeys.ahk changes (a UI save or a hand edit) - but only once the whole script
; validates. Reload() into a file with an error would stop every hotkey behind an error dialog;
; instead the running script keeps going and the error is shown until the file is fixed.
_UiHotkeysContent() {
    path := A_ScriptDir "\lib\app-hotkeys.ahk"
    try return FileRead(path, "UTF-8")
    return ""
}
; By content, not by modified time: that's to the second in AHK, so a second save in the same second
; (two quick saves from the page) used to go unnoticed.
_UiHotkeysWatch() {
    global _uiHotkeysLast
    if (text := _UiHotkeysContent()) == _uiHotkeysLast
        return
    _uiHotkeysLast := text
    if (err := _ValidateScript()) = ""
        Reload()
    else
        TrayTip(SubStr(err, 1, 250), "AltTabSucks: app-hotkeys.ahk not reloaded", "Iconx")
}
; Load-checks the script in a separate process (/Validate doesn't touch this running instance).
; Returns its error text, or "" if it would load.
_ValidateScript() {
    errFile := A_Temp "\AltTabSucks-validate.txt"
    try FileDelete(errFile)
    code := RunWait(A_ComSpec ' /c ""' A_AhkPath '" /ErrorStdOut=UTF-8 /Validate "' A_ScriptFullPath '" 2> "' errFile '""', , "Hide")
    err := FileExist(errFile) ? Trim(FileRead(errFile, "UTF-8"), "`r`n ") : ""
    try FileDelete(errFile)
    return code = 0 ? "" : (err != "" ? err : "exit code " code)
}
; What the script was loaded from - unless the file was written after this process started: then
; it may have changed between loading and here, and the first look checks it (a save made right
; after a reload is never lost).
_uiHotkeysLast := _UiHotkeysWrittenSinceStart() ? "" : _UiHotkeysContent()
SetTimer(_UiHotkeysWatch, 1000)

_UiHotkeysWrittenSinceStart() {
    info := Buffer(36, 0)  ; WIN32_FILE_ATTRIBUTE_DATA: ftLastWriteTime at offset 20
    if !DllCall("GetFileAttributesExW", "Str", A_ScriptDir "\lib\app-hotkeys.ahk", "Int", 0, "Ptr", info)
        return false
    times := Buffer(32, 0)  ; creation, exit, kernel, user FILETIMEs
    if !DllCall("GetProcessTimes", "Ptr", DllCall("GetCurrentProcess", "Ptr"), "Ptr", times, "Ptr", times.Ptr + 8, "Ptr", times.Ptr + 16, "Ptr", times.Ptr + 24)
        return false
    return NumGet(info, 20, "Int64") > NumGet(times, 0, "Int64")
}

; The Settings window this used to open is gone (the browser is picked at install, the theme
; follows Windows). Kept because app-hotkeys.ahk files from before still bind ^!+, to it, and a
; call to a missing function would stop the whole script from loading: it opens the Hotkeys
; page's settings instead.
ShowSettingsGui() {
    Run("http://localhost:9876/hotkeys-ui#settings")
}
