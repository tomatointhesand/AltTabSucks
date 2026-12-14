; chromium.ahk - Chromium multi-profile window cycling and tab focusing via AltTabSucks
; Reads CHROMIUM_EXE and CHROMIUM_USERDATA from lib/config.ahk (gitignored).

global _chromiumCache := Map()
global _focusTabLast := Map()
global _focusTabOpenedAt := Map()
global _cycleProfileOpenedAt := Map()
global _chromiumProfileDirCache := Map()
global _chromiumExe := ""
global _origFgLockTimeout := 0
global _serverToken := ""

; Returns array of active-tab titles for the given profile (via AltTabSucks server)
GetProfileWindowTitles(profileName) {
    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.Open("GET", "http://localhost:9876/activetitles?profile=" . profileName, false)
        http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
        http.Send()
        result := Trim(StrReplace(http.ResponseText, "`r", ""))
        if result = ""
            return []
        return StrSplit(result, "`n")
    } catch as e {
        ShowTextGui("Error getting profile tabs", e.Message, 600, 10)
        return []
    }
}

; Reads the info_cache section of the configured browser's Local State JSON, or "" on failure
ReadChromiumInfoCache() {
    path := CHROMIUM_USERDATA . "\Local State"
    try
        content := FileRead(path, "UTF-8")
    catch
        return ""
    cacheStart := InStr(content, '"info_cache"')
    return cacheStart ? SubStr(content, cacheStart) : ""
}

; Cache is fully populated at startup by _InitChromiumState - this is now just a lookup
GetChromiumProfileDir(displayName) {
    return _chromiumProfileDirCache.Has(displayName) ? _chromiumProfileDirCache[displayName] : ""
}

; Returns a formatted string of all profile directory -> display name mappings
GetChromiumProfileDirMap() {
    if _chromiumProfileDirCache.Count = 0
        return "(no profiles cached - Local State could not be read at startup)"
    result := ""
    for name, dir in _chromiumProfileDirCache
        result .= dir . " -> " . name . "`n"
    return result
}

