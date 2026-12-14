# test-tab-match.ps1 - tests for Server/TabMatch.ps1: which tabs a tab focus hotkey's URL pattern
# matches (GET /findtab).
# Run with: bash dev-scripts/run-ps-tests.sh

. "$PSScriptRoot/assert.ps1"
. "$PSScriptRoot/../../Server/TabMatch.ps1"

# ---- the shared cases (linux/server/tests/test_tab_match.py checks the same) ------------------
$cases = (Get-Content "$PSScriptRoot/../../shared/tab-match-cases.json" -Raw | ConvertFrom-Json).cases
foreach ($c in $cases) {
    Assert-Equal (Test-TabUrlMatch $c[0] $c[1]) $c[2] "$($c[3]) ($($c[1]) / $($c[0]))"
}

# ---- /findtab's lines --------------------------------------------------------------------------
$windows = @(
    [PSCustomObject]@{ id = 1; tabs = @(
        [PSCustomObject]@{ id = 10; index = 0; title = "Inbox (3)"; url = "https://mail.google.com/mail"; fullUrl = "https://mail.google.com/mail/u/0/#inbox" }
        [PSCustomObject]@{ id = 11; index = 1; title = "Work | Mail"; url = "https://mail.google.com/mail"; fullUrl = "https://mail.google.com/mail/u/1/#inbox" }) }
    [PSCustomObject]@{ id = 2; tabs = @(
        [PSCustomObject]@{ id = 20; index = 0; title = "Meet"; url = "https://meet.google.com/abc"; fullUrl = "https://meet.google.com/abc-def" }
        [PSCustomObject]@{ id = 21; index = 1; title = "Plain"; url = "https://example.com/a"; fullUrl = "https://example.com/a" }
        [PSCustomObject]@{ id = 22; index = 2; title = "Music"; url = "https://example.com/play"; fullUrl = "https://example.com/play"; audible = $true }
        [PSCustomObject]@{ id = 23; index = 3; title = "Old"; url = "https://example.com/x" }
        [PSCustomObject]@{ id = 24; index = 4; title = "Call"; url = "https://example.com/c"; micActive = $true }) })
Assert-Equal ((Find-MatchingTabs $windows "mail.google.com/mail/u/1") -join ";") "1|11|Work | Mail" "the full address, with the title last"
Assert-Equal ((Find-MatchingTabs $windows "mail.google.com") -join ";") "1|10|Inbox (3);1|11|Work | Mail" "leftmost first"
Assert-Equal ((Find-MatchingTabs $windows "google.com") -join ";") "" "not the subdomains"
Assert-Equal ((Find-MatchingTabs $windows "meet.google.com") -join ";") "2|20|Meet" "a subdomain"
Assert-Equal ((Find-MatchingTabs $windows "example.com") -join ";") "2|24|Call;2|22|Music;2|21|Plain;2|23|Old" "in a call, then playing audio, then leftmost; url when there's no fullUrl"
Assert-Equal @(Find-MatchingTabs $windows "nothing.here").Count 0 "no match"
Assert-Equal @(Find-MatchingTabs $null "google.com").Count 0 "no tabs for the profile"

Complete-Asserts
