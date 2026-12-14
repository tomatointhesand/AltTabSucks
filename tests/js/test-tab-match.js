// test-tab-match.js - BrowserExtension/tab-match.js against shared/tab-match-cases.json, the cases
// the Windows and Linux servers are checked against too. Run with: node tests/js/test-tab-match.js
const path = require('path');
const { urlMatchesPattern } = require(path.join(__dirname, '../../BrowserExtension/tab-match.js'));
const { cases } = require(path.join(__dirname, '../../shared/tab-match-cases.json'));

let failed = 0;
for (const [url, pattern, expected, name] of cases) {
  const got = urlMatchesPattern(url, pattern);
  if (got !== expected) failed++;
  console.log(`${got === expected ? 'PASS' : 'FAIL'}  ${name} (${pattern} / ${url})`);
}
console.log(`\n${cases.length - failed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