; Returns an array of {name, exe, data} for every supported Chromium-based browser
; found on disk. Scans all known install paths — does not rely on registry defaults.
_DetectInstalledBrowsers() {
    localAppData := EnvGet("LOCALAPPDATA")
    pf := A_ProgramFiles
    pf86 := EnvGet("ProgramFiles(x86)")
    appData := EnvGet("APPDATA")

    ffIni := appData . "\Mozilla\Firefox\profiles.ini"
    candidates := [
        ; Brave — system-level and user-level installs
        { name: "Brave", exe: pf . "\BraveSoftware\Brave-Browser\Application\brave.exe",
            data: localAppData . "\BraveSoftware\Brave-Browser\User Data", profileIni: "", type: "chromium" }, { name: "Brave",
                exe: localAppData . "\BraveSoftware\Brave-Browser\Application\brave.exe",
                data: localAppData . "\BraveSoftware\Brave-Browser\User Data", profileIni: "", type: "chromium" },
            ; Chrome — system-level (x64, x86) and user-level installs
            { name: "Chrome", exe: pf . "\Google\Chrome\Application\chrome.exe",
                data: localAppData . "\Google\Chrome\User Data", profileIni: "", type: "chromium" }, { name: "Chrome",
                    exe: pf86 . "\Google\Chrome\Application\chrome.exe",
                    data: localAppData . "\Google\Chrome\User Data", profileIni: "", type: "chromium" }, { name: "Chrome",
                        exe: localAppData . "\Google\Chrome\Application\chrome.exe",
                        data: localAppData . "\Google\Chrome\User Data", profileIni: "", type: "chromium" },
                    ; Edge — system-level (x64, x86) and user-level installs
                    { name: "Edge", exe: pf . "\Microsoft\Edge\Application\msedge.exe",
                        data: localAppData . "\Microsoft\Edge\User Data", profileIni: "", type: "chromium" }, { name: "Edge",
                            exe: pf86 . "\Microsoft\Edge\Application\msedge.exe",
                            data: localAppData . "\Microsoft\Edge\User Data", profileIni: "", type: "chromium" }, { name: "Edge",
                                exe: localAppData . "\Microsoft\Edge\Application\msedge.exe",
                                data: localAppData . "\Microsoft\Edge\User Data", profileIni: "", type: "chromium" },
                            ; Vivaldi — user-level install (Vivaldi always installs per-user by default)
                            { name: "Vivaldi", exe: localAppData . "\Vivaldi\Application\vivaldi.exe",
                                data: localAppData . "\Vivaldi\User Data", profileIni: "", type: "chromium" },
                            ; Opera — user-level install
                            { name: "Opera", exe: localAppData . "\Programs\Opera\opera.exe",
                                data: appData . "\Opera Software\Opera Stable", profileIni: "", type: "chromium" },
                            ; Opera GX — user-level install
                            { name: "Opera GX", exe: localAppData . "\Programs\Opera GX\opera.exe",
                                data: appData . "\Opera Software\Opera GX Stable", profileIni: "", type: "chromium" },
    ]

    ; Firefox writes its install dir to the registry — more reliable than hardcoded paths.
    ; Check HKCU first (user-level install), then HKLM (system-level), then WOW6432Node.
    for regKey in ["HKCU\SOFTWARE\Mozilla\Mozilla Firefox", "HKLM\SOFTWARE\Mozilla\Mozilla Firefox",
        "HKLM\SOFTWARE\WOW6432Node\Mozilla\Mozilla Firefox"] {
        try {
            version := RegRead(regKey, "CurrentVersion")
            installDir := RegRead(regKey . "\" . version . "\Main", "Install Directory")
            ffExe := installDir . "\firefox.exe"
            if FileExist(ffExe) {
                candidates.Push({ name: "Firefox", exe: ffExe, data: "", profileIni: ffIni, type: "firefox" })
                break
            }
        }
    }
    ; Fallback: check common user-level Firefox install path if registry lookup found nothing
    ffUserExe := localAppData . "\Mozilla Firefox\firefox.exe"
    if FileExist(ffUserExe)
        candidates.Push({ name: "Firefox", exe: ffUserExe, data: "", profileIni: ffIni, type: "firefox" })

    result := []
    seen := Map()
    for c in candidates {
        key := StrLower(c.exe)
        if FileExist(c.exe) && !seen.Has(key) {
            seen[key] := true
            result.Push({ name: c.name, exe: c.exe, data: c.data, profileIni: c.profileIni, type: c.type })
        }
    }
    return result
}

; Called at startup when CHROMIUM_EXE is unset. Scans installed browsers, presents a
; blocking choice dialog, and writes the selection to lib/config.ahk.
; If dismissed without a choice, config.ahk is not written and the prompt reappears next launch.
_PromptBrowserChoice() {
    global CHROMIUM_EXE, CHROMIUM_USERDATA, FIREFOX_EXE, FIREFOX_PROFILE_INI
    if (CHROMIUM_EXE != "" && FileExist(CHROMIUM_EXE)) || (FIREFOX_EXE != "" && FileExist(FIREFOX_EXE))
        return

    installed := _DetectInstalledBrowsers()
    if installed.Length = 0 {
        ShowTextGui("No supported browser found",
            "AltTabSucks works with Brave, Chrome, Edge, Vivaldi, Opera, and Firefox.`n`n"
            . "Install a supported browser, then restart AltTabSucks.",
            600, 10)
        return
    }

    choices := []
    for b in installed
        choices.Push({ label: b.name, detail: b.exe })

    idx := ShowChoiceDialog(
        "Choose target browser",
        "Select the browser AltTabSucks will control with hotkeys.",
        choices)

    if idx = 0
        return

    b := installed[idx]
    configPath := A_ScriptDir . "\lib\config.ahk"
    if b.type = "firefox" {
        FIREFOX_EXE := b.exe
        FIREFOX_PROFILE_INI := b.profileIni
        content := "; config.ahk — written by AltTabSucks on first run. Edit if needed.`n"
            . "; This file is gitignored.`n`n"
            . 'global CHROMIUM_EXE        := ""' . "`n"
            . 'global CHROMIUM_USERDATA   := ""' . "`n"
            . 'global FIREFOX_EXE         := "' . b.exe . '"' . "`n"
            . 'global FIREFOX_PROFILE_INI := "' . b.profileIni . '"' . "`n"
    } else {
        CHROMIUM_EXE := b.exe
        CHROMIUM_USERDATA := b.data
        content := "; config.ahk — written by AltTabSucks on first run. Edit if needed.`n"
            . "; This file is gitignored.`n`n"
            . 'global CHROMIUM_EXE        := "' . b.exe . '"' . "`n"
            . 'global CHROMIUM_USERDATA   := "' . b.data . '"' . "`n"
            . 'global FIREFOX_EXE         := ""' . "`n"
            . 'global FIREFOX_PROFILE_INI := ""' . "`n"
    }
    try {
        if FileExist(configPath)
            FileDelete(configPath)
        FileAppend(content, configPath, "UTF-8")
    }

    ; Only offer to change the default browser when it isn't already this one (or can't be read).
    if StrLower(_DefaultBrowserExe()) != StrLower(b.exe)
        && MsgBox("Open Windows Default Apps to set " . b.name . " as your default browser?",
            "Set default browser?", "YesNo Icon?") = "Yes"
        Run("ms-settings:defaultapps")
}

