; theme.ahk - dark/light theming for AltTabSucks' own windows (tab search, text popups). They
; always follow Windows' app theme (Settings > Personalization > Colors).

_IsDarkTheme() {
    try {
        return RegRead("HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize", "AppsUseLightTheme") = 0
    } catch {
        return false
    }
}

_RGBtoCOLORREF(rgb) {
    return ((rgb >> 16) & 0xFF) | (rgb & 0xFF00) | ((rgb & 0xFF) << 16)
}

; A window with a search box over a ListView (the tab search popup).
_ApplyListTheme(g, edit, lv, isDark) {
    bg     := isDark ? "1E1E1E" : "F5F5F5"
    editBg := isDark ? "2D2D2D" : "FFFFFF"
    fg     := isDark ? "EFEFEF" : "1A1A1A"
    bgRef  := _RGBtoCOLORREF(isDark ? 0x1E1E1E : 0xF5F5F5)
    fgRef  := _RGBtoCOLORREF(isDark ? 0xEFEFEF : 0x1A1A1A)

    g.BackColor := bg
    edit.Opt("+Background" . editBg)
    edit.SetFont("c" . fg)

    _ThemeEdit(edit, isDark)
    ; The rows are custom drawn (selection included), so the ListView's theme only gives the
    ; scroll bar: dark like Explorer's in dark mode. (DarkMode_Explorer draws a line at each
    ; column's edge, which is why the tab search list has one column.)
    _ThemeEdit(lv, isDark)

    SendMessage(0x1001, 0, bgRef, lv)  ; LVM_SETBKCOLOR
    SendMessage(0x1024, 0, fgRef, lv)  ; LVM_SETTEXTCOLOR
    SendMessage(0x1026, 0, bgRef, lv)  ; LVM_SETTEXTBKCOLOR
    DllCall("InvalidateRect", "Ptr", lv.Hwnd, "Ptr", 0, "Int", 1)
}

; Windows' accent color as RRGGBB, in the shade its own text boxes underline the focused one
; with: lighter in dark mode, darker in light mode (AccentPalette: light3, light2, light1, accent,
; dark1, dark2, dark3).
_AccentColor(isDark) {
    try {
        pal := RegRead("HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\Accent", "AccentPalette")
        if StrLen(pal) >= 64
            return SubStr(pal, (isDark ? 1 : 4) * 8 + 1, 6)
    }
    try {
        c := RegRead("HKCU\SOFTWARE\Microsoft\Windows\DWM", "AccentColor")  ; 0xAABBGGRR
        return Format("{:02X}{:02X}{:02X}", c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF)
    }
    return "0078D4"
}

; Control-theming helpers — call after Show so HWNDs are valid.
_ThemeEdit(ctrl, isDark) {
    static _allowDark := 0, _init := false
    if !_init {
        _init := true
        hMod := DllCall("GetModuleHandle", "Str", "uxtheme.dll", "Ptr")
        setPref := DllCall("GetProcAddress", "Ptr", hMod, "Ptr", 135, "Ptr")
        if setPref
            DllCall(setPref, "Int", 2, "Int")   ; ForceDark — enables AllowDarkModeForWindow
        _allowDark := DllCall("GetProcAddress", "Ptr", hMod, "Ptr", 133, "Ptr")
    }
    ; AllowDarkModeForWindow tells the system this control wants dark scrollbars.
    ; WM_THEMECHANGED sent to the control itself (not parent) triggers the re-theme.
    if _allowDark
        DllCall(_allowDark, "Ptr", ctrl.Hwnd, "Int", isDark ? 1 : 0, "Int")
    DllCall("uxtheme\SetWindowTheme", "Ptr", ctrl.Hwnd, "Str", isDark ? "DarkMode_Explorer" : "Explorer", "Ptr", 0)
    DllCall("SendMessageW", "Ptr", ctrl.Hwnd, "UInt", 0x031A, "Ptr", 0, "Ptr", 0)
}

_ThemeButton(ctrl, isDark) {
    DllCall("uxtheme\SetWindowTheme", "Ptr", ctrl.Hwnd, "Str", isDark ? "DarkMode_Explorer" : "Explorer", "Ptr", 0)
}
