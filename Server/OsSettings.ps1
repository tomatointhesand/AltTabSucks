# OsSettings.ps1 - the Hotkeys page's stored settings (GET/POST /settings), kept in
# %LOCALAPPDATA%\AltTabSucks\settings.json (the same file as Linux' linux/server/os_settings.py).
# The startup manager's on/off isn't stored here: it is whether its logon task exists.
#
#   tabSearchMonitor   which monitor the tab search popup opens on (lib/tab-search.ahk reads it):
#                        mouse     the one the mouse pointer is on (the default)
#                        primary   the primary monitor
#                        browser   the browser window's, when a browser window is in front; else
#                                  the mouse's

$TabSearchMonitors = @("primary", "mouse", "browser")
$SettingsPostHelp = 'expected {"startupManager": true|false} and/or {"tabSearchMonitor": "primary"|"mouse"|"browser"}'

function Read-OsSettings([string]$path) {
    # The stored settings over the defaults; unreadable or unknown values give the default.
    $out = @{ tabSearchMonitor = "mouse" }
    try {
        $data = Get-Content -LiteralPath $path -Raw -ErrorAction Stop | ConvertFrom-Json -AsHashtable -ErrorAction Stop
    } catch { return $out }
    if ($data -is [hashtable] -and $data.tabSearchMonitor -in $TabSearchMonitors) {
        $out.tabSearchMonitor = $data.tabSearchMonitor
    }
    $out
}

function Save-OsSettings([hashtable]$changes, [string]$path) {
    $current = Read-OsSettings $path
    foreach ($k in $changes.Keys) { $current[$k] = $changes[$k] }
    $dir = Split-Path -Parent $path
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    $tmp = "$path.tmp"
    [System.IO.File]::WriteAllText($tmp, ($current | ConvertTo-Json), [System.Text.UTF8Encoding]::new($false))
    Move-Item -LiteralPath $tmp -Destination $path -Force
}

function ConvertFrom-SettingsPost($body) {
    # A POST /settings body (parsed JSON) -> @{ startupManager = bool or $null; changes = @{...};
    # error = message or $null }.
    $bad = @{ startupManager = $null; changes = @{}; error = $SettingsPostHelp }
    if ($body -isnot [hashtable]) { return $bad }
    $startup = $null
    $changes = @{}
    if ($body.ContainsKey("startupManager")) {
        if ($body.startupManager -isnot [bool]) { return $bad }
        $startup = $body.startupManager
    }
    if ($body.ContainsKey("tabSearchMonitor")) {
        if ($body.tabSearchMonitor -isnot [string] -or $body.tabSearchMonitor -notin $TabSearchMonitors) { return $bad }
        $changes.tabSearchMonitor = $body.tabSearchMonitor
    }
    if ($null -eq $startup -and $changes.Count -eq 0) { return $bad }
    @{ startupManager = $startup; changes = $changes; error = $null }
}
