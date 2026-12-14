// tab-match.js - whether a tab's address "starts with" a URL: the rule tab focus hotkeys match tabs
// by (Server/TabMatch.ps1, linux/server/tab_match.py), used here so that opening a hotkey's URL
// reuses a tab already showing it. All three are checked against shared/tab-match-cases.json
// (this one by tests/js/test-tab-match.js).
//
// Both are taken without http(s):// and a leading "www.", ignoring case; the match mustn't end
// inside a word ("youtube.com" isn't "youtube.company.com"), unless the pattern itself ends in a
// separator ("youtube.com/watch?v="); a trailing "/" on the pattern is dropped.

function urlMatchesPattern(url, pattern) {
  const bare = (s) => String(s || '').trim().replace(/^(https?:\/\/)?(www\.)?/i, '');
  const p = bare(pattern).replace(/\/+$/, '');
  if (!p) return false;
  const u = bare(url);
  if (!u.toLowerCase().startsWith(p.toLowerCase())) return false;
  if (u.length === p.length) return true;
  const word = (c) => /^[A-Za-z0-9]$/.test(c);
  return !(word(p[p.length - 1]) && word(u[p.length]));
}

if (typeof module !== 'undefined') module.exports = { urlMatchesPattern };