; Exe path of the app Windows opens https links with, or "" if it can't be read. Windows 11 keeps
; the choice in UserChoiceLatest\ProgId (newer builds) and UserChoice; the ProgId's open command
; names the exe.
_DefaultBrowserExe() {
    key := "HKCU\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\"
    for choiceKey in ["UserChoiceLatest\ProgId", "UserChoice"] {
        try {
            cmd := RegRead("HKCR\" . RegRead(key . choiceKey, "ProgId") . "\shell\open\command")
            if RegExMatch(cmd, '^\s*(?:"([^"]+)"|(\S+))', &m)
                return m[1] != "" ? m[1] : m[2]
        }
    }
    return ""
}

; Pushes the profile display-name list to the server so the extension Options page can
; populate a dropdown without the user having to type. Called with a short delay at startup
; to give the server time to finish initialising.
_PostProfilesToServer() {
    global _chromiumProfileDirCache, _serverToken
    if _chromiumProfileDirCache.Count = 0
        return
    parts := ""
    for displayName in _chromiumProfileDirCache {
        escaped := StrReplace(StrReplace(displayName, "\", "\\"), '"', '\"')
        parts .= (parts ? "," : "") . '"' . escaped . '"'
    }
    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.Open("POST", "http://localhost:9876/profiles", false)
        http.SetRequestHeader("Content-Type", "application/json")
        http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
        http.Send("[" . parts . "]")
    }
    ; Silently ignore — server may not be running yet
}

; One-time startup: derive exe filename from CHROMIUM_EXE and pre-populate profile dir cache
; from the browser's Local State. CHROMIUM_EXE and CHROMIUM_USERDATA are set in config.ahk.
; Restores the foreground-lock timeout saved at startup. Called by OnExit so other
; apps are not left with an unrestricted ability to steal focus after AHK closes.
_RestoreFgLockTimeout(ExitReason, ExitCode) {
    global _origFgLockTimeout
    DllCall("SystemParametersInfo", "UInt", 0x2001, "UInt", 0, "Ptr", _origFgLockTimeout, "UInt", 0)
    return 0  ; 0 = allow exit to proceed
}

_InitChromiumState() {
    global _chromiumExe, _chromiumProfileDirCache, _origFgLockTimeout, _serverToken
    _PromptBrowserChoice()

    ; Disable foreground-lock timeout so WinActivate/SwitchToThisWindow can always steal
    ; focus. Default is 200 000 ms which blocks focus-steal for the entire lock period.
    ; Save the original value first so _RestoreFgLockTimeout can put it back on exit.
    DllCall("SystemParametersInfo", "UInt", 0x2000, "UInt", 0, "UIntP", &_origFgLockTimeout, "UInt", 0)
    DllCall("SystemParametersInfo", "UInt", 0x2001, "UInt", 0, "Ptr", 0, "UInt", 0)
    OnExit(_RestoreFgLockTimeout)

    tokenPath := A_ScriptDir . "\Server\token.txt"
    if FileExist(tokenPath)
        _serverToken := Trim(FileRead(tokenPath, "UTF-8"))

    SplitPath(CHROMIUM_EXE, &exeName)
    _chromiumExe := exeName

    content := ReadChromiumInfoCache()
    if content != "" {
        pos := 1
        while RegExMatch(content, '"(Default|Profile \d+)":\s*\{', &dm, pos) {
            dirName := dm[1]
            chunkStart := dm.Pos + dm.Len
            chunk := SubStr(content, chunkStart, 3000)
            if RegExMatch(chunk, '"name"\s*:\s*"([^"]+)"', &nm) {
                ; Validate: backward search from this name position must land on the same dir key.
                nameAbsPos := chunkStart + nm.Pos - 1
                before := SubStr(content, 1, nameAbsPos)
                if RegExMatch(before, '[\s\S]*"(Default|Profile \d+)":\s*\{', &dm2) && dm2[1] = dirName
                    _chromiumProfileDirCache[nm[1]] := dirName
            }
            pos := dm.Pos + 1
        }
    }
    ; Fallback: scan user data dir for profile subdirectories when info_cache parsing yields
    ; nothing (e.g. Opera has no info_cache, or uses non-standard directory names).
    if _chromiumProfileDirCache.Count = 0 && CHROMIUM_USERDATA != "" {
        loop files, CHROMIUM_USERDATA "\*", "D" {
            if RegExMatch(A_LoopFileName, "^(Default|Profile \d+)$")
                _chromiumProfileDirCache[A_LoopFileName] := A_LoopFileName
        }
        if _chromiumProfileDirCache.Count = 0 && DirExist(CHROMIUM_USERDATA "\Default")
            _chromiumProfileDirCache["Default"] := "Default"
    }
    ; Push profile list to the server with a short delay so the server has time to start.
    SetTimer(_PostProfilesToServer, -2000)
}
_InitChromiumState()

; profileName ALL_PROFILES cycles every open browser window regardless of profile; when none are
; open it launches launchProfileName instead (a specific profile). Same sentinel as
; shared/hotkeys-ui.html, Server/AppHotkeys.ps1 and the Linux port's main.js.
global ALL_PROFILES := "__all__"

CycleChromiumProfile(profileName, launchProfileName := "") {
    if profileName = ALL_PROFILES {
        winFilter := CHROMIUM_EXE = "" ? "ahk_class MozillaWindowClass ahk_exe firefox.exe"
                                       : "ahk_class Chrome_WidgetWin_1 ahk_exe " . _chromiumExe
        windows := _VisibleBrowserWindows(winFilter)
        if windows.Length
            _ActivateNextWindow(windows, "All profiles")
        else if launchProfileName != ""
            CycleChromiumProfile(launchProfileName)  ; nothing open: launch it like a single-profile cycle
        return
    }
    if CHROMIUM_EXE = "" {
        CycleFirefoxProfile(profileName)
        return
    }
    profileTitles := GetProfileWindowTitles(profileName)

    ; Build a cache key from the current titles
    titlesKey := ""
    for title in profileTitles
        titlesKey .= title . "`n"

    ; Use cached HWND list if titles unchanged and all windows still exist
    matchingWindows := []
    if _chromiumCache.Has(profileName) {
        c := _chromiumCache[profileName]
        if c.titlesKey = titlesKey {
            allExist := true
            for hwnd in c.hwnds
                if !WinExist("ahk_id " hwnd) {
                    allExist := false
                    break
                }
            if allExist
                matchingWindows := c.hwnds
        }
    }

    ; Cache miss - enumerate and sort Chromium windows by HWND for stable ordering
    winFilter := "ahk_class Chrome_WidgetWin_1 ahk_exe " . _chromiumExe
    if matchingWindows.Length = 0 && profileTitles.Length > 0 {
        for hwnd in WinGetList(winFilter) {
            winTitle := WinGetTitle("ahk_id " hwnd)
            if winTitle = ""
                continue
            for tabTitle in profileTitles {
                if (tabTitle != "" && InStr(winTitle, tabTitle)) {
                    matchingWindows.Push(hwnd)
                    break
                }
            }
        }
        hwndStr := ""
        for hwnd in matchingWindows
            hwndStr .= hwnd "`n"
        hwndStr := Sort(hwndStr, "N")
        matchingWindows := []
        loop parse, hwndStr, "`n" {
            if A_LoopField != ""
                matchingWindows.Push(Integer(A_LoopField))
        }
        _chromiumCache[profileName] := { titlesKey: titlesKey, hwnds: matchingWindows }
    }

    if matchingWindows.Length = 0 && !_ServerHasAnyTabData() {
        ; Server has no data at all (just restarted / extension hasn't posted yet) —
        ; fall back to all visible Chromium windows rather than launching a new instance.
        ; If the server has data for other profiles but not this one, the profile is
        ; genuinely not open and we should launch it instead.
        matchingWindows := _VisibleBrowserWindows(winFilter)
    }

    if matchingWindows.Length = 0 {
        if _cycleProfileOpenedAt.Has(profileName) && (A_TickCount - _cycleProfileOpenedAt[profileName]) < 3000
            return
        profileDir := GetChromiumProfileDir(profileName)
        if CHROMIUM_EXE = "" || profileDir = "" {
            ShowTextGui("Profile not found", "Could not resolve a Chromium profile directory for '" . profileName .
                "'.", 600, 5)
            return
        }
        ; Clear stale server data so _WaitAndCycleProfile only activates freshly-posted windows
        try {
            httpDel := ComObject("WinHttp.WinHttpRequest.5.1")
            httpDel.Open("DELETE", "http://localhost:9876/tabs?profile=" . profileName, false)
            httpDel.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
            httpDel.Send()
        }
        Run('"' . CHROMIUM_EXE . '" --profile-directory="' . profileDir . '"' . (CHROMIUM_EXTRA_FLAGS != "" ? " " .
            CHROMIUM_EXTRA_FLAGS : ""))
        _cycleProfileOpenedAt[profileName] := A_TickCount
        _deadline := A_TickCount + 8000
        SetTimer(() => _WaitAndCycleProfile(profileName, _deadline), -1000)
        return
    }

    _ActivateNextWindow(matchingWindows, profileName)
}

; Visible, unowned, titled top-level windows matching winFilter, sorted by HWND so the cycling
; order stays stable while activating them reshuffles the z-order. Shared with firefox.ahk.
_VisibleBrowserWindows(winFilter) {
    hwndStr := ""
    for hwnd in WinGetList(winFilter) {
        try {
            if !(WinGetStyle("ahk_id " hwnd) & 0x10000000)  ; WS_VISIBLE
                continue
            if DllCall("GetWindow", "Ptr", hwnd, "UInt", 4, "Ptr")  ; GW_OWNER
                continue
            if WinGetTitle("ahk_id " hwnd) = ""
                continue
        } catch {
            continue  ; window closed mid-enumeration
        }
        hwndStr .= hwnd "`n"
    }
    windows := []
    loop parse, Sort(hwndStr, "N"), "`n"
        if A_LoopField != ""
            windows.Push(Integer(A_LoopField))
    return windows
}

; Activates the window after the active one in `windows` (wrapping; the first if none is active)
; and shows a toast labelled `label`. Shared with firefox.ahk.
_ActivateNextWindow(windows, label) {
    activeHwnd := WinExist("A")
    currentIdx := 0
    for i, hwnd in windows {
        if hwnd = activeHwnd {
            currentIdx := i
            break
        }
    }
    targetHwnd := windows[Mod(currentIdx, windows.Length) + 1]
    bgColor := SampleTitlebarColor(targetHwnd)
    WinActivate("ahk_id " targetHwnd)
    ShowProfileToast(targetHwnd, label, bgColor)
}

; Called after launching a Chromium profile (CycleChromiumProfile path).
; Polls until the extension posts session-restored tab titles for the profile, then
; activates the first matching window. This avoids the user needing to press the hotkey
; twice and ensures the blank startup window is superseded by the real session window.
_WaitAndCycleProfile(profileName, deadline) {
    profileTitles := GetProfileWindowTitles(profileName)
    if profileTitles.Length > 0 {
        winFilter := "ahk_class Chrome_WidgetWin_1 ahk_exe " . _chromiumExe
        for hwnd in WinGetList(winFilter) {
            if !(WinGetStyle("ahk_id " hwnd) & 0x10000000)
                continue
            if DllCall("GetWindow", "Ptr", hwnd, "UInt", 4, "Ptr")
                continue
            winTitle := WinGetTitle("ahk_id " hwnd)
            for title in profileTitles {
                if title != "" && InStr(winTitle, title) {
                    bgColor := SampleTitlebarColor(hwnd)
                    WinActivate("ahk_id " hwnd)
                    ShowProfileToast(hwnd, profileName, bgColor)
                    return
                }
            }
        }
    }
    if A_TickCount < deadline
        SetTimer(() => _WaitAndCycleProfile(profileName, deadline), -500)
}

; Called after launching a new Chromium profile window (no URL on the command line).
; Polls /findtab every 500ms until a session-restored tab matches one of the URL patterns,
; then focuses it via /switchtab — no duplicate tab. Falls back to openUrl on timeout
; (tab genuinely not in the restored session). Server data is cleared before launch so
; stale window/tab IDs from the previous session are never matched.
_WaitForTabOrOpen(profileName, cleanPatterns, openUrl, deadline) {
    for pattern in cleanPatterns {
        try {
            http := ComObject("WinHttp.WinHttpRequest.5.1")
            http.Open("GET", "http://localhost:9876/findtab?profile=" . _UriEncode(profileName) . "&url=" . _UriEncode(pattern), false)
            http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
            http.Send()
            body := Trim(StrReplace(http.ResponseText, "`r", ""))
            if body != "" {
                tab := _ParseFindTabLine(StrSplit(body, "`n")[1])
                postBody := '{"profile":"' . JsonEscape(profileName) . '","windowId":' . tab.windowId . ',"tabId":' . tab.tabId .
                '}'
                http2 := ComObject("WinHttp.WinHttpRequest.5.1")
                http2.Open("POST", "http://localhost:9876/switchtab", false)
                http2.SetRequestHeader("Content-Type", "application/json")
                http2.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
                http2.Send(postBody)
                _ToastWhenTabShown(CHROMIUM_EXE = "" ? "ahk_class MozillaWindowClass ahk_exe firefox.exe"
                    : "ahk_class Chrome_WidgetWin_1 ahk_exe " . _chromiumExe, profileName, tab.title)
                return
            }
        } catch {
        }
    }
    if A_TickCount < deadline {
        SetTimer(() => _WaitForTabOrOpen(profileName, cleanPatterns, openUrl, deadline), -500)
        return
    }
    ; Timeout — tab not in restored session; open it as a new tab
    postBody := '{"profile":"' . JsonEscape(profileName) . '","openUrl":"' . JsonEscape(openUrl) . '"}'
    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.Open("POST", "http://localhost:9876/switchtab", false)
        http.SetRequestHeader("Content-Type", "application/json")
        http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
        http.Send(postBody)
    }
}

; Tray menu "Connect browser extension": opens pairing on the server, so for the next few minutes
; an extension without the token (newly loaded, or another browser) fetches it by itself.
ConnectBrowserExtension() {
    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.Open("POST", "http://localhost:9876/extension-pairing", false)
        http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
        http.Send()
        if (http.Status != 200)
            throw Error("HTTP " http.Status)
        minutes := Json_Parse(http.ResponseText).Get("minutes", 10)
        TrayTip("Load or reload the AltTabSucks extension in your browser within " minutes " minutes: it connects by itself.", "Connect browser extension")
    } catch as e {
        TrayTip("Couldn't reach the AltTabSucks server (" e.Message ").", "Connect browser extension")
    }
}

; Returns true if the server has tab data for any profile.
; Used to distinguish "server just restarted / extension hasn't posted yet" (no data at all)
; from "this profile is not open" (data exists for other profiles but not this one).
_ServerHasAnyTabData() {
    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.Open("GET", "http://localhost:9876/tabs", false)
        http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
        http.Send()
        body := Trim(StrReplace(http.ResponseText, "`r", ""))
        return body != "" && body != "{}" && body != "null"
    } catch {
        return false
    }
}

