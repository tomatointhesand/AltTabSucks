; tab-focus-logic.ahk - the pure pieces of the tab focus hotkeys (FocusTab in lib/chromium.ahk,
; FocusTabFirefox in lib/firefox.ahk). Tested by tests/ahk/test-tab-focus.ahk.
;
; Which tabs a URL pattern matches is the server's call (Server/TabMatch.ps1: the pattern anywhere
; in the tab's full address, past http(s)://).

; A GET /findtab line, "windowId|tabId|title" (the title last: it may hold a "|"; an older server
; sends none). key identifies the tab, for merging several patterns' matches.
_ParseFindTabLine(line) {
    parts := StrSplit(line, "|", , 3)
    return { windowId: Integer(parts[1]), tabId: Integer(parts[2]), title: parts.Length >= 3 ? parts[3] : "",
             key: parts[1] "|" parts[2] }
}

; Is a browser window titled winTitle showing the tab titled tabTitle? Browsers title the window
; after its active tab ("Inbox - Profile 1 - Microsoft Edge", "Inbox and 3 more pages - ...",
; "Inbox — Mozilla Firefox"). With no tab title to go by, any browser window will do.
_WindowShowsTab(winTitle, tabTitle) => tabTitle = "" || SubStr(winTitle, 1, StrLen(tabTitle)) == tabTitle
