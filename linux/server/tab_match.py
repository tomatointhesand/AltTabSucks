"""Which tabs a tab focus hotkey's URL pattern matches: the bridge's FindTab and GET /findtab.
The same rule as Server/TabMatch.ps1 on Windows; both are checked against
shared/tab-match-cases.json (tests/test_tab_match.py).

The tab's whole address (the extension's fullUrl) has to start with the pattern, both taken without
http(s):// and a leading "www.", ignoring case. So "youtube.com" is YouTube but not YouTube Music
("music.youtube.com", which a binding can name for itself), and "mail.google.com/mail/u/1" is one
Gmail account. The match mustn't end inside a word: "youtube.com" isn't "youtube.company.com", and
"mail/u/1" isn't "mail/u/10"; a pattern that ends in a separator ("youtube.com/watch?v=") goes on to
anything. A trailing "/" on the pattern is dropped, so one copied from the address bar
("http://localhost:8081/") matches its page ("http://localhost:8081")."""

import re

_PREFIX = re.compile(r"^(?:https?://)?(?:www\.)?", re.IGNORECASE)


def _bare(s):
    return _PREFIX.sub("", (s or "").strip(), count=1)


def _word_char(c):
    return c.isascii() and c.isalnum()


def url_matches_pattern(url, pattern):
    p = _bare(str(pattern or "")).rstrip("/")
    if not p:
        return False
    u = _bare(url)
    if not u.lower().startswith(p.lower()):
        return False
    rest = u[len(p):]
    return rest == "" or not (_word_char(p[-1]) and _word_char(rest[0]))


def tab_url(tab):
    """The address a pattern is matched against: the whole one, or (from an older extension) the
    one cut to the first path segment."""
    return tab.get("fullUrl") or tab.get("url") or ""