; Returns the first Chromium HWND whose title matches any of the given tab titles
FindHwndByAnyTitle(titles, excludeHwnds := []) {
    winFilter := "ahk_class Chrome_WidgetWin_1 ahk_exe " . _chromiumExe
    for hwnd in WinGetList(winFilter) {
        for ex in excludeHwnds
            if ex = hwnd
                continue 2
        winTitle := WinGetTitle("ahk_id " hwnd)
        for title in titles
            if (title != "" && InStr(winTitle, title))
                return hwnd
    }
    return 0
}

; Focus a specific tab by URL pattern within a profile, cycling if multiple matches exist.
; If no matching tabs exist, opens openUrl in a new tab in an existing profile window.
; urlPatterns may be a single string or an Array of strings — all matching tabs across all
; patterns are unioned and cycled through together (each pattern's server sort order preserved).
FocusTab(profileName, urlPatterns, openUrl) {
    if CHROMIUM_EXE = "" {
        FocusTabFirefox(profileName, urlPatterns, openUrl)
        return
    }
    ; Normalise to Array and strip schemes
    if !(urlPatterns is Array)
        urlPatterns := [urlPatterns]
    cleanPatterns := []
    for p in urlPatterns
        cleanPatterns.Push(RegExReplace(p, "^https?://"))

    ; Stable key for cycle-index and cooldown tracking
    patternKey := ""
    for p in cleanPatterns
        patternKey .= (patternKey ? "|" : "") . p

    ; Steal focus BEFORE any HTTP requests, while AHK still has input eligibility
    ; from the hotkey that just fired. Modifier-key repeats during an HTTP round-trip
    ; can transfer eligibility back to the foreground app before WinActivate runs.
    ; Any visible top-level Chromium window is good enough — the extension handles the
    ; specific tab/window switch below.
    ; Also track whether we arrived from outside the browser so we can reset the cycle index.
    winFilter := "ahk_class Chrome_WidgetWin_1 ahk_exe " . _chromiumExe
    arrivedFromOutside := !WinActive(winFilter)
    if arrivedFromOutside {
        for _hwnd in WinGetList(winFilter) {
            if !(WinGetStyle("ahk_id " _hwnd) & 0x10000000)  ; WS_VISIBLE
                continue
            if DllCall("GetWindow", "Ptr", _hwnd, "UInt", 4, "Ptr")  ; GW_OWNER
                continue
            if WinGetTitle("ahk_id " _hwnd) = ""
                continue
            WinActivate("ahk_id " _hwnd)
            break
        }
    }

    ; The server keeps a browser's last tab list after it closes (the extension can't report its
    ; own exit), so with no browser window open any match would be a dead tab: skip the lookup
    ; and fall through to launching the browser below.
    browserOpen := _VisibleBrowserWindows(winFilter).Length > 0

    ; Query /findtab once per pattern; union results preserving each pattern's sort order.
    matchLines := []
    seen := Map()
    for pattern in (browserOpen ? cleanPatterns : []) {
        try {
            http := ComObject("WinHttp.WinHttpRequest.5.1")
            http.Open("GET", "http://localhost:9876/findtab?profile=" . _UriEncode(profileName) . "&url=" . _UriEncode(pattern), false)
            http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
            http.Send()
            body := Trim(StrReplace(http.ResponseText, "`r", ""))
            if body != "" {
                for line in StrSplit(body, "`n") {
                    tab := _ParseFindTabLine(line)
                    if !seen.Has(tab.key) {
                        seen[tab.key] := true
                        matchLines.Push(tab)
                    }
                }
            }
        } catch {
            return
        }
    }

    ; No matching tabs - open a new tab in any existing profile window.
    ; Guard against rapid repeated keypresses opening duplicates while the first
    ; tab is still loading and hasn't been posted back to the server yet.
    if matchLines.Length = 0 {
        cooldownKey := profileName . ":" . patternKey
        if _focusTabOpenedAt.Has(cooldownKey) && (A_TickCount - _focusTabOpenedAt[cooldownKey]) < 2000
            return
        profileTitles := GetProfileWindowTitles(profileName)
        _focusTabOpenedAt[cooldownKey] := A_TickCount
        ; Find any visible Chromium window for this profile, or any window if the server
        ; has no data at all (just restarted / idle). If the server has data for other
        ; profiles but not this one, the profile is not open — fall through to launch it.
        hwnd := profileTitles.Length > 0 ? FindHwndByAnyTitle(profileTitles) : 0
        if hwnd = 0 && !_ServerHasAnyTabData() {
            for _hwnd in WinGetList(winFilter) {
                if !(WinGetStyle("ahk_id " _hwnd) & 0x10000000)
                    continue
                if DllCall("GetWindow", "Ptr", _hwnd, "UInt", 4, "Ptr")
                    continue
                if WinGetTitle("ahk_id " _hwnd) = ""
                    continue
                hwnd := _hwnd
                break
            }
        }
        if hwnd = 0 {
            ; No Chromium windows at all — clear stale server data, launch without the URL
            ; so session restore runs cleanly, then poll /findtab until a restored tab matches.
            profileDir := GetChromiumProfileDir(profileName)
            if CHROMIUM_EXE = "" || profileDir = ""
                return
            try {
                httpDel := ComObject("WinHttp.WinHttpRequest.5.1")
                httpDel.Open("DELETE", "http://localhost:9876/tabs?profile=" . profileName, false)
                httpDel.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
                httpDel.Send()
            }
            Run('"' . CHROMIUM_EXE . '" --profile-directory="' . profileDir . '"' . (CHROMIUM_EXTRA_FLAGS != "" ? " " .
                CHROMIUM_EXTRA_FLAGS : ""))
            _deadline := A_TickCount + 8000
            _pats := cleanPatterns
            SetTimer(() => _WaitForTabOrOpen(profileName, _pats, openUrl, _deadline), -1000)
            return
        }
        WinActivate("ahk_id " hwnd)
        postBody := '{"profile":"' . JsonEscape(profileName) . '","openUrl":"' . JsonEscape(openUrl) . '"}'
        try {
            http3 := ComObject("WinHttp.WinHttpRequest.5.1")
            http3.Open("POST", "http://localhost:9876/switchtab", false)
            http3.SetRequestHeader("Content-Type", "application/json")
            http3.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
            http3.Send(postBody)
        }
        _ToastWhenTabShown(winFilter, profileName, "")
        return
    }

    ; Cycle through matches (each a /findtab line, parsed).
    ; Results are pre-sorted by the server per pattern: audible first, then leftmost tab.
    ; Reset to index 0 whenever arriving from outside the browser so the best tab is always
    ; the first destination; continue cycling when already inside the browser.
    matchCount := matchLines.Length
    cacheKey := profileName . ":" . patternKey
    if arrivedFromOutside
        _focusTabLast[cacheKey] := 0
    currentIdx := _focusTabLast.Has(cacheKey) ? _focusTabLast[cacheKey] : 0
    nextIdx := Mod(currentIdx, matchCount)
    _focusTabLast[cacheKey] := nextIdx + 1

    tab := matchLines[nextIdx + 1]

    ; POST switch command - extension picks it up on its next poll and handles focus natively
    postBody := '{"profile":"' . JsonEscape(profileName) . '","windowId":' . tab.windowId . ',"tabId":' . tab.tabId . '}'
    http2 := ComObject("WinHttp.WinHttpRequest.5.1")
    http2.Open("POST", "http://localhost:9876/switchtab", false)
    http2.SetRequestHeader("Content-Type", "application/json")
    http2.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
    http2.Send(postBody)

    _ToastWhenTabShown(winFilter, profileName, tab.title)
}

