import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import popup_size as P  # noqa: E402


class PopupSizeTestCase(unittest.TestCase):
    def test_saved_and_loaded(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sub" / "tab-search-size.json"
            self.assertEqual(P.load(p), P.DEFAULT, "nothing saved yet")
            P.save(1100, 620, p)
            self.assertEqual(P.load(p), (1100, 620))
            for text in ("not json", "{}", '{"width": "wide", "height": 3}', '{"width": 0, "height": 300}'):
                p.write_text(text)
                self.assertEqual(P.load(p), P.DEFAULT, text)

    def test_fitted_to_the_monitor(self):
        self.assertEqual(P.fit(1100, 620, 2560, 1440), (1100, 620), "fits as it is")
        self.assertEqual(P.fit(3000, 2000, 1920, 1080), (1920 - P.CHROME[0], 1080 - P.CHROME[1]), "too big for this one")
        self.assertEqual(P.fit(100, 50, 1920, 1080), P.MINIMUM, "never smaller than the minimum")
        self.assertEqual(P.fit(800, 500, 300, 200), P.MINIMUM, "a tiny monitor still gets the minimum")


if __name__ == "__main__":
    unittest.main()
