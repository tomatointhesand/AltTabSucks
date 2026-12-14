# TabMatch.ps1 - which tabs a tab focus hotkey's URL pattern matches (GET /findtab).
# Tests: tests/ps/test-tab-match.ps1

# The tab's whole address has to start with the pattern, both taken without http(s):// and a
# leading "www.", ignoring case: "youtube.com" is YouTube but not YouTube Music
# ("music.youtube.com"), and "mail.google.com/mail/u/1" is one Gmail account. The match mustn't end
# inside a word ("youtube.com" isn't "youtube.company.com", "mail/u/1" isn't "mail/u/10"); a pattern
# that ends in a separator ("youtube.com/watch?v=") goes on to anything. A trailing "/" on the
# pattern is dropped. The same rule as linux/server/tab_match.py; both are checked against
# shared/tab-match-cases.json.
function Remove-UrlPrefix([string]$s) { ($s.Trim()) -replace '^(?i)(https?://)?(www\.)?', '' }

function Test-TabUrlMatch([string]$url, [string]$pattern) {
    $p = (Remove-UrlPrefix $pattern).TrimEnd('/')
    if (-not $p) { return $false }
    $u = Remove-UrlPrefix $url
    if (-not $u.StartsWith($p, [StringComparison]::OrdinalIgnoreCase)) { return $false }
    if ($u.Length -eq $p.Length) { return $true }
    return -not (($p[-1] -match '^[A-Za-z0-9]$') -and ($u[$p.Length] -match '^[A-Za-z0-9]$'))
}

# The tabs matching a pattern, as /findtab's lines: "windowId|tabId|title" (the title last, so a
# "|" in it stays part of it). Matched against each tab's full address (fullUrl; url, cut to the
# first path segment, from an older extension). In a call first (micActive), then playing audio,
# then leftmost.
function Find-MatchingTabs($windows, [string]$pattern) {
    $found = [System.Collections.Generic.List[PSCustomObject]]::new()
    foreach ($w in @($windows)) {
        if (-not $w) { continue }
        foreach ($tab in @($w.tabs)) {
            if (-not $tab) { continue }
            $url = if ($tab.fullUrl) { [string]$tab.fullUrl } else { [string]$tab.url }
            if (Test-TabUrlMatch $url $pattern) {
                $found.Add([PSCustomObject]@{
                    line      = "$($w.id)|$($tab.id)|$(([string]$tab.title) -replace '[\r\n]+', ' ')"
                    micActive = [bool]$tab.micActive
                    audible   = [bool]$tab.audible
                    index     = [int]$tab.index
                })
            }
        }
    }
    return @($found | Sort-Object @{Expression='micActive';Descending=$true}, @{Expression='audible';Descending=$true}, @{Expression='index';Descending=$false} | ForEach-Object { $_.line })
}