; The toast for a tab focus hotkey, on the browser window that ends up showing the tab: polled every
; 50 ms (chained one-shot timers, not blocking the thread) until the window in front is showing it
; (_WindowShowsTab: the extension has made the switch). The window in front before that may be
; another one (FocusTab brings any browser window forward first), and the toast would land there,
; on a window about to be covered. After 2 s it's shown on the browser window in front, or the top
; one, whatever their titles: the toast is always shown.
_ToastWhenTabShown(winFilter, label, tabTitle, deadline := 0) {
    if !deadline
        deadline := A_TickCount + 2000
    h := WinActive(winFilter)
    try shows := h && _WindowShowsTab(WinGetTitle("ahk_id " h), tabTitle)
    catch
        shows := false
    if !shows && A_TickCount < deadline {
        SetTimer(() => _ToastWhenTabShown(winFilter, label, tabTitle, deadline), -50)
        return
    }
    if !h {
        windows := _VisibleBrowserWindows(winFilter)
        if !windows.Length
            return
        h := windows[1]
    }
    try ShowProfileToast(h, label, SampleTitlebarColor(h))
}

; Launches the configured Chromium browser with the given profile display name.
; Returns true on success, false if the profile dir could not be resolved.
RunChromiumProfile(profileName) {
    profileDir := GetChromiumProfileDir(profileName)
    if CHROMIUM_EXE = "" || profileDir = ""
        return false
    Run('"' . CHROMIUM_EXE . '" --profile-directory="' . profileDir . '"' . (CHROMIUM_EXTRA_FLAGS != "" ? " " .
        CHROMIUM_EXTRA_FLAGS : ""))
    return true
}

