; tab-search.ahk - the tab search popup (tabSearch hotkeys, Alt+A in the starter set):
; open browser tabs (most recently used first), recently closed tabs and bookmarks, typeahead,
; across every browser profile. Windows side of the Linux popup in linux/toast/alttabsucks_toast.py.
;
; The server does the searching (Server/TabSearch.ps1, GET /tab-search, one request per keystroke)
; and the browser side of picking a result (POST /tab-search/action: switch, restore, open, close);
; this file shows the list and brings the right browser window forward, the same way FocusTab does.
;
; Keys: type to filter, Up/Down select (the top result after each keystroke; they wrap around at
; the ends), Enter or a single click goes there,
; Ctrl+W or an open tab's ✕ closes that tab, Esc (or clicking elsewhere) closes the popup.
; Dragging its edges resizes it; the size is kept in %LOCALAPPDATA%\AltTabSucks\tab-search-size.json.
; Chromium-based browsers only for now.

global _tsGui := 0, _tsLV := 0, _tsEdit := 0, _tsHint := 0, _tsEditBox := 0, _tsEditLine := 0, _tsHoverX := 0
global _tsShownSize := ""      ; "WxH" it opened at: a Size event that changes it is a user's drag
global _tsItems := []          ; one per ListView row, in row order
global _tsCaption := ""        ; title of the window in front when opened ("" if not a browser)
global _tsIcons := Map()       ; iconKey -> ImageList index (shared image list, kept across popups)
global _tsImageList := 0
global _tsDark := false        ; the popup's theme, for the rows it draws itself
global _tsUrlFont := 0         ; the smaller font of a row's address line
global _tsRowList := 0         ; a blank image list that only sets the rows' height

