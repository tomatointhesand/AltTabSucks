"""tab_match.url_matches_pattern against shared/tab-match-cases.json, the cases the Windows server's
Server/TabMatch.ps1 is checked against too (tests/ps/test-tab-match.ps1)."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tab_match import tab_url, url_matches_pattern  # noqa: E402

CASES = json.loads((Path(__file__).resolve().parents[3] / "shared" / "tab-match-cases.json").read_text(encoding="utf-8"))["cases"]


class TestTabMatch(unittest.TestCase):
    def test_shared_cases(self):
        for url, pattern, expected, name in CASES:
            with self.subTest(name, url=url, pattern=pattern):
                self.assertIs(url_matches_pattern(url, pattern), expected)

    def test_the_whole_address(self):
        self.assertEqual(tab_url({"url": "https://mail.google.com/mail", "fullUrl": "https://mail.google.com/mail/u/1/"}),
                         "https://mail.google.com/mail/u/1/")
        self.assertEqual(tab_url({"url": "https://mail.google.com/mail"}), "https://mail.google.com/mail", "an older extension")
        self.assertEqual(tab_url({}), "")


if __name__ == "__main__":
    unittest.main()
