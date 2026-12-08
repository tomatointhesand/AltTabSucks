import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import os_settings as S  # noqa: E402


class StoreTestCase(unittest.TestCase):
    def test_defaults_then_saved(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sub" / "settings.json"
            self.assertEqual(S.load(p), {"tabSearchMonitor": "mouse"}, "nothing saved yet: the mouse's")
            S.save({"tabSearchMonitor": "primary"}, p)
            self.assertEqual(S.load(p)["tabSearchMonitor"], "primary")

    def test_bad_files_give_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "settings.json"
            for text in ("not json", "[1]", '{"tabSearchMonitor": "left"}'):
                p.write_text(text)
                self.assertEqual(S.load(p)["tabSearchMonitor"], "mouse", text)


class ParsePostTestCase(unittest.TestCase):
    def test_each_setting_alone_or_together(self):
        self.assertEqual(S.parse_post({"startupManager": True}), (True, {}, None))
        self.assertEqual(S.parse_post({"tabSearchMonitor": "browser"}), (None, {"tabSearchMonitor": "browser"}, None))
        self.assertEqual(S.parse_post({"startupManager": False, "tabSearchMonitor": "mouse"}),
                         (False, {"tabSearchMonitor": "mouse"}, None))

    def test_rejects(self):
        for body in ([1], {}, {"startupManager": "yes"}, {"tabSearchMonitor": "left"},
                     {"tabSearchMonitor": "mouse", "startupManager": 1}):
            self.assertIsNotNone(S.parse_post(body)[2], body)


if __name__ == "__main__":
    unittest.main()