ShowAltTabSucksDebug() {
    profileMap := GetChromiumProfileDirMap()
    tabDebug := ""
    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.Open("GET", "http://localhost:9876/debugtabs", false)
        http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
        http.Send()
        if http.Status = 200
            tabDebug := Trim(StrReplace(http.ResponseText, "`r", ""))
        else
            tabDebug := "(HTTP " . http.Status . " - endpoint missing? restart the PS server)"
        if tabDebug = ""
            tabDebug := "(store empty - switch any browser tab to trigger a re-post)"
    } catch {
        tabDebug := "(server not running)"
    }
    ShowTextGui("AltTabSucks Debug", "=== Profile Directories ===`n" . profileMap . "`n=== Tabs ===`n" . tabDebug, 900,
        30)
}

; Moves all tabs from the focused Chromium window into the other window for the same
; profile, then lets the browser close the now-empty source window automatically.
; Does nothing if the focused window is not a browser window, profile cannot be detected,
; or the extension finds fewer than two windows for this profile.
MergeFocusedWindow() {
    if CHROMIUM_EXE = "" {
        MergeFocusedWindowFirefox()
        return
    }
    winFilter := "ahk_class Chrome_WidgetWin_1 ahk_exe " . _chromiumExe
    activeHwnd := WinActive(winFilter)
    if !activeHwnd
        return
    profileName := _DetectProfileFromWindow(activeHwnd)
    if profileName = "" {
        ShowProfileToast(activeHwnd, "no profile", "CC0000")
        return
    }
    postBody := '{"profile":"' . JsonEscape(profileName) . '","mergeTabs":true}'
    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.Open("POST", "http://localhost:9876/switchtab", false)
        http.SetRequestHeader("Content-Type", "application/json")
        http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
        http.Send(postBody)
    } catch {
        return
    }
}

