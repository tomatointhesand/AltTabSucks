import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from blackout import DISMISS_DISTANCE, GRACE_SECONDS, should_dismiss  # noqa: E402


class ShouldDismissTestCase(unittest.TestCase):
    def test_grace_period(self):
        for kind in ("key", "button", "scroll"):
            self.assertFalse(should_dismiss(kind, 100.0, 100.0 + GRACE_SECONDS / 2), kind)
            self.assertTrue(should_dismiss(kind, 100.0, 100.0 + GRACE_SECONDS + 0.01), kind)

    def test_motion_needs_a_real_move(self):
        later = 100.0 + GRACE_SECONDS + 1
        self.assertFalse(should_dismiss("motion", 100.0, later, (500, 500), (510, 505)), "a nudge")
        self.assertTrue(should_dismiss("motion", 100.0, later, (500, 500), (500 + DISMISS_DISTANCE + 1, 500)))
        self.assertTrue(should_dismiss("motion", 100.0, later, (500, 500), (470, 470)), "diagonal, 42 px")
        self.assertFalse(should_dismiss("motion", 100.0, later, None, (900, 900)), "no starting point yet")
        self.assertFalse(should_dismiss("motion", 100.0, 100.1, (0, 0), (900, 900)), "in the grace period")

    def test_unknown_events(self):
        self.assertFalse(should_dismiss("focus", 100.0, 200.0))


if __name__ == "__main__":
    unittest.main()
