# test-os-settings.ps1 - tests for Server/OsSettings.ps1: the Hotkeys page's stored settings.
# Run with: bash dev-scripts/run-ps-tests.sh

. "$PSScriptRoot/assert.ps1"
. "$PSScriptRoot/../../Server/OsSettings.ps1"

$dir = Join-Path ([System.IO.Path]::GetTempPath()) ("ats-settings-" + [guid]::NewGuid())
$path = Join-Path $dir "sub/settings.json"

# ---- the file ---------------------------------------------------------------------------------
Assert-Equal (Read-OsSettings $path).tabSearchMonitor "mouse" "nothing saved yet: the mouse's monitor"
Save-OsSettings @{ tabSearchMonitor = "primary" } $path
Assert-Equal (Read-OsSettings $path).tabSearchMonitor "primary" "saved"
Assert-Equal ((Get-Content -LiteralPath $path -Raw | ConvertFrom-Json).tabSearchMonitor) "primary" "  ...as JSON (the AHK popup reads it)"
foreach ($text in @("not json", "[1]", '{"tabSearchMonitor": "left"}')) {
    Set-Content -LiteralPath $path -Value $text
    Assert-Equal (Read-OsSettings $path).tabSearchMonitor "mouse" "a bad file gives the default: $text"
}
Remove-Item -LiteralPath $dir -Recurse -Force

# ---- POST /settings bodies --------------------------------------------------------------------
$r = ConvertFrom-SettingsPost @{ startupManager = $true }
Assert-Equal "$($r.startupManager)|$($r.changes.Count)|$($r.error)" "True|0|" "the startup manager alone"
$r = ConvertFrom-SettingsPost @{ tabSearchMonitor = "browser" }
Assert-Equal "$($r.startupManager)|$($r.changes.tabSearchMonitor)|$($r.error)" "|browser|" "the tab search monitor alone"
$r = ConvertFrom-SettingsPost @{ startupManager = $false; tabSearchMonitor = "mouse" }
Assert-Equal "$($r.startupManager)|$($r.changes.tabSearchMonitor)|$($r.error)" "False|mouse|" "both"
foreach ($body in @(@(1), @{}, @{ startupManager = "yes" }, @{ tabSearchMonitor = "left" },
                    @{ tabSearchMonitor = "mouse"; startupManager = 1 })) {
    Assert-Equal ([bool](ConvertFrom-SettingsPost $body).error) $true "rejected: $($body | ConvertTo-Json -Compress)"
}

Complete-Asserts