; Moves the active tab of the focused Chromium window into its own new window, then
; snaps the original window and new window side-by-side on the current monitor.
; Profile is auto-detected from the active window title via the server.
SplitFocusedTab() {
    if CHROMIUM_EXE = "" {
        SplitFocusedTabFirefox()
        return
    }

    winFilter := "ahk_class Chrome_WidgetWin_1 ahk_exe " . _chromiumExe
    activeHwnd := WinActive(winFilter)
    if !activeHwnd
        return

    ; Detect profile first — this makes HTTP calls and is the most likely failure point
    profileName := _DetectProfileFromWindow(activeHwnd)
    if profileName = "" {
        ShowProfileToast(activeHwnd, "no profile", "CC0000")
        return
    }

    ; Snapshot all existing browser HWNDs so we can identify the newly created window
    existingHwnds := Map()
    for hwnd in WinGetList(winFilter)
        existingHwnds[hwnd] := true

    ; Ask the extension to detach the active tab into its own window
    postBody := '{"profile":"' . JsonEscape(profileName) . '","splitTab":true}'
    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.Open("POST", "http://localhost:9876/switchtab", false)
        http.SetRequestHeader("Content-Type", "application/json")
        http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
        http.Send(postBody)
    } catch {
        return
    }

    _deadline := A_TickCount + 3000
    SetTimer(() => _WaitAndSnapSplit(activeHwnd, existingHwnds, winFilter, _deadline), -100)
}