ShowTabSearch() {
    global _tsGui, _tsLV, _tsEdit, _tsCaption, _tsHint, _tsShownSize, _tsEditBox, _tsEditLine
    if CHROMIUM_EXE = "" {
        ShowTextGui("Tab search", "Tab search works with Chromium-based browsers (Brave, Chrome, Edge, Vivaldi, Opera) for now.", 600, 5)
        return
    }
    if _tsGui {
        WinActivate("ahk_id " _tsGui.Hwnd)
        return
    }
    ; The tab you're on is left out of the list: the server finds it by this window title.
    _tsCaption := WinActive("ahk_class Chrome_WidgetWin_1 ahk_exe " _chromiumExe) ? WinGetTitle("A") : ""

    isDark := _IsDarkTheme()
    global _tsDark := isDark
    ; +Resize with no caption: a frame to drag. The size it's left at is kept (_TabSearchSized).
    g := Gui("+AlwaysOnTop -Caption +ToolWindow +Resize +MinSize480x300", "AltTabSucks_TabSearch")
    ; The resize frame's top edge is drawn by Windows, light unless the window says it's dark.
    DllCall("dwmapi\DwmSetWindowAttribute", "Ptr", g.Hwnd, "UInt", 20, "Int*", isDark ? 1 : 0, "UInt", 4)  ; DWMWA_USE_IMMERSIVE_DARK_MODE
    DllCall("dwmapi\DwmSetWindowAttribute", "Ptr", g.Hwnd, "UInt", 33, "Int*", 2, "UInt", 4)  ; DWMWA_WINDOW_CORNER_PREFERENCE: round (Windows 11)
    g.SetFont("s12", "Segoe UI")
    g.MarginX := 10, g.MarginY := 10
    ; The search box looks like Explorer's: no border, a fill a shade off the window's, and an
    ; underline in the accent color (it always has the focus). The fill is a box behind a borderless
    ; edit (+0x4000000 WS_CLIPSIBLINGS: the box doesn't paint over it).
    _tsEditBox := g.AddText("xm ym w760 h32 +0x4000000 Background" (isDark ? "2D2D2D" : "FFFFFF"))
    edit := g.AddEdit("x20 y14 w740 h24 -E0x200")
    _tsEditLine := g.AddText("xm y40 w760 h2 Background" _AccentColor(isDark))
    ; +0x40 LVS_SHAREIMAGELISTS: the image lists outlive this popup. +0x8 LVS_SHOWSELALWAYS.
    ; Rows are drawn by _TabSearchDrawRow: favicon, title, and the address under it, like the Linux
    ; popup, and an open tab's ✕ at the right end. One column, as wide as the list: the dark theme
    ; draws a line at every column's edge. A row's text is "title<Tab>address" (the e2e driver
    ; reads it).
    g.SetFont("s11")
    lv := g.AddListView("xm y+6 w760 h480 -Hdr -Multi +0x8 +0x40 -E0x200", ["Title"])  ; -E0x200: no border
    g.SetFont("s9 c" (isDark ? "8A8A8A" : "707070"), "Segoe UI")
    hint := g.AddText("xm y+4 w760", "↑↓ select   Enter or click open   ✕ or Ctrl+W close tab   Esc cancel   drag an edge to resize")
    _ApplyListTheme(g, edit, lv, isDark)
    _TabSearchImageList()  ; favicons, drawn by _TabSearchDrawRow
    SendMessage(0x1003, 1, _TabSearchRowList(), lv)  ; LVM_SETIMAGELIST, LVSIL_SMALL: the rows' height
    LvEnableGroups(lv)  ; section headers

    _tsGui := g, _tsLV := lv, _tsEdit := edit, _tsHint := hint
    edit.OnEvent("Change", (*) => _TabSearchRefresh())
    lv.OnNotify(-2, _TabSearchClick)  ; NM_CLICK: a single click opens, on ✕ closes the tab
    lv.OnNotify(-12, _TabSearchDrawRow)  ; NM_CUSTOMDRAW
    g.OnEvent("Escape", (*) => _TabSearchClose())
    g.OnEvent("Size", _TabSearchSized)
    _TabSearchRefresh()

    ; Centered on the monitor the Hotkeys page's setting picks (_TabSearchMonitor), at the size
    ; it was left at (fitted to that monitor).
    MonitorGetWorkArea(_TabSearchMonitor(), &l, &t, &r, &b)
    text := ""
    try text := FileRead(_TabSearchSizeFile(), "UTF-8")
    s := _TabSearchPopupSize(text, (r - l) * 96 // A_ScreenDPI - 40, (b - t) * 96 // A_ScreenDPI - 40)
    _TabSearchLayout(s.w, s.h)
    _tsShownSize := s.w "x" s.h  ; before showing: opening isn't a drag (_TabSearchSized)
    g.Show("Hide w" s.w " h" s.h)
    g.GetPos(, , &w, &h)
    g.Show("x" (l + (r - l - w) // 2) " y" (t + (b - t - h) // 3))
    edit.Focus()
    ; Paint the rows again in a moment: the first paint comes while the popup's activation is being
    ; handled, when AutoHotkey doesn't start _TabSearchDrawRow (a new thread can't interrupt it in
    ; its first few ms), so the ListView drew them its own way.
    SetTimer(() => _tsLV && DllCall("InvalidateRect", "Ptr", _tsLV.Hwnd, "Ptr", 0, "Int", 1), -100)
}

_TabSearchSizeFile() => EnvGet("LOCALAPPDATA") "\AltTabSucks\tab-search-size.json"

; Lays the popup out for a client size (in the GUI's DPI-scaled units).
_TabSearchLayout(w, h) {
    if !_tsGui
        return
    inner := w - 20
    _tsEditBox.Move(10, 10, inner, 32)
    _tsEdit.Move(20, 14, inner - 20, 24)
    _tsEditLine.Move(10, 40, inner, 2)
    _tsLV.Move(10, 48, inner, h - 48 - 30)
    _tsHint.Move(10, h - 24, inner, 18)
    _TabSearchFitColumn()
}

; The window was resized (dragged by its frame, or opened): lay it out, and keep the size a
; moment after the dragging stops.
_TabSearchSized(g, minMax, *) {
    if !_tsGui || minMax = -1
        return
    g.GetClientPos(, , &w, &h)
    _TabSearchLayout(w, h)
    if w "x" h != _tsShownSize
        SetTimer(_TabSearchSaveSize, -400)
}

_TabSearchSaveSize() {
    if !_tsGui
        return
    _tsGui.GetClientPos(, , &w, &h)
    global _tsShownSize := w "x" h
    try {
        DirCreate(EnvGet("LOCALAPPDATA") "\AltTabSucks")
        f := FileOpen(_TabSearchSizeFile(), "w", "UTF-8-RAW")
        f.Write('{"width": ' w ', "height": ' h '}')
        f.Close()
    }
}

; NM_CLICK on the list: a single click opens that row; on an open tab's ✕ (the third column) it
; closes the tab. Deferred: the popup can't be destroyed inside its own list's notification.
_TabSearchClick(lv, lParam) {
    row := NumGet(lParam, A_PtrSize * 3, "Int") + 1          ; NMITEMACTIVATE.iItem
    x := NumGet(lParam, A_PtrSize * 3 + 20, "Int")            ; .ptAction.x
    if row < 1 || row > _tsItems.Length
        return
    if _tsItems[row].kind = "tab" && x >= _TabSearchCloseX(lv, row)
        SetTimer(() => (_TabSearchCloseTab(row), _tsEdit && _tsEdit.Focus()), -1)
    else
        SetTimer(() => _TabSearchChoose(row), -1)
}

; The monitor for the popup: the primary, the mouse pointer's, or the browser window's when one is
; in front (else the pointer's), by the Hotkeys page's setting (settings.json, read each time so a
; change applies at once; decided by _TabSearchMonitorFor in tab-search-logic.ahk).
_TabSearchMonitor() {
    text := ""
    try text := FileRead(EnvGet("LOCALAPPDATA") "\AltTabSucks\settings.json", "UTF-8")
    mode := _TabSearchMonitorSetting(text)
    monitors := []
    Loop MonitorGetCount() {
        MonitorGet(A_Index, &l, &t, &r, &b)
        monitors.Push({l: l, t: t, r: r, b: b})
    }
    browserRect := ""
    try {
        winFilter := (IsSet(CHROMIUM_EXE) && CHROMIUM_EXE = "") ? "ahk_class MozillaWindowClass ahk_exe firefox.exe"
            : "ahk_class Chrome_WidgetWin_1 ahk_exe " _chromiumExe
        if WinActive(winFilter) {
            WinGetPos(&x, &y, &w, &h, "A")
            browserRect := {x: x, y: y, w: w, h: h}
        }
    }
    CoordMode("Mouse", "Screen")
    MouseGetPos(&mx, &my)
    return _TabSearchMonitorFor(mode, browserRect, mx, my, monitors, MonitorGetPrimary())
}

_TabSearchClose() {
    global _tsGui, _tsLV, _tsEdit, _tsItems, _tsHint, _tsEditBox, _tsEditLine
    if !_tsGui
        return
    g := _tsGui
    _tsGui := 0, _tsLV := 0, _tsEdit := 0, _tsItems := [], _tsHint := 0, _tsEditBox := 0, _tsEditLine := 0
    g.Destroy()
}

; Keys while the popup is in front. Registered once; the predicate scopes them to the popup.
HotIf((*) => _tsGui && WinActive("ahk_id " _tsGui.Hwnd))
Hotkey("Up", (*) => _TabSearchMove(-1))
Hotkey("Down", (*) => _TabSearchMove(1))
Hotkey("PgUp", (*) => _TabSearchMove(-10))
Hotkey("PgDn", (*) => _TabSearchMove(10))
Hotkey("Enter", (*) => _TabSearchChoose())
Hotkey("NumpadEnter", (*) => _TabSearchChoose())
Hotkey("^w", (*) => _TabSearchCloseTab())
HotIf()

; Clicking anywhere else closes it, like Esc.
OnMessage(0x0006, _TabSearchWMActivate)  ; WM_ACTIVATE
_TabSearchWMActivate(wParam, lParam, msg, hwnd) {
    if _tsGui && hwnd = _tsGui.Hwnd && (wParam & 0xFFFF) = 0  ; WA_INACTIVE
        SetTimer(_TabSearchClose, -1)
}

; ---- results ---------------------------------------------------------------------------------

_TabSearchRefresh() {
    global _tsItems
    if !_tsGui
        return
    q := _tsEdit.Value
    url := "http://localhost:9876/tab-search?format=tsv&q=" _UriEncode(q) "&caption=" _UriEncode(_tsCaption)
    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.Open("GET", url, false)
        http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
        http.Send()
        text := http.Status = 200 ? http.ResponseText : ""
    } catch {
        text := ""
    }
    lv := _tsLV
    lv.Opt("-Redraw")
    lv.Delete()
    LvRemoveGroups(lv)
    global _tsHoverX := 0
    _tsItems := []
    showProfile := false, group := 0
    labels := Map("tabs", "Open tabs", "recent", "Recently closed", "bookmarks", "Bookmarks")
    for line in StrSplit(text, "`n", "`r") {
        if line = ""
            continue  ; StrSplit("") is empty: f[1] would throw
        f := StrSplit(line, "`t")
        if f[1] = "showProfile"
            showProfile := f.Length >= 2 && f[2] = "1"
        else if f[1] = "section" && f.Length >= 2
            LvAddGroup(lv, ++group, labels.Has(f[2]) ? labels[f[2]] : f[2])
        else if f[1] = "item" && f.Length >= 10 {
            item := { kind: f[2], profile: f[3], windowId: f[4], tabId: f[5], sessionId: f[6], iconKey: f[7],
                      live: f[8], title: f[9], url: f[10], group: group }
            item.display := (showProfile ? "[" item.profile "] " : "") (item.title != "" ? item.title : item.url)
            item.icon := _TabSearchIcon(item.iconKey)
            row := lv.Add("", item.display "`t" item.url)
            LvSetGroup(lv, row, group)
            _tsItems.Push(item)
        }
    }
    if _tsItems.Length
        lv.Modify(1, "Select Focus Vis")
    else
        LvAddGroup(lv, 1, text = "" ? "Server unavailable" : "No matches")
    lv.Opt("+Redraw")
    _TabSearchFitColumn()  ; a scroll bar may have come or gone
}

; The one column fills the list, less a scroll bar when there is one; checked again a moment later,
; once the list has decided about its scroll bar.
_TabSearchFitColumn() {
    static fit := () => (_tsLV && _TabSearchFitColumnNow())
    _TabSearchFitColumnNow()
    SetTimer(fit, -30)
}

_TabSearchFitColumnNow() {
    rc := Buffer(16, 0)
    DllCall("GetClientRect", "Ptr", _tsLV.Hwnd, "Ptr", rc)
    w := NumGet(rc, 8, "Int")
    if SendMessage(0x101D, 0, 0, _tsLV) != w   ; LVM_GETCOLUMNWIDTH
        SendMessage(0x101E, 0, w, _tsLV)       ; LVM_SETCOLUMNWIDTH, in pixels
}

_TabSearchMove(step) {
    if !_tsItems.Length
        return
    n := _tsItems.Length
    row := _tsLV.GetNext(0, "F")
    row := (row ? row : 1) + step
    if Abs(step) = 1  ; Up at the top goes to the bottom, Down at the bottom to the top
        row := Mod(row - 1 + n, n) + 1
    else              ; PgUp/PgDn stop at the ends
        row := Max(1, Min(n, row))
    _tsLV.Modify(0, "-Select")
    _tsLV.Modify(row, "Select Focus Vis")
}

; ---- drawing the rows ------------------------------------------------------------------------
; Two lines per row, like the Linux popup: the title, and the address under it, smaller and dimmer.
; A ListView has no such rows, so each one is drawn here (NM_CUSTOMDRAW); the section headers are
; left to the ListView.

_TabSearchRowHeight() => Round(46 * A_ScreenDPI / 96)

_TabSearchRowList() {
    global _tsRowList
    if !_tsRowList  ; 1 pixel wide, a row high, no images: just the height
        _tsRowList := DllCall("comctl32\ImageList_Create", "Int", 1, "Int", _TabSearchRowHeight(), "UInt", 0x21, "Int", 1, "Int", 0, "Ptr")
    return _tsRowList
}

_TabSearchDrawRow(lv, lParam) {
    static P := A_PtrSize
    stage := NumGet(lParam, 3 * P, "UInt")                   ; NMCUSTOMDRAW.dwDrawStage
    if stage = 1                                             ; CDDS_PREPAINT
        return 0x20 | 0x10                                   ; CDRF_NOTIFYITEMDRAW, CDRF_NOTIFYPOSTPAINT
    if stage = 2                                             ; CDDS_POSTPAINT
        return _TabSearchHideColumnEdge(lv, NumGet(lParam, 4 * P, "Ptr"))
    if stage != 0x10001 || NumGet(lParam, 8 * P + 28, "UInt") = 1  ; not CDDS_ITEMPREPAINT, or a group header
        return 0
    row := NumGet(lParam, 5 * P + 16, "UPtr") + 1            ; dwItemSpec
    if row < 1 || row > _tsItems.Length
        return 0
    item := _tsItems[row]
    hdc := NumGet(lParam, 4 * P, "Ptr")
    rc := Buffer(16, 0)                                      ; the row, LVIR_BOUNDS
    SendMessage(0x100E, row - 1, rc.Ptr, lv)                 ; LVM_GETITEMRECT
    l := NumGet(rc, 0, "Int"), t := NumGet(rc, 4, "Int"), r := NumGet(rc, 8, "Int"), b := NumGet(rc, 12, "Int")
    selected := SendMessage(0x102C, row - 1, 2, lv) & 2      ; LVM_GETITEMSTATE, LVIS_SELECTED
    dpi := A_ScreenDPI / 96

    ; Colors (COLORREF, 0xBBGGRR): the list's, or the selection's.
    if selected
        bg := _TabSearchSelectionColor(), fg := _tsDark ? 0xFFFFFF : 0x1A1A1A, dim := _tsDark ? 0xE0E0E0 : 0x505050
    else
        bg := _tsDark ? 0x1E1E1E : 0xF5F5F5, fg := _tsDark ? 0xEFEFEF : 0x1A1A1A, dim := _tsDark ? 0x9A9A9A : 0x707070
    _TabSearchFill(hdc, rc, bg)

    ; The favicon, centered on the row's height.
    iw := 0, ih := 0
    DllCall("comctl32\ImageList_GetIconSize", "Ptr", _tsImageList, "Int*", &iw, "Int*", &ih)
    x := l + Round(8 * dpi)
    DllCall("comctl32\ImageList_Draw", "Ptr", _tsImageList, "Int", item.icon - 1, "Ptr", hdc, "Int", x, "Int", t + (b - t - ih) // 2, "UInt", 1)
    x += iw + Round(10 * dpi)

    ; Title above the middle, address below it; an open tab's ✕ at the right end.
    xCol := _TabSearchCloseX(lv, row)
    textR := xCol - Round(6 * dpi)
    mid := t + (b - t) // 2
    DllCall("SetBkMode", "Ptr", hdc, "Int", 1)  ; TRANSPARENT
    old := DllCall("SelectObject", "Ptr", hdc, "Ptr", SendMessage(0x31, 0, 0, lv), "Ptr")  ; WM_GETFONT
    _TabSearchText(hdc, item.display, x, t, textR, mid + Round(1 * dpi), fg, 0x8 | 0x20 | 0x800 | 0x8000)  ; DT_BOTTOM SINGLELINE NOPREFIX END_ELLIPSIS
    if item.kind = "tab" {
        xColor := dim
        if row = _tsHoverX {  ; under the pointer: white on red, like the Linux popup's
            s := Round(28 * dpi), bx := xCol + (r - xCol - s) // 2, by := t + (b - t - s) // 2
            rgn := DllCall("CreateRoundRectRgn", "Int", bx, "Int", by, "Int", bx + s + 1, "Int", by + s + 1, "Int", Round(8 * dpi), "Int", Round(8 * dpi), "Ptr")
            brush := DllCall("CreateSolidBrush", "UInt", 0x3E41B0, "Ptr")  ; #b0413e
            DllCall("FillRgn", "Ptr", hdc, "Ptr", rgn, "Ptr", brush)
            DllCall("DeleteObject", "Ptr", brush), DllCall("DeleteObject", "Ptr", rgn)
            xColor := 0xFFFFFF
        }
        _TabSearchText(hdc, "✕", xCol, t, r, b, xColor, 0x1 | 0x4 | 0x20 | 0x800)  ; DT_CENTER VCENTER SINGLELINE NOPREFIX
    }
    DllCall("SelectObject", "Ptr", hdc, "Ptr", _TabSearchUrlFont(), "Ptr")
    _TabSearchText(hdc, item.url, x, mid + Round(3 * dpi), textR, b, dim, 0x20 | 0x800 | 0x8000)  ; top, SINGLELINE NOPREFIX END_ELLIPSIS
    DllCall("SelectObject", "Ptr", hdc, "Ptr", old, "Ptr")
    return 4  ; CDRF_SKIPDEFAULT
}

; ---- the ✕ under the pointer ----------------------------------------------------------------
; _tsHoverX is the row whose ✕ the pointer is on (0: none); that row is drawn again when it changes.

OnMessage(0x0200, _TabSearchMouseMove)   ; WM_MOUSEMOVE
OnMessage(0x02A3, _TabSearchMouseLeave)  ; WM_MOUSELEAVE
_TabSearchMouseMove(wParam, lParam, msg, hwnd) {
    if !_tsLV || hwnd != _tsLV.Hwnd
        return
    x := lParam << 48 >> 48, y := lParam << 32 >> 48
    hit := Buffer(24, 0)  ; LVHITTESTINFO
    NumPut("Int", x, "Int", y, hit)
    row := SendMessage(0x1012, 0, hit.Ptr, _tsLV) + 1  ; LVM_HITTEST
    onX := row >= 1 && row <= _tsItems.Length && _tsItems[row].kind = "tab" && x >= _TabSearchCloseX(_tsLV, row)
    _TabSearchSetHoverX(onX ? row : 0)
    tme := Buffer(A_PtrSize = 8 ? 24 : 16, 0)  ; TRACKMOUSEEVENT: a WM_MOUSELEAVE when the pointer leaves
    NumPut("UInt", tme.Size, "UInt", 0x2, tme), NumPut("Ptr", _tsLV.Hwnd, tme, 8)  ; TME_LEAVE
    DllCall("TrackMouseEvent", "Ptr", tme)
}

_TabSearchMouseLeave(wParam, lParam, msg, hwnd) {
    if _tsLV && hwnd = _tsLV.Hwnd
        _TabSearchSetHoverX(0)
}

_TabSearchSetHoverX(row) {
    global _tsHoverX
    if row = _tsHoverX
        return
    old := _tsHoverX, _tsHoverX := row
    for r in [old, row]
        if r >= 1 && r <= _tsItems.Length {
            rc := Buffer(16, 0)
            SendMessage(0x100E, r - 1, rc.Ptr, _tsLV)  ; LVM_GETITEMRECT
            DllCall("InvalidateRect", "Ptr", _tsLV.Hwnd, "Ptr", rc, "Int", 0)
        }
}

; The dark theme draws a line at the column's right edge, which shows wherever there's no row (a
; section header, the pixel between rows): paint the list's color over it, and the selection's over
; the selected row's end.
_TabSearchHideColumnEdge(lv, hdc) {
    rc := Buffer(16, 0)
    DllCall("GetClientRect", "Ptr", lv.Hwnd, "Ptr", rc)
    NumPut("Int", NumGet(rc, 8, "Int") - 2, rc, 0)
    _TabSearchFill(hdc, rc, _tsDark ? 0x1E1E1E : 0xF5F5F5)
    if (row := lv.GetNext(0)) {
        sel := Buffer(16, 0)
        SendMessage(0x100E, row - 1, sel.Ptr, lv)  ; LVM_GETITEMRECT
        NumPut("Int", NumGet(rc, 0, "Int"), sel, 0)
        _TabSearchFill(hdc, sel, _TabSearchSelectionColor())
    }
    return 0
}

_TabSearchSelectionColor() => _tsDark ? DllCall("GetSysColor", "Int", 13, "UInt") : 0xFFE8CC  ; COLOR_HIGHLIGHT

_TabSearchFill(hdc, rc, color) {
    brush := DllCall("CreateSolidBrush", "UInt", color, "Ptr")
    DllCall("FillRect", "Ptr", hdc, "Ptr", rc, "Ptr", brush)
    DllCall("DeleteObject", "Ptr", brush)
}

; Where a row's ✕ starts (client x): the last 36 px of the row.
_TabSearchCloseX(lv, row) {
    rc := Buffer(16, 0)
    SendMessage(0x100E, row - 1, rc.Ptr, lv)  ; LVM_GETITEMRECT, LVIR_BOUNDS
    return NumGet(rc, 8, "Int") - Round(36 * A_ScreenDPI / 96)
}

_TabSearchText(hdc, text, l, t, r, b, color, flags) {
    box := Buffer(16)
    NumPut("Int", l, "Int", t, "Int", r, "Int", b, box)
    DllCall("SetTextColor", "Ptr", hdc, "UInt", color)
    DllCall("DrawTextW", "Ptr", hdc, "Str", text, "Int", -1, "Ptr", box, "UInt", flags)
}

_TabSearchUrlFont() {
    global _tsUrlFont
    if !_tsUrlFont  ; Segoe UI 9 pt, ClearType
        _tsUrlFont := DllCall("CreateFontW", "Int", -Round(9 * A_ScreenDPI / 72), "Int", 0, "Int", 0, "Int", 0, "Int", 400
            , "UInt", 0, "UInt", 0, "UInt", 0, "UInt", 1, "UInt", 0, "UInt", 0, "UInt", 5, "UInt", 0, "Str", "Segoe UI", "Ptr")
    return _tsUrlFont
}

; ---- favicons --------------------------------------------------------------------------------
; From the server (GET /favicon?key=, uploaded by the extension), saved as files because the image
; list loads from files, kept in one image list for the whole session. Index 1 is a blank icon.

_TabSearchImageList() {
    global _tsImageList
    if !_tsImageList {
        _tsImageList := IL_Create(64, 64, false)
        IL_Add(_tsImageList, _TabSearchBlankIcon(), 0, true)
    }
    return _tsImageList
}

_TabSearchIconDir() {
    dir := A_Temp "\AltTabSucks\favicons"
    DirCreate(dir)
    return dir
}

_TabSearchBlankIcon() {
    path := _TabSearchIconDir() "\_blank.png"
    if !FileExist(path) {  ; 16x16 fully transparent PNG
        b64 := "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAEklEQVR42mNgGAWjYBSMAggAAAQQAAGvRYgsAAAAAElFTkSuQmCC"
        size := 0
        DllCall("Crypt32\CryptStringToBinaryW", "Str", b64, "UInt", 0, "UInt", 1, "Ptr", 0, "UInt*", &size, "Ptr", 0, "Ptr", 0)
        buf := Buffer(size)
        DllCall("Crypt32\CryptStringToBinaryW", "Str", b64, "UInt", 0, "UInt", 1, "Ptr", buf, "UInt*", &size, "Ptr", 0, "Ptr", 0)
        FileOpen(path, "w").RawWrite(buf, size)
    }
    return path
}

; ImageList index for an iconKey: fetched once per session, 1 (blank) when there's none yet.
_TabSearchIcon(key) {
    global _tsIcons
    if key = ""
        return 1
    if _tsIcons.Has(key)
        return _tsIcons[key]
    idx := 1
    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.Open("GET", "http://localhost:9876/favicon?key=" _UriEncode(key), false)
        http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
        http.Send()
        if http.Status = 200 {
            body := http.ResponseBody  ; SAFEARRAY of bytes; pvData is after cDims/fFeatures/cbElements/cLocks
            size := body.MaxIndex() + 1
            path := _TabSearchIconDir() "\" (_tsIcons.Count + 1) ".png"  ; just carries it into the image list
            FileOpen(path, "w").RawWrite(NumGet(ComObjValue(body) + 8 + A_PtrSize, "Ptr"), size)
            idx := IL_Add(_TabSearchImageList(), path, 0, true)
            if !idx
                idx := 1
        } else {
            _tsIcons[key] := 1  ; not uploaded yet: blank for this popup, retried next time
            return 1
        }
    }
    _tsIcons[key] := idx
    return idx
}

; ---- picking ---------------------------------------------------------------------------------

_TabSearchSelected() {
    row := _tsLV ? _tsLV.GetNext(0, "F") : 0
    return row && row <= _tsItems.Length ? _tsItems[row] : 0
}

_TabSearchChoose(row := 0) {
    item := row ? (row <= _tsItems.Length ? _tsItems[row] : 0) : _TabSearchSelected()
    if !item
        return
    _TabSearchClose()
    reply := _TabSearchAction(item)
    if reply = ""
        return
    f := StrSplit(reply, "`t")  ; kind, profile, windowId, activeTitle, url
    switch f[1] {
        case "tab":
            ; Bring that window forward; the extension then switches to the tab (already queued).
            hwnd := f.Length >= 4 && f[4] != "" ? FindHwndByAnyTitle([f[4]]) : 0
            _TabSearchActivate(hwnd ? hwnd : _TabSearchProfileWindow(f[2]), f[2])
        case "open":
            ; Being restored/opened by the extension; it focuses that window, this brings the browser forward.
            _TabSearchActivate(_TabSearchProfileWindow(f[2]), f[2])
        case "launch":
            RunChromiumProfile(f[2])  ; the queued URL waits for its extension to start
    }
}

_TabSearchProfileWindow(profile) {
    titles := GetProfileWindowTitles(profile)
    hwnd := titles.Length ? FindHwndByAnyTitle(titles) : 0
    if !hwnd {
        wins := _VisibleBrowserWindows("ahk_class Chrome_WidgetWin_1 ahk_exe " _chromiumExe)
        hwnd := wins.Length ? wins[1] : 0
    }
    return hwnd
}

_TabSearchActivate(hwnd, label) {
    if !hwnd
        return
    WinActivate("ahk_id " hwnd)
    ShowProfileToast(hwnd, label, SampleTitlebarColor(hwnd))
}

_TabSearchCloseTab(row := 0) {
    global _tsItems
    if !_tsGui
        return
    row := row ? row : _tsLV.GetNext(0, "F")
    item := row && row <= _tsItems.Length ? _tsItems[row] : 0
    if !item || item.kind != "tab"
        return  ; only open tabs can be closed
    _TabSearchAction({ kind: "close", profile: item.profile, tabId: item.tabId })
    ; Drop it here right away; the extension's own update arrives a moment later.
    _tsLV.Delete(row)
    _tsItems.RemoveAt(row)
    if _tsItems.Length
        _tsLV.Modify(Min(row, _tsItems.Length), "Select Focus Vis")
}

; POST /tab-search/action; the reply line, or "" on failure.
_TabSearchAction(item) {
    body := '{"kind":"' JsonEscape(item.kind) '","profile":"' JsonEscape(item.profile) '"'
    for name in ["windowId", "tabId"]
        if item.HasProp(name) && item.%name% != ""
            body .= ',"' name '":' item.%name%
    for name in ["sessionId", "url"]
        if item.HasProp(name) && item.%name% != ""
            body .= ',"' name '":"' JsonEscape(item.%name%) '"'
    body .= "}"
    try {
        http := ComObject("WinHttp.WinHttpRequest.5.1")
        http.Open("POST", "http://localhost:9876/tab-search/action", false)
        http.SetRequestHeader("Content-Type", "application/json")
        http.SetRequestHeader("X-AltTabSucks-Token", _serverToken)
        http.Send(body)
        return http.Status = 200 ? Trim(http.ResponseText, "`r`n") : ""
    }
    return ""
}

; Percent-encodes a string for a URL query (UTF-8).
_UriEncode(s) {
    buf := Buffer(StrPut(s, "UTF-8"))
    StrPut(s, buf, "UTF-8")
    out := ""
    Loop buf.Size - 1 {
        c := NumGet(buf, A_Index - 1, "UChar")
        out .= (c >= 0x30 && c <= 0x39) || (c >= 0x41 && c <= 0x5A) || (c >= 0x61 && c <= 0x7A) || c = 0x2D || c = 0x2E || c = 0x5F || c = 0x7E
            ? Chr(c) : Format("%{:02X}", c)
    }
    return out
}