; Infers which profile owns a browser window by matching its title against server-side
; active-tab titles. Pass isFirefox := true to use the Firefox profile cache.
;
; Detection strategy (in order):
;   1. Fast path: only one profile configured → return it immediately.
;   2. Title match: active tab title from server is a substring of the OS window title.
;   3. Fallback: if title matching fails but exactly one profile has any server data,
;      that profile must be the one running — handles stale titles after tab moves.
_DetectProfileFromWindow(hwnd, isFirefox := false) {
    profileCache := isFirefox ? _firefoxProfileDirCache : _chromiumProfileDirCache
    if profileCache.Count = 1 {
        for profileName in profileCache
            return profileName
    }

    ; Fetch server titles once per profile and reuse for both match and fallback
    allTitles := Map()
    for profileName in profileCache
        allTitles[profileName] := GetProfileWindowTitles(profileName)

    winTitle := WinGetTitle("ahk_id " hwnd)
    for profileName, titles in allTitles
        for title in titles
            if title != "" && InStr(winTitle, title)
                return profileName

    ; Fallback: title match failed (stale server data) — use the sole profile with data
    profilesWithData := []
    for profileName, titles in allTitles
        if titles.Length > 0
            profilesWithData.Push(profileName)
    if profilesWithData.Length = 1
        return profilesWithData[1]

    return ""
}

; Polls until a new browser window appears (not in existingHwnds), then snaps
; both windows via Win+Arrow so Windows registers them as a snap pair.
; winFilter must match the browser being used (Chromium or Firefox).
_WaitAndSnapSplit(origHwnd, existingHwnds, winFilter, deadline) {
    newHwnd := 0
    for hwnd in WinGetList(winFilter) {
        if existingHwnds.Has(hwnd)
            continue
        try {
            if !(WinGetStyle("ahk_id " hwnd) & 0x10000000)
                continue
            if DllCall("GetWindow", "Ptr", hwnd, "UInt", 4, "Ptr")
                continue
            if WinGetTitle("ahk_id " hwnd) = ""
                continue
        } catch {
            continue
        }
        newHwnd := hwnd
        break
    }
    if newHwnd = 0 {
        if A_TickCount < deadline
            SetTimer(() => _WaitAndSnapSplit(origHwnd, existingHwnds, winFilter, deadline), -100)
        return
    }

    ; Identify origHwnd's monitor before any snapping so we can guarantee
    ; Win+Left lands on the correct monitor regardless of its prior snap state.
    WinGetPos(&ox, &oy, &ow, &oh, "ahk_id " origHwnd)
    ocx := ox + ow // 2
    ocy := oy + oh // 2
    monLeft := 0, monTop := 0, monRight := A_ScreenWidth, monBottom := A_ScreenHeight
    loop MonitorGetCount() {
        MonitorGetWorkArea(A_Index, &ml, &mt, &mr, &mb)
        if ocx >= ml && ocx < mr && ocy >= mt && ocy < mb {
            monLeft := ml, monTop := mt, monRight := mr, monBottom := mb
            break
        }
    }

    WinActivate("ahk_id " newHwnd)
    Send("{LWin down}{Right}{LWin up}")
    Sleep(150)
    ; WinMove clears the window's snap state (programmatic moves via SetWindowPos do this),
    ; so Win+Left will snap to the left of this monitor rather than cycling to an adjacent one.
    halfW := (monRight - monLeft) // 2
    winH := monBottom - monTop
    WinMove(monLeft, monTop, halfW, winH, "ahk_id " origHwnd)
    Sleep(25)
    WinActivate("ahk_id " origHwnd)
    Send("{LWin down}{Left}{LWin up}")
    WinActivate("ahk_id " newHwnd)
}
